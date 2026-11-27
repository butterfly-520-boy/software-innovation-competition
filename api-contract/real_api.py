"""Local real-source pilot, isolated from deterministic demonstration routes.

SQLite stores immutable result/evidence snapshots. Guest session tokens are local
partitions, NOT internet-facing authentication. Bind the development server to loopback.
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Header, HTTPException, Query, Response

import models as m
import real_sources as sources


Session = Annotated[str, Header(alias='X-Client-Session', min_length=24, max_length=96,
    pattern=r'^[A-Za-z0-9_-]+$', description='本地游客随机会话；不是生产认证，不得公开暴露此服务。')]
Key = Annotated[str, Header(alias='Idempotency-Key', min_length=1, max_length=128)]
Revision = Annotated[str | None, Header(alias='If-Task-Revision')]
METRICS = {'carry_weight': ('设备重量（注意配置范围）', 'g'), 'thickness': ('设备厚度', 'mm'), 'screen_size': ('屏幕标称对角线', 'inch')}


def uid(prefix):
    return prefix+'_'+uuid4().hex


def envelope(data):
    return dict(data=data, meta=dict(data_mode='live', request_id=uid('request')))


def issue(code, message, retryable=False):
    return dict(code=code, message=message[:300], retryable=retryable, evidence_refs=[])


class LiveStore:
    def __init__(self, directory=None, fetcher=sources.fetch):
        self.directory = Path(directory or os.environ.get('DIGITAL_SELECTION_DATA_DIR', Path(__file__).parent/'var'))
        self.fetcher, self.lock = fetcher, threading.RLock()
        self._db = None
        self._pool = None

    @property
    def db(self):
        # No filesystem/network effects just from importing or exporting OpenAPI.
        with self.lock:
            if self._db is None:
                self.directory.mkdir(parents=True, exist_ok=True)
                self._db = sqlite3.connect(self.directory/'real-data.sqlite3', check_same_thread=False)
                self._db.execute('CREATE TABLE IF NOT EXISTS documents (bucket TEXT, id TEXT, body TEXT, PRIMARY KEY(bucket,id))')
                # An interrupted in-process job cannot silently keep polling forever after restart.
                for owner, taskid, raw in self._db.execute("SELECT bucket,id,body FROM documents WHERE bucket LIKE 'task:%'").fetchall():
                    task = json.loads(raw)
                    if task['active_run']['state'] in ('queued', 'running'):
                        task['active_run'].update(state='failed', issues=[issue('worker_restarted', '后端已重启，请重新开始此分析。', True)], updated_at=sources.now())
                        self.put(owner, taskid, task)
            return self._db

    def get(self, bucket, key):
        with self.lock:
            row = self.db.execute('SELECT body FROM documents WHERE bucket=? AND id=?', (bucket, key)).fetchone()
            return json.loads(row[0]) if row else None

    def put(self, bucket, key, value):
        with self.lock:
            self.db.execute('INSERT OR REPLACE INTO documents VALUES (?,?,?)', (bucket, key, json.dumps(value, ensure_ascii=False)))
            self.db.commit()

    def snapshot(self, p, raw):
        snapshot = sources.extract(p, raw)
        folder = self.directory/'snapshots'; folder.mkdir(parents=True, exist_ok=True)
        (folder/(snapshot['sha256']+'.html')).write_bytes(raw)
        self.put('source', p.id, snapshot)
        self.put('source_status', p.id, dict(status='available', checked_at=sources.now(), error=None))
        return snapshot

    def acquire(self, p):
        cached = self.get('source', p.id)
        if cached and (datetime.now(timezone.utc)-datetime.fromisoformat(cached['collected_at'])).total_seconds() < 86400:
            return cached, None
        try:
            return self.snapshot(p, self.fetcher(p)), None
        except Exception as exc:
            # Store only a bounded public diagnostic; no credentials or proxy settings.
            self.put('source_status', p.id, dict(status='unavailable', checked_at=sources.now(), error=type(exc).__name__))
            if cached:
                return cached, issue('source_stale', f'{p.label}：刷新失败，保留采集于{cached["collected_at"][:10]}的历史规格。', True)
            return None, issue('source_unavailable', f'{p.label}：公开来源当前不可用，相关字段保持缺失。', True)

    def owner(self, session):
        return hashlib.sha256(session.encode()).hexdigest()

    def task(self, owner, taskid):
        task = self.get('task:'+owner, taskid)
        if task is None:
            raise HTTPException(404, '任务不存在或不属于当前游客。')
        return task

    def write(self, owner, key, path, payload, action):
        # Serialized local mutations, including replay-before-revision semantics.
        digest = hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        memo_id = hashlib.sha256((owner+'|'+path+'|'+key).encode()).hexdigest()
        with self.lock:
            memo = self.get('idempotency', memo_id)
            if memo:
                if memo['digest'] != digest:
                    raise HTTPException(409, '同一重试键不能提交不同内容。')
                return memo['task']
            task = action()
            self.put('idempotency', memo_id, dict(digest=digest, task=task))
            return task

    def start(self, owner, task, reason):
        run = dict(run_id=uid('run'), task_id=task['task_id'], task_revision=task['revision'], state='queued', stage='resolve',
                   reason=reason, result_id=None, issues=[], confirmations=[], created_at=sources.now(), updated_at=sources.now(), poll_after_ms=500)
        task.update(active_run=run, result_is_current=False, updated_at=sources.now())
        self.put('task:'+owner, task['task_id'], task)
        self.put('run_owner:'+owner, run['run_id'], {'task_id': task['task_id']})
        if self._pool is None:
            self._pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix='real-analysis')
        self._pool.submit(self.execute, owner, deepcopy(task))
        return deepcopy(task)

    def save_if_current(self, owner, task):
        with self.lock:
            current = self.task(owner, task['task_id'])
            if current['active_run']['run_id'] == task['active_run']['run_id']:
                self.put('task:'+owner, task['task_id'], task)

    def execute(self, owner, task):
        run = task['active_run']
        try:
            run.update(state='running', stage='resolve', updated_at=sources.now())
            self.save_if_current(owner, task)
            if not task['alternatives']:
                text = ' '.join((i['payload'].get('text') or '')+' '+(i['payload'].get('shared_title') or '')+' '+(i['payload'].get('url') or '') for i in task['inputs'])
                found = sources.matches(text)
                # A link alone identifies only its literal official spec URL, never a guessed shopping SKU.
                found.extend(p for p in sources.CATALOG if p.url in text and p not in found)
                if not found:
                    run.update(state='needs_confirmation', confirmations=[dict(code='ambiguous_product',
                        message='未在已验证目录中识别到商品。购物链接尚不能独立解析；请选择已覆盖机型，或重新输入完整型号。',
                        candidate_product_ids=list(sources.BY_ID), resolve_via='patch_task')])
                    self.save_if_current(owner, task); return
                if len(found) > 6:
                    raise ValueError('每次最多对照6个方案，请减少产品数量。')
                # Non-default configurations cannot inherit the pilot variant's measurements.
                variant_conflict = any((p.adapter == 'watch' and any(s in text.lower() for s in ('42mm', '42毫米', '钛金属', '蜂窝', 'cellular', 'titanium')))
                    or (p.adapter == 'ipad' and any(s in text.lower() for s in ('蜂窝', 'cellular'))) for p in found)
                if variant_conflict:
                    run.update(state='needs_confirmation', confirmations=[dict(code='ambiguous_variant', message='输入包含暂未覆盖的配置；以下选项会明确显示当前可用配置，请核对后选择。', candidate_product_ids=[p.id for p in found], resolve_via='patch_task')])
                    self.save_if_current(owner, task); return
                task['alternatives'] = [dict(alternative_id='alt_'+p.id, label=p.label+' · '+p.scope, items=[dict(product_id=p.id, variant_id=p.id+'_scope', quantity=1)]) for p in found]
            run.update(stage='acquire'); self.save_if_current(owner, task)
            product_ids = list(dict.fromkeys(i['product_id'] for a in task['alternatives'] for i in a['items']))
            with ThreadPoolExecutor(max_workers=3) as pool:
                acquired = dict(zip(product_ids, pool.map(lambda pid: self.acquire(sources.BY_ID[pid]), product_ids)))
            result, evidence = build_result(task, acquired)
            # Result/evidence writes precede visible success; immutable by generated result ID.
            for e in evidence:
                self.put('evidence:'+owner+':'+task['task_id'], e['evidence_id'], e)
            self.put('result:'+owner+':'+task['task_id'], result['result_id'], result)
            run.update(state='succeeded', stage='complete', result_id=result['result_id'], updated_at=sources.now(), poll_after_ms=0)
            task.update(latest_result_id=result['result_id'], result_is_current=True, updated_at=sources.now())
            self.save_if_current(owner, task)
        except Exception as exc:
            run.update(state='failed', issues=[issue('analysis_failed', str(exc), True)], updated_at=sources.now())
            self.save_if_current(owner, task)


def build_result(task, acquired):
    evidence, lookup, problems = [], {}, []
    for pid, (snapshot, problem) in acquired.items():
        if problem:
            problems.append(problem)
        if snapshot is None:
            continue
        p = sources.BY_ID[pid]
        for fact in snapshot['facts']:
            e = dict(evidence_id=uid('evidence'), version=1, product_id=pid, variant_id=pid+'_scope', metric_id=fact['metric_id'],
                value=dict(kind='number', value=fact['value'], unit=fact['unit']), evidence_type='manufacturer_spec', extraction_status='unverified',
                conditions=[dict(key='configuration_scope', label='适用配置', value=dict(kind='text', value=fact['scope'])),
                            dict(key='snapshot_sha256', label='原文快照SHA256', value=dict(kind='text', value=snapshot['sha256'])),
                            dict(key='collected_at', label='采集时间', value=dict(kind='text', value=snapshot['collected_at']))],
                source=dict(kind='web', source_id='source_'+pid, title=p.label+' 厂商技术规格', url=snapshot['source_url'],
                            collected_at=snapshot['collected_at'], locator=dict(kind='web', section=fact['excerpt'][:300])))
            m.Evidence.model_validate(e)
            evidence.append(e); lookup[(pid, fact['metric_id'])] = e
    refs = [dict(evidence_id=e['evidence_id'], version=1) for e in evidence]
    problems.extend([issue('price_missing', '尚未接入实时成交价、优惠及SKU接口，预算不能判断是否超支。'),
                     issue('reviews_missing', '本次仅含厂商规格，不含媒体实测、长期体验或因果结论。')])
    if any(i['kind'] == 'link' for i in task['inputs']):
        problems.append(issue('share_scope', '分享入口仅利用共享标题、文字及已登记官方链接识别型号；尚未从购物页面自动解析售价或配置。'))
    claims = [dict(text=f'已识别{len(task["alternatives"])}个方案，取得{len(evidence)}条有原文定位的厂商规格。请先核对“证据”页的配置范围。', evidence_refs=refs, scope='公开规格核查，不是购买排名')]
    if task['constraints'].get('budget'):
        claims.append(dict(text='预算已保存，但缺少真实售价，当前不会给出“预算内”或“性价比最高”的结论。', evidence_refs=[], scope='价格数据缺失'))
    blocks = [dict(block_id='summary', type='summary', title='这次查到了什么', claims=claims)]
    categories = {sources.BY_ID[i['product_id']].category for a in task['alternatives'] for i in a['items']}
    for metric, (label, unit) in METRICS.items():
        data = []
        for alt in task['alternatives']:
            # Pilot accepts exactly one device per alternative; no false complete-kit totals.
            pid = alt['items'][0]['product_id']; e = lookup.get((pid, metric))
            data.append(dict(alternative_id=alt['alternative_id'], value=e['value'] if e else dict(kind='missing', reason='unavailable', explanation='来源未提供或当前适配器未提取该字段'),
                value_type='manufacturer_spec', basis=dict(kind='evidence', refs=[dict(evidence_id=e['evidence_id'], version=1)]) if e else dict(kind='unavailable', explanation='无可引用来源')))
        if any(d['value']['kind'] != 'missing' for d in data):
            blocks.append(dict(block_id='metric_'+metric, type='metric_comparison', title=label, metric_id=metric, unit=unit,
                comparability='comparable' if len(categories)==1 else 'not_comparable', conditions_note='同类设备仅比较标称物理规格，不代表体验优劣；跨品类不共用排名或柱状图。相机不含镜头、手表不含表带。', data=data))
    blocks.append(dict(block_id='issues', type='evidence_issues', title='缺失与限制', issues=problems))
    result = dict(result_id=uid('result'), task_id=task['task_id'], task_revision=task['revision'], run_id=task['active_run']['run_id'],
        schema_version=1, quality='partial', alternatives=task['alternatives'], blocks=blocks, evidence_refs=refs,
        model_version='none-deterministic-extraction', rules_version='real-specs-0.2.0', created_at=sources.now())
    m.Result.model_validate(result)
    return result, evidence


def create_router(store=None):
    store = store or LiveStore()
    router = APIRouter(prefix='/v1/live', tags=['真实来源试验'], responses={400: {'model': m.ErrorResponse}, 404: {'model': m.ErrorResponse}, 409: {'model': m.ErrorResponse}, 412: {'model': m.ErrorResponse}, 422: {'model': m.ErrorResponse}})

    @router.get('/capabilities', response_model=m.Envelope[m.Capabilities], operation_id='liveCapabilities')
    def capabilities():
        labels = dict(phone='手机', tablet='平板', laptop='电脑', camera='相机', headphones='耳机', smartwatch='手表')
        return envelope(dict(categories=[dict(category_id=c, label=n, metric_ids=list(METRICS), supported_block_types=['summary', 'metric_comparison', 'evidence_issues']) for c,n in labels.items()],
            metrics=[dict(metric_id=k, label=v[0], unit=v[1], category_ids=list(labels), required_condition_keys=['configuration_scope']) for k,v in METRICS.items()],
            sources=[dict(source_id='source_'+p.id, label=p.label, status='available' if store.get('source',p.id) else 'unavailable') for p in sources.CATALOG],
            input_kinds=['query', 'product_ref', 'link', 'text'], upload_mime_types=[]))

    @router.get('/products/search', response_model=m.Envelope[m.SearchResult], operation_id='liveSearchProducts')
    def search(q: Annotated[str, Query(min_length=1, max_length=300)], limit: Annotated[int, Query(ge=1, le=50)] = 20):
        found = sources.matches(q)
        if not found:
            found = [p for p in sources.CATALOG if sources.NORMALIZE(q) in sources.NORMALIZE(p.label+' '+p.brand)]
        return envelope(dict(items=[sources.product(p) for p in found[:limit]], next_cursor=None, coverage='indexed_sources'))

    @router.get('/products/{product_id}', response_model=m.Envelope[m.Product], operation_id='liveGetProduct')
    def get_product(product_id: m.Id):
        if product_id not in sources.BY_ID:
            raise HTTPException(404, '尚未覆盖此型号。')
        return envelope(sources.product(sources.BY_ID[product_id]))

    def validate(body):
        if any(i.kind == 'asset_ref' for i in body.inputs):
            raise HTTPException(422, '真实模式尚未支持图片OCR，请使用型号、文字或分享链接。')
        for i in body.inputs:
            if i.kind == 'product_ref' and i.payload.product_id not in sources.BY_ID:
                raise HTTPException(422, '尚未覆盖此产品。')
            if i.kind == 'product_ref' and i.payload.variant_id not in (None, i.payload.product_id+'_scope'):
                raise HTTPException(422, '尚未覆盖此配置。')
            if i.kind == 'link' and (i.payload.url.username or i.payload.url.password):
                raise HTTPException(422, '链接不能携带登录信息。')
        for a in body.alternatives:
            if len(a.items) != 1 or a.items[0].quantity != 1:
                raise HTTPException(422, '真实试验版每个方案仅支持一台设备，暂不汇总套装。')
            item = a.items[0]
            if item.product_id not in sources.BY_ID or item.variant_id not in (None, item.product_id+'_scope'):
                raise HTTPException(422, '产品或配置不在已验证目录中。')
        ids = [a.alternative_id for a in body.alternatives]
        if len(ids) != len(set(ids)):
            raise HTTPException(422, '方案编号不能重复。')

    @router.post('/tasks', status_code=201, response_model=m.Envelope[m.Task], operation_id='liveCreateTask')
    def create(body: m.TaskCreate, session: Session, key: Key, response: Response):
        validate(body)
        owner = store.owner(session)
        def action():
            task = dict(task_id=uid('task'), revision=1, **body.model_dump(mode='json'), active_run=None, latest_result_id=None,
                        result_is_current=False, created_at=sources.now(), updated_at=sources.now())
            # Product references bypass fuzzy recognition while retaining exact configured scope.
            if not task['alternatives']:
                task['alternatives'] = [dict(alternative_id='alt_'+i.payload.product_id, label=sources.BY_ID[i.payload.product_id].label,
                    items=[dict(product_id=i.payload.product_id, variant_id=i.payload.product_id+'_scope', quantity=1)]) for i in body.inputs if i.kind == 'product_ref']
            return store.start(owner, task, 'initial')
        task = store.write(owner, key, 'POST tasks', body.model_dump(mode='json'), action)
        response.headers['Task-Revision'] = str(task['revision'])
        return envelope(task)

    @router.get('/tasks/{task_id}', response_model=m.Envelope[m.Task], operation_id='liveGetTask')
    def get_task(task_id: m.Id, session: Session, response: Response):
        task = store.task(store.owner(session), task_id)
        response.headers['Task-Revision'] = str(task['revision'])
        return envelope(task)

    @router.patch('/tasks/{task_id}', response_model=m.Envelope[m.Task], operation_id='livePatchTask')
    def patch(task_id: m.Id, body: m.TaskPatch, session: Session, key: Key, response: Response, revision: Revision = None):
        owner = store.owner(session)
        def action():
            task = store.task(owner, task_id)
            if revision != str(task['revision']):
                raise HTTPException(412, '任务版本已变化，请先刷新。')
            task.update(body.model_dump(mode='json', exclude_unset=True))
            validate(m.TaskCreate(inputs=task['inputs'], alternatives=task['alternatives'], constraints=task['constraints']))
            task['revision'] += 1
            return store.start(owner, task, 'conditions_changed')
        task = store.write(owner, key, 'PATCH '+task_id, body.model_dump(mode='json', exclude_unset=True), action)
        response.headers['Task-Revision'] = str(task['revision'])
        return envelope(task)

    @router.get('/runs/{run_id}', response_model=m.Envelope[m.Run], operation_id='liveGetRun')
    def get_run(run_id: m.Id, session: Session):
        owner = store.owner(session); record = store.get('run_owner:'+owner, run_id)
        if record is None:
            raise HTTPException(404, '执行批次不存在。')
        run = store.task(owner, record['task_id'])['active_run']
        if run['run_id'] != run_id:
            raise HTTPException(409, '执行批次已更新，请刷新任务。')
        return envelope(run)

    @router.get('/tasks/{task_id}/results/{result_id}', response_model=m.Envelope[m.Result], operation_id='liveGetResult')
    def get_result(task_id: m.Id, result_id: m.Id, session: Session):
        owner = store.owner(session); store.task(owner, task_id)
        result = store.get('result:'+owner+':'+task_id, result_id)
        if result is None:
            raise HTTPException(404, '结果尚不存在。')
        return envelope(result)

    @router.get('/tasks/{task_id}/evidence/{evidence_id}', response_model=m.Envelope[m.Evidence], operation_id='liveGetEvidence')
    def get_evidence(task_id: m.Id, evidence_id: m.Id, session: Session, version: Annotated[int, Query(ge=1)] = 1):
        owner = store.owner(session); store.task(owner, task_id)
        evidence = store.get('evidence:'+owner+':'+task_id, evidence_id)
        if evidence is None or version != 1:
            raise HTTPException(404, '证据版本不存在。')
        return envelope(evidence)

    return router
