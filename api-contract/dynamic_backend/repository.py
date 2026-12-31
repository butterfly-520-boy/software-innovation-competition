"""MySQL transactions and fenced background runs; Redis is never authoritative."""
from __future__ import annotations

from datetime import timedelta
from .common import BackendError, digest, issue, payload_hash, stamp, uid, utcnow
from urllib.parse import urlsplit

from sqlalchemy import create_engine, select, insert, update, delete, inspect
from sqlalchemy.dialects.mysql import insert as mysql_insert

from . import schema as s
from .contracts import DynamicTask
from . import evidence_reports
from .product_catalog import ProductCatalog
from .run_queue import RunQueue
from .ocr_repository import OcrRepository
from .source_transport import external_id, normalize_url, policy

COMPARISON_LIMIT = 6
REMOVED_PRODUCTS = '_removed_comparison_products'
ADDED_COMPARISON_LINKS = '_added_comparison_links'
AGENT_SOURCE_PRIORITY = '_agent_source_priority'


def link_key(url):
    canonical=normalize_url(url)
    route=policy(urlsplit(canonical).hostname or '')
    identifier=external_id(canonical)
    return ('jd',identifier) if route and route[0]=='jd' and identifier else ('url',canonical)


class Repository(OcrRepository):
    def __init__(self,settings):
        self.settings=settings
        self.engine=create_engine(settings.database_url,pool_pre_ping=True,pool_recycle=1800,pool_size=5,max_overflow=5,
            isolation_level='READ COMMITTED',connect_args={'connect_timeout':5,'read_timeout':15,'write_timeout':15})
        self.runs = RunQueue(self.engine, settings)
        self.catalog = ProductCatalog(self.engine)

    def initialize(self):
        inspector=inspect(self.engine)
        existing=set(inspector.get_table_names())
        # Do not silently overwrite/alter a legacy database or fall back to SQLite.
        for name in existing & set(s.metadata.tables):
            cols={c['name']:c for c in inspector.get_columns(name)}
            if set(s.metadata.tables[name].columns.keys())-set(cols):
                raise RuntimeError(f'Legacy schema detected in {name}; a reviewed migration is required. No data was deleted.')
            for col in s.metadata.tables[name].columns:
                if getattr(col.type,'length',None) and getattr(cols[col.name]['type'],'length',0)<col.type.length:
                    raise RuntimeError(f'Legacy column width in {name}.{col.name}; no data was deleted.')
        s.metadata.create_all(self.engine)
        with self.engine.begin() as c:
            versions=c.execute(select(s.schema_revision.c.revision)).scalars().all()
            if versions and max(versions)!=s.SCHEMA_REVISION:
                raise RuntimeError('Unsupported schema revision')
            if not versions: c.execute(insert(s.schema_revision).values(revision=s.SCHEMA_REVISION,applied_at=utcnow()))

    def schema_ready(self):
        if not set(s.metadata.tables).issubset(set(inspect(self.engine).get_table_names())): return False
        with self.engine.connect() as c:
            return c.execute(select(s.schema_revision.c.revision).where(s.schema_revision.c.revision==s.SCHEMA_REVISION)).scalar()==s.SCHEMA_REVISION

    def _task(self,c,owner,task_id,lock=False):
        query=select(s.task).where(s.task.c.task_id==task_id,s.task.c.guest_session_hash==owner)
        row=c.execute(query.with_for_update() if lock else query).mappings().first()
        if not row: raise BackendError(404,'NOT_FOUND','任务不存在或不属于当前游客。')
        return row

    def _run_wire(self,row):
        return dict(run_id=row['run_id'],task_id=row['task_id'],task_revision=row['task_revision'],state=row['state'],stage=row['stage'],reason=row['reason'],
            result_id=row['result_id'],issues=row['issues'],confirmations=row['confirmations'],created_at=stamp(row['created_at']),updated_at=stamp(row['updated_at']),poll_after_ms=500 if row['state'] in ('queued','running') else 0)

    def _task_wire(self,c,row):
        run=c.execute(select(s.run).where(s.run.c.run_id==row['active_run_id'])).mappings().one()
        docs=c.execute(select(s.document).where(s.document.c.run_id==run['run_id']).order_by(s.document.c.document_id)).mappings().all()
        constraints={k:v for k,v in row['constraints_json'].items() if k not in (REMOVED_PRODUCTS,ADDED_COMPARISON_LINKS,AGENT_SOURCE_PRIORITY)}
        result=dict(task_id=row['task_id'],revision=row['revision'],inputs=row['inputs'],alternatives=row['alternatives'],constraints=constraints,
            active_run=self._run_wire(run),latest_result_id=row['latest_result_id'],result_is_current=bool(run['result_id'] and run['result_id']==row['latest_result_id'] and run['task_revision']==row['revision']),
            created_at=stamp(row['created_at']),updated_at=stamp(row['updated_at']),source_documents=[dict(document_id=d['document_id'],run_id=d['run_id'],source_kind=d['source_kind'],source_url=d['source_url'],platform_key=d['platform_key'],
                fetch_status=d['fetch_status'],message=d['metadata_json'].get('message',''),collected_at=stamp(d['collected_at']),snapshot_sha256=d['snapshot_sha256'],parser_version=d['parser_version'],external_id=d['metadata_json'].get('external_id'),title=d['metadata_json'].get('title'),origin=d['metadata_json'].get('origin','user_input'),normalized_identity=d['metadata_json'].get('normalized_identity'),asset_id=d['metadata_json'].get('asset_id'),ocr_revision=d['metadata_json'].get('ocr_revision')) for d in docs])
        return DynamicTask.model_validate(result).model_dump(mode='json')

    def get_task(self,owner,taskid):
        with self.engine.connect() as c: return self._task_wire(c,self._task(c,owner,taskid))

    def get_run(self,owner,runid):
        with self.engine.connect() as c:
            row=c.execute(select(s.run).join(s.task).where(s.run.c.run_id==runid,s.task.c.guest_session_hash==owner)).mappings().first()
            if not row: raise BackendError(404,'NOT_FOUND','执行批次不存在。')
            return self._run_wire(row)

    def history(self,owner,offset=0,limit=20):
        with self.engine.connect() as c:
            rows=c.execute(select(s.task).where(s.task.c.guest_session_hash==owner).order_by(s.task.c.created_at.desc(),s.task.c.task_id).offset(offset).limit(limit+1)).mappings().all()
            return dict(items=[self._task_wire(c,r) for r in rows[:limit]],next_cursor=str(offset+limit) if len(rows)>limit else None)

    def _replay(self,c,scope,key,payload):
        now=utcnow(); sk=digest(scope); kk=digest(key); ph=payload_hash(payload)
        # Unique insertion + FOR UPDATE serializes the same key across API processes.
        statement=mysql_insert(s.idempotency).values(scope_hash=sk,key_hash=kk,request_hash=ph,response_json=None,expires_at=now+timedelta(days=1))
        c.execute(statement.on_duplicate_key_update(scope_hash=statement.inserted.scope_hash))
        row=c.execute(select(s.idempotency).where(s.idempotency.c.scope_hash==sk,s.idempotency.c.key_hash==kk).with_for_update()).mappings().one()
        if row['expires_at']<=now:
            c.execute(update(s.idempotency).where(s.idempotency.c.scope_hash==sk,s.idempotency.c.key_hash==kk).values(request_hash=ph,response_json=None,expires_at=now+timedelta(days=1)))
            return sk,kk,None
        if row['request_hash']!=ph: raise BackendError(409,'IDEMPOTENCY_CONFLICT','同一重试键不能提交不同内容。')
        return sk,kk,row['response_json']

    def _save_replay(self,c,sk,kk,response):
        c.execute(update(s.idempotency).where(s.idempotency.c.scope_hash==sk,s.idempotency.c.key_hash==kk).values(response_json=response))

    def _validate_inputs(self,c,owner,inputs,alternatives,taskid=None):
        if len(inputs)>20: raise BackendError(422,'INPUT_LIMIT','资料已达20项，可在对比页移除不用的资料。')
        selected=[item for alt in alternatives for item in alt['items']]
        for source in inputs:
            if source['kind']=='asset_ref':
                self.validate_asset_input(c,owner,source,taskid)
            if source['kind']=='product_ref':selected.append(source['payload'])
        altids=[a['alternative_id'] for a in alternatives]
        if len(set(altids))!=len(altids): raise BackendError(422,'DUPLICATE_ALTERNATIVE','方案编号不能重复。')
        for item in selected:
            self._product_row(c,item['product_id'])
            if item.get('variant_id') and not c.execute(select(s.variant.c.variant_id).where(s.variant.c.variant_id==item['variant_id'],s.variant.c.product_id==item['product_id'])).first():
                raise BackendError(422,'UNKNOWN_VARIANT','配置不存在或不属于此产品。')
        # Private, user-title-only products must not be discoverable through ID guessing.
        refs={i['payload']['product_id'] for i in inputs if i['kind']=='product_ref'} | {i['product_id'] for a in alternatives for i in a['items']}
        for pid in refs:
            self._product_visible(c,owner,pid)

    def _new_run(self,c,task_id,revision,reason):
        rid=uid('run'); now=utcnow()
        c.execute(insert(s.run).values(run_id=rid,task_id=task_id,task_revision=revision,state='queued',stage='resolve',reason=reason,result_id=None,
            issues=[],confirmations=[],attempts=0,lease_token=None,lease_until=None,created_at=now,updated_at=now))
        c.execute(insert(s.outbox).values(run_id=rid,next_delivery_at=now))
        return rid

    def create(self,owner,key,body):
        with self.engine.begin() as c:
            sk,kk,replay=self._replay(c,owner+'|POST tasks',key,body)
            if replay: return replay
            self._validate_inputs(c,owner,body['inputs'],body['alternatives'])
            tid=uid('task'); now=utcnow()
            c.execute(insert(s.task).values(task_id=tid,guest_session_hash=owner,revision=1,entry_kind=body['inputs'][0]['entry'],inputs=body['inputs'],constraints_json={k:v for k,v in body['constraints'].items() if k!=AGENT_SOURCE_PRIORITY},alternatives=body['alternatives'],
                state='queued',stage='resolve',active_run_id='pending',latest_result_id=None,created_at=now,updated_at=now))
            rid=self._new_run(c,tid,1,'initial')
            c.execute(update(s.task).where(s.task.c.task_id==tid).values(active_run_id=rid))
            result=self._task_wire(c,self._task(c,owner,tid)); self._save_replay(c,sk,kk,result)
            return result

    def _latest_comparison(self,c,task):
        if not task['latest_result_id']:
            return {}
        return c.execute(select(s.result.c.result_json).where(
            s.result.c.result_id==task['latest_result_id'],s.result.c.task_id==task['task_id'])).scalar() or {}

    def _remove_comparison(self,c,task,body):
        index=body.get('input_index')
        if index is not None:
            if index >= len(task['inputs']):
                raise BackendError(404,'INPUT_NOT_FOUND','找不到这一项资料，请刷新对比。')
            task['inputs']=[source for i,source in enumerate(task['inputs']) if i != index]
            return
        latest=self._latest_comparison(c,task)
        alternatives=latest.get('alternatives',[])
        removed=next((a for a in alternatives if a['alternative_id']==body['alternative_id']),None)
        if not removed:
            raise BackendError(404,'COMPARISON_ITEM_NOT_FOUND','找不到这个对比商品，请刷新对比。')
        retained={item['product_id'] for a in alternatives if a['alternative_id']!=removed['alternative_id'] for item in a['items']}
        product_ids={item['product_id'] for item in removed['items']}-retained
        task['alternatives']=[a for a in task['alternatives'] if a['alternative_id']!=removed['alternative_id']]
        excluded=set(task['constraints_json'].get(REMOVED_PRODUCTS,[]))
        if not product_ids:
            return
        references=set(c.execute(select(s.association.c.source_product_id).where(
            s.association.c.run_id==latest['run_id'],s.association.c.target_product_id.in_(product_ids),
            s.association.c.decision.in_(('model_reference','exact_variant')),
            s.association.c.source_product_id.is_not(None))).scalars())
        # Previously attached model references remain usable as evidence without becoming standalone candidates.
        task['constraints_json']={**task['constraints_json'],REMOVED_PRODUCTS:sorted(excluded | product_ids | (references-retained))}
        # Only direct retailer links can be removed by SKU. Shared notes and reviews are independent inputs.
        matched_links=set()
        docs=c.execute(select(s.document.c.source_url,s.document.c.metadata_json,s.product_source.c.product_id)
            .join(s.product_source).where(s.document.c.run_id==latest['run_id'],
                s.document.c.source_kind=='retailer',s.product_source.c.product_id.in_(product_ids))).mappings()
        for doc in docs:
            url=doc['source_url']
            if url and doc['metadata_json'].get('origin')!='ranked_catalog':
                matched_links.add(link_key(url))
            if (sku := doc['metadata_json'].get('external_id')) and url and policy(urlsplit(url).hostname or '')==('jd','retailer'):
                matched_links.add(('jd',sku))
        task['inputs']=[source for source in task['inputs'] if not (
            source['kind']=='link' and link_key(source['payload']['url']) in matched_links or
            source['kind']=='product_ref' and source['payload']['product_id'] in product_ids)]

    def _append_comparison_inputs(self,c,task,new_inputs,add_to_comparison):
        existing={link_key(i['payload']['url']) for i in task['inputs'] if i['kind']=='link'}
        excluded=set(task['constraints_json'].get(REMOVED_PRODUCTS,[]))
        alternatives=self._latest_comparison(c,task).get('alternatives',[])
        full=len(alternatives)>=COMPARISON_LIMIT
        compared={item['product_id'] for alternative in alternatives for item in alternative['items']}
        for source in new_inputs:
            if source['kind']!='link':
                if source['kind']=='product_ref':
                    pid=source['payload']['product_id']
                    if full and pid not in compared:
                        raise BackendError(422,'COMPARISON_LIMIT','已有6个对比商品，移除一个后即可继续添加。')
                    excluded.discard(pid)
                continue
            url=normalize_url(source['payload']['url'])
            identifier=link_key(url)
            if identifier in existing:
                raise BackendError(409,'LINK_ALREADY_ADDED','这个链接已在当前对比中。')
            existing.add(identifier)
            platform,kind=policy(urlsplit(url).hostname or '') or (None,None)
            if (kind=='retailer' or add_to_comparison) and full:
                raise BackendError(422,'COMPARISON_LIMIT','已有6个对比商品，移除一个后即可继续添加。')
            if excluded and platform:
                sku=external_id(url)
                pid=c.execute(select(s.identity.c.product_id).where(s.identity.c.platform_key==platform,
                    s.identity.c.identity_kind==('platform_sku' if sku else 'source_url'),
                    s.identity.c.external_id==(sku or digest(url)))).scalar()
                excluded.discard(pid)
        if REMOVED_PRODUCTS in task['constraints_json']:
            task['constraints_json']={**task['constraints_json'],REMOVED_PRODUCTS:sorted(excluded)}
        if add_to_comparison:
            additions=set(task['constraints_json'].get(ADDED_COMPARISON_LINKS,[]))
            additions.update(normalize_url(source['payload']['url']) for source in new_inputs if source['kind']=='link')
            task['constraints_json']={**task['constraints_json'],ADDED_COMPARISON_LINKS:sorted(additions)}
        task['inputs']=task['inputs']+new_inputs

    def mutate(self,owner,key,taskid,revision,body,operation='patch',expected_run_id=None,agent_job_id=None,agent_priority=None):
        with self.engine.begin() as c:
            replay_body=body if agent_priority is None else dict(body=body,agent_priority=agent_priority)
            sk,kk,replay=self._replay(c,owner+'|'+operation+' '+taskid,key,replay_body)
            if replay: return replay
            task=dict(self._task(c,owner,taskid,lock=True))
            if expected_run_id is not None and task['active_run_id']!=expected_run_id:
                raise BackendError(412,'REVISION_CONFLICT','分析批次已改变，Agent不会覆盖用户操作。')
            report=None
            if agent_job_id is not None:
                agent=c.execute(select(s.agent_job.c.state,s.agent_job.c.report_json).where(
                    s.agent_job.c.job_id==agent_job_id,s.agent_job.c.task_id==taskid).with_for_update()).mappings().first()
                if not agent or agent['state']!='running':raise BackendError(409,'AGENT_STOPPED','Agent已停止。')
                report=agent['report_json']
            if revision!=str(task['revision']): raise BackendError(412,'REVISION_CONFLICT','任务条件已改变，请先刷新。',current_revision=task['revision'])
            target=None
            if agent_priority is not None:
                # Internal keyword parameter, never a public request/constraint field.
                if (not isinstance(agent_priority,dict) or set(agent_priority)!={'product_id','kind'}
                        or agent_priority['kind'] not in ('official','media','price')
                        or not report or report.get('mode')!='purchase' or operation!='refresh'
                        or report.get('current_result_id')!=task['latest_result_id']
                        or report.get('expected_revision')!=task['revision']
                        or report.get('expected_run_id')!=task['active_run_id']):
                    raise BackendError(422,'AGENT_PRIORITY_INVALID','补查计划不属于当前有效的选购任务。')
                latest=self._latest_comparison(c,task)
                pid=agent_priority['product_id']
                if latest.get('run_id')!=task['active_run_id'] or not any(
                        len(a['items'])==1 and a['items'][0]['product_id']==pid and a['items'][0]['quantity']==1
                        for a in latest.get('alternatives',[])):
                    raise BackendError(422,'AGENT_PRIORITY_INVALID','补查对象不属于当前候选。')
                self._product_visible(c,owner,pid)
                profile=c.execute(select(s.profile.c.normalized_json).where(s.profile.c.product_id==pid)).scalar()
                if not profile or profile.get('status')!='identified' or not profile.get('model_key'):
                    raise BackendError(422,'AGENT_PRIORITY_INVALID','补查对象尚未唯一识别。')
                target=dict(model_key=profile['model_key'],kind=agent_priority['kind'])
            task['constraints_json']={k:v for k,v in task['constraints_json'].items() if k!=AGENT_SOURCE_PRIORITY}
            if operation=='append':
                self._append_comparison_inputs(c,task,body['inputs'],body.get('add_to_comparison',False))
            elif operation=='remove_comparison':
                self._remove_comparison(c,task,body)
            elif operation=='ocr_review':
                task['inputs']=self.review_asset_for_task(c,owner,task,body)
            elif operation=='patch':
                if 'constraints' in body:
                    comparison={k:v for k,v in task['constraints_json'].items() if k in (REMOVED_PRODUCTS,ADDED_COMPARISON_LINKS)}
                    task['constraints_json']={**{k:v for k,v in body['constraints'].items() if k!=AGENT_SOURCE_PRIORITY}, **comparison}
                if 'alternatives' in body: task['alternatives']=body['alternatives']
            if operation=='remove_comparison' and ADDED_COMPARISON_LINKS in task['constraints_json']:
                retained_links={normalize_url(i['payload']['url']) for i in task['inputs'] if i['kind']=='link'}
                task['constraints_json']={**task['constraints_json'],ADDED_COMPARISON_LINKS:sorted(
                    retained_links.intersection(task['constraints_json'][ADDED_COMPARISON_LINKS]))}
            self._validate_inputs(c,owner,task['inputs'],task['alternatives'],taskid)
            changed=operation!='refresh'
            oldrun=c.execute(select(s.run).where(s.run.c.run_id==task['active_run_id']).with_for_update()).mappings().one()
            if oldrun['state'] in ('queued','running','needs_confirmation'):
                c.execute(update(s.run).where(s.run.c.run_id==oldrun['run_id']).values(state='superseded',lease_token=None,lease_until=None,updated_at=utcnow()))
                c.execute(delete(s.outbox).where(s.outbox.c.run_id==oldrun['run_id']))
            revision_value=task['revision']+int(changed)
            reason='inputs_changed' if operation in ('append','ocr_review') else body.get('reason','refresh') if operation=='refresh' else 'conditions_changed'
            rid=self._new_run(c,taskid,revision_value,reason)
            if target:task['constraints_json'][AGENT_SOURCE_PRIORITY]={**target,'run_id':rid}
            c.execute(update(s.task).where(s.task.c.task_id==taskid).values(inputs=task['inputs'],constraints_json=task['constraints_json'],alternatives=task['alternatives'],revision=revision_value,
                active_run_id=rid,state='queued',stage='resolve',updated_at=utcnow()))
            result=self._task_wire(c,self._task(c,owner,taskid)); self._save_replay(c,sk,kk,result)
            return result

    # Existing API and workers use this facade. Only the run queue owns lease transitions.
    def claim(self, runid):
        return self.runs.claim(runid)

    def heartbeat(self, runid, token):
        return self.runs.heartbeat(runid, token)

    def dispatch(self, enqueue, limit=20):
        return self.runs.dispatch(enqueue, limit)

    def retry(self, runid, token):
        return self.runs.retry(runid, token)

    def _product_row(self, c, pid):
        return self.catalog.product_row(c, pid)

    def _product_visible(self, c, owner, pid):
        return self.catalog.visible(c, owner, pid)

    def product_wire(self, c, row):
        return self.catalog.product_wire(c, row)

    def get_product(self, owner, pid):
        return self.catalog.get_product(owner, pid)

    def search(self, query, limit=20, offset=0):
        return self.catalog.search(query, limit, offset)

    def indexed_sources(self, product_ids, queries):
        return self.catalog.indexed_sources(product_ids, queries)

    def save_product(self, c, parsed):
        return self.catalog.save_product(c, parsed)

    def save_profile(self, c, pid, identity):
        return self.catalog.save_profile(c, pid, identity)

    def get_result(self,owner,taskid,resultid):
        with self.engine.connect() as c:
            self._task(c,owner,taskid)
            row=c.execute(select(s.result.c.result_json).where(s.result.c.task_id==taskid,s.result.c.result_id==resultid)).scalar()
            if row is None: raise BackendError(404,'RESULT_NOT_FOUND','没有该结果版本。')
            return row

    def associations(self,owner,taskid):
        with self.engine.connect() as c:
            task=self._task(c,owner,taskid)
            rows=c.execute(select(s.association).where(s.association.c.run_id==task['active_run_id'])).mappings().all()
            return [dict(association_id=r['association_id'],target_product_id=r['target_product_id'],source_product_id=r['source_product_id'],document_id=r['document_id'],decision=r['decision'],details=r['details_json']) for r in rows]

    def discoveries(self,owner,taskid):
        with self.engine.connect() as c:
            task=self._task(c,owner,taskid)
            rows=c.execute(select(s.discovery).where(s.discovery.c.run_id==task['active_run_id'])).mappings().all()
            return [dict(attempt_id=r['attempt_id'],target_product_id=r['target_product_id'],details=r['details_json']) for r in rows]

    def get_evidence(self,owner,taskid,eid,version):
        with self.engine.connect() as c:
            self._task(c,owner,taskid)
            row=c.execute(select(s.evidence,s.document.c.source_url,s.document.c.source_kind,s.document.c.platform_key,s.document.c.collected_at,s.document.c.metadata_json,s.document.c.snapshot_sha256)
                .join(s.document).where(s.document.c.task_id==taskid,s.evidence.c.evidence_id==eid,s.evidence.c.version==version)).mappings().first()
            if not row: raise BackendError(404,'EVIDENCE_NOT_FOUND','没有该证据版本。')
            return self.evidence_wire(row)

    def get_audit(self,owner,taskid,resultid):
        with self.engine.connect() as c:
            self._task(c,owner,taskid)
            row=c.execute(select(s.audit.c.report_json).join(s.result).where(s.result.c.task_id==taskid,s.audit.c.result_id==resultid)).scalar()
            if row is None:raise BackendError(404,'AUDIT_NOT_FOUND','该结果没有证据核对记录，请刷新分析生成新记录。')
            return row

    def _read_report(self, owner, taskid, project):
        with self.engine.connect() as c:
            task = self._task(c, owner, taskid)
            return project(c, task)

    def price_report(self, owner, taskid):
        return self._read_report(owner, taskid, evidence_reports.price_report)

    def review_report(self, owner, taskid):
        return self._read_report(owner, taskid, evidence_reports.review_report)

    def video_report(self, owner, taskid):
        return self._read_report(owner, taskid, evidence_reports.video_report)

    evidence_wire = staticmethod(evidence_reports.evidence_wire)

    def store_asset(self,owner,assetid,mime,size,sha,key):
        now=utcnow()
        with self.engine.begin() as c: c.execute(insert(s.asset).values(asset_id=assetid,guest_session_hash=owner,mime_type=mime,size_bytes=size,sha256=sha,storage_key=key,created_at=now))
        return dict(asset_id=assetid,mime_type=mime,size_bytes=size,state='stored',created_at=stamp(now))

    def asset_for(self,owner,assetid):
        with self.engine.connect() as c:
            row=c.execute(select(s.asset).where(s.asset.c.asset_id==assetid,s.asset.c.guest_session_hash==owner)).mappings().first()
            if row is None: raise BackendError(404,'ASSET_NOT_FOUND','没有该上传材料。')
            return dict(row)
