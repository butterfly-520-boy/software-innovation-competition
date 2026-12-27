"""MySQL transactions and fenced background runs; Redis is never authoritative."""
from __future__ import annotations

from datetime import datetime, timezone, timedelta
from hashlib import sha256
import json
from uuid import uuid4
from urllib.parse import urlsplit

from sqlalchemy import create_engine, select, insert, update, delete, and_, or_, inspect, text
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.exc import IntegrityError

import models as m
from . import schema as s
from .contracts import DynamicProduct, DynamicTask
from .ocr_repository import OcrRepository
from .sources import external_id, normalize_url, policy

COMPARISON_LIMIT = 6
REMOVED_PRODUCTS = '_removed_comparison_products'
ADDED_COMPARISON_LINKS = '_added_comparison_links'


def link_key(url):
    canonical=normalize_url(url)
    route=policy(urlsplit(canonical).hostname or '')
    identifier=external_id(canonical)
    return ('jd',identifier) if route and route[0]=='jd' and identifier else ('url',canonical)


def utcnow(): return datetime.now(timezone.utc).replace(tzinfo=None)
def stamp(value): return value.replace(tzinfo=timezone.utc).isoformat() if value else None
def uid(prefix): return prefix+'_'+uuid4().hex
def digest(value): return sha256(value.encode()).hexdigest()
def payload_hash(value): return digest(json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':')))
def issue(code,message,retryable=False): return dict(code=code,message=message[:300],retryable=retryable,evidence_refs=[])


class BackendError(Exception):
    def __init__(self,status,code,message,**details):
        self.status,self.code,self.message,self.details=status,code,message,details
        super().__init__(message)


class Repository(OcrRepository):
    def __init__(self,settings):
        self.settings=settings
        self.engine=create_engine(settings.database_url,pool_pre_ping=True,pool_recycle=1800,pool_size=5,max_overflow=5,
            isolation_level='READ COMMITTED',connect_args={'connect_timeout':5,'read_timeout':15,'write_timeout':15})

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
        constraints={k:v for k,v in row['constraints_json'].items() if k not in (REMOVED_PRODUCTS,ADDED_COMPARISON_LINKS)}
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
            c.execute(insert(s.task).values(task_id=tid,guest_session_hash=owner,revision=1,entry_kind=body['inputs'][0]['entry'],inputs=body['inputs'],constraints_json=body['constraints'],alternatives=body['alternatives'],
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

    def mutate(self,owner,key,taskid,revision,body,operation='patch',expected_run_id=None,agent_job_id=None):
        with self.engine.begin() as c:
            sk,kk,replay=self._replay(c,owner+'|'+operation+' '+taskid,key,body)
            if replay: return replay
            task=dict(self._task(c,owner,taskid,lock=True))
            if expected_run_id is not None and task['active_run_id']!=expected_run_id:
                raise BackendError(412,'REVISION_CONFLICT','分析批次已改变，Agent不会覆盖用户操作。')
            if agent_job_id is not None:
                agent_state=c.execute(select(s.agent_job.c.state).where(s.agent_job.c.job_id==agent_job_id,s.agent_job.c.task_id==taskid).with_for_update()).scalar()
                if agent_state!='running':raise BackendError(409,'AGENT_STOPPED','Agent已停止。')
            if revision!=str(task['revision']): raise BackendError(412,'REVISION_CONFLICT','任务条件已改变，请先刷新。',current_revision=task['revision'])
            if operation=='append':
                self._append_comparison_inputs(c,task,body['inputs'],body.get('add_to_comparison',False))
            elif operation=='remove_comparison':
                self._remove_comparison(c,task,body)
            elif operation=='ocr_review':
                task['inputs']=self.review_asset_for_task(c,owner,task,body)
            elif operation=='patch':
                if 'constraints' in body:
                    comparison={k:v for k,v in task['constraints_json'].items() if k in (REMOVED_PRODUCTS,ADDED_COMPARISON_LINKS)}
                    task['constraints_json']={**body['constraints'], **comparison}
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
            c.execute(update(s.task).where(s.task.c.task_id==taskid).values(inputs=task['inputs'],constraints_json=task['constraints_json'],alternatives=task['alternatives'],revision=revision_value,
                active_run_id=rid,state='queued',stage='resolve',updated_at=utcnow()))
            result=self._task_wire(c,self._task(c,owner,taskid)); self._save_replay(c,sk,kk,result)
            return result

    def claim(self,runid):
        with self.engine.begin() as c:
            initial=c.execute(select(s.run.c.task_id).where(s.run.c.run_id==runid)).scalar()
            if initial is None: return None
            # Every multi-row write locks task -> run, preventing mutate/claim deadlocks.
            task=dict(c.execute(select(s.task).where(s.task.c.task_id==initial).with_for_update()).mappings().one())
            row=c.execute(select(s.run).where(s.run.c.run_id==runid).with_for_update()).mappings().first()
            if not row or row['state'] not in ('queued','running') or (row['state']=='running' and row['lease_until'] and row['lease_until']>utcnow()): return None
            if task['active_run_id']!=runid: return None
            if row['attempts']>=self.settings.max_attempts:
                c.execute(update(s.run).where(s.run.c.run_id==runid).values(state='failed',issues=[issue('retry_limit','任务多次中断，已停止自动重试。',True)],lease_token=None,lease_until=None,updated_at=utcnow()))
                c.execute(update(s.task).where(s.task.c.task_id==task['task_id']).values(state='failed',updated_at=utcnow()))
                c.execute(delete(s.outbox).where(s.outbox.c.run_id==runid)); return None
            token=uid('lease'); now=utcnow()
            c.execute(update(s.run).where(s.run.c.run_id==runid).values(state='running',stage='acquire',lease_token=token,lease_until=now+timedelta(seconds=self.settings.lease_seconds),attempts=row['attempts']+1,updated_at=now))
            c.execute(update(s.task).where(s.task.c.task_id==task['task_id']).values(state='running',stage='acquire',updated_at=now))
            task['run_id']=runid; task['lease_token']=token; task['reason']=row['reason']
            return task

    def heartbeat(self,runid,token):
        with self.engine.begin() as c:
            return c.execute(update(s.run).where(s.run.c.run_id==runid,s.run.c.lease_token==token,s.run.c.state=='running').values(lease_until=utcnow()+timedelta(seconds=self.settings.lease_seconds))).rowcount==1

    def dispatch(self,enqueue,limit=20):
        count=0; now=utcnow()
        with self.engine.begin() as c:
            rows=c.execute(select(s.outbox).join(s.run).where(s.outbox.c.next_delivery_at<=now,
                or_(s.run.c.state=='queued',and_(s.run.c.state=='running',or_(s.run.c.lease_until<=now,s.run.c.lease_until.is_(None))))).limit(limit).with_for_update(skip_locked=True)).mappings().all()
            for row in rows:
                enqueue(row['run_id'])
                c.execute(update(s.outbox).where(s.outbox.c.run_id==row['run_id']).values(next_delivery_at=now+timedelta(seconds=self.settings.dispatch_seconds)))
                count+=1
        return count

    def retry(self,runid,token):
        with self.engine.begin() as c:
            initial=c.execute(select(s.run.c.task_id).where(s.run.c.run_id==runid)).scalar()
            if initial is None: return
            c.execute(select(s.task.c.task_id).where(s.task.c.task_id==initial).with_for_update()).first()
            row=c.execute(select(s.run).where(s.run.c.run_id==runid,s.run.c.lease_token==token).with_for_update()).mappings().first()
            if not row: return
            state='failed' if row['attempts']>=self.settings.max_attempts else 'queued'
            c.execute(update(s.run).where(s.run.c.run_id==runid).values(state=state,lease_token=None,lease_until=None,
                issues=[issue('worker_error','后台处理暂时失败；任务已记录，可重试。',True)],updated_at=utcnow()))
            c.execute(update(s.task).where(s.task.c.task_id==row['task_id'],s.task.c.active_run_id==runid).values(state=state,updated_at=utcnow()))
            if state=='queued': c.execute(update(s.outbox).where(s.outbox.c.run_id==runid).values(next_delivery_at=utcnow()+timedelta(seconds=self.settings.retry_seconds)))
            else: c.execute(delete(s.outbox).where(s.outbox.c.run_id==runid))

    def _product_row(self,c,pid):
        row=c.execute(select(s.product).where(s.product.c.product_id==pid)).mappings().first()
        if not row: raise BackendError(404,'PRODUCT_NOT_FOUND','尚未建立该产品记录。')
        return row

    def _product_visible(self,c,owner,pid):
        row=self._product_row(c,pid)
        if row['identity_status']!='user_claimed': return row
        private_sources=s.product_source.join(s.document,s.document.c.document_id==s.product_source.c.document_id).join(s.task,s.task.c.task_id==s.document.c.task_id)
        own=c.execute(select(s.product_source.c.product_id).select_from(private_sources)
            .where(s.product_source.c.product_id==pid,s.task.c.guest_session_hash==owner).limit(1)).first()
        if own:return row
        raise BackendError(404,'PRODUCT_NOT_FOUND','该记录不是公开索引产品。')

    def product_wire(self,c,row):
        variants=c.execute(select(s.variant).where(s.variant.c.product_id==row['product_id'])).mappings().all()
        metric_query=select(s.evidence.c.metric_key).join(s.document).where(s.evidence.c.product_id==row['product_id'])
        if row['identity_status']!='user_claimed':metric_query=metric_query.where(s.document.c.source_kind!='asset')
        metrics=c.execute(metric_query.distinct()).scalars().all()
        identities=c.execute(select(s.identity.c.platform_key,s.identity.c.external_id,s.identity.c.identity_kind,s.identity.c.verification_status).where(s.identity.c.product_id==row['product_id'])).mappings().all()
        profile=c.execute(select(s.profile.c.normalized_json).where(s.profile.c.product_id==row['product_id'])).scalar()
        return DynamicProduct(product_id=row['product_id'],category_id=row['category_key'] or 'unclassified',brand=row['brand'] or '未识别',model=row['model_label'],aliases=row['aliases'],
            variants=[dict(variant_id=v['variant_id'],product_id=row['product_id'],label='已提取配置',attributes=v['attributes']) for v in variants],available_metric_ids=metrics,identity_status=row['identity_status'],identities=[dict(i) for i in identities],normalized_identity=profile).model_dump(mode='json')

    def get_product(self,owner,pid):
        with self.engine.connect() as c: return self.product_wire(c,self._product_visible(c,owner,pid))

    def search(self,query,limit=20,offset=0):
        escaped=query.replace('\\','\\\\').replace('%','\\%').replace('_','\\_')
        with self.engine.connect() as c:
            rows=c.execute(select(s.product).where(s.product.c.identity_status!='user_claimed',s.product.c.model_label.like('%'+escaped+'%',escape='\\')).order_by(s.product.c.product_id).offset(offset).limit(limit+1)).mappings().all()
            return dict(items=[self.product_wire(c,r) for r in rows[:limit]],next_cursor=str(offset+limit) if len(rows)>limit else None,coverage='indexed_sources')

    def indexed_sources(self,product_ids,queries):
        with self.engine.connect() as c:
            ids=set(product_ids)
            for query in queries:
                exact=c.execute(select(s.product.c.product_id).where(s.product.c.model_label==query.strip(),s.product.c.identity_status!='user_claimed').limit(2)).scalars().all()
                if len(exact)==1: ids.add(exact[0])
            if not ids: return []
            rows=c.execute(select(s.document.c.source_url).join(s.product_source,s.product_source.c.document_id==s.document.c.document_id).where(s.product_source.c.product_id.in_(ids),
                s.document.c.source_kind!='asset',s.document.c.source_url.is_not(None)).order_by(s.document.c.collected_at.desc()).limit(30)).scalars().all()
            return list(dict.fromkeys(rows))[:6]

    def save_product(self,c,parsed):
        # Match only a source's explicit identity or exact source URL. Never fuzzy-merge titles.
        platform=parsed.platform or 'unknown'
        identity_kind='platform_sku' if parsed.external_id else 'source_url'
        external=parsed.external_id or digest(parsed.url)
        found=c.execute(select(s.identity.c.product_id).where(s.identity.c.platform_key==platform,s.identity.c.identity_kind==identity_kind,s.identity.c.external_id==external)).scalar()
        if found: return found
        if parsed.source_kind=='asset':
            pid=uid('product')
            c.execute(insert(s.product).values(product_id=pid,brand=parsed.brand,model_label=parsed.title[:300],category_key=parsed.category,identity_status='user_claimed',aliases=[],created_at=utcnow()))
            c.execute(insert(s.identity).values(identity_id=uid('identity'),product_id=pid,variant_id=None,platform_key=platform,external_id=external,identity_kind=identity_kind,verification_status='user_confirmed'))
            return pid
        url_key=digest(parsed.url)
        # A public ranking URL identifies a collection, not any one SKU.
        product_page = parsed.origin != 'ranked_catalog'
        prior=c.execute(select(s.identity.c.product_id).where(s.identity.c.platform_key==platform,s.identity.c.identity_kind=='source_url',s.identity.c.external_id==url_key)).scalar() if product_page else None
        # Learning a main SKU on the same source promotes an unresolved URL record,
        # rather than creating duplicates when an adapter improves. Conflicting known
        # SKUs do not automatically merge merely because a URL was reused.
        known=c.execute(select(s.identity.c.external_id).where(s.identity.c.product_id==prior,s.identity.c.identity_kind=='platform_sku')).scalars().all() if prior else []
        pid=prior if prior and not known else uid('product')
        if pid!=prior:
            c.execute(insert(s.product).values(product_id=pid,brand=parsed.brand,model_label=parsed.title[:300],category_key=parsed.category,
                identity_status=parsed.identity_status,aliases=[],created_at=utcnow()))
        if product_page and not prior and identity_kind!='source_url':
            c.execute(insert(s.identity).values(identity_id=uid('identity'),product_id=pid,variant_id=None,platform_key=platform,external_id=url_key,identity_kind='source_url',verification_status='source_extracted'))
        c.execute(insert(s.identity).values(identity_id=uid('identity'),product_id=pid,variant_id=None,platform_key=platform,external_id=external,identity_kind=identity_kind,verification_status='source_extracted'))
        return pid

    def get_result(self,owner,taskid,resultid):
        with self.engine.connect() as c:
            self._task(c,owner,taskid)
            row=c.execute(select(s.result.c.result_json).where(s.result.c.task_id==taskid,s.result.c.result_id==resultid)).scalar()
            if row is None: raise BackendError(404,'RESULT_NOT_FOUND','没有该结果版本。')
            return row

    def save_profile(self,c,pid,identity):
        data=identity.wire()
        statement=mysql_insert(s.profile).values(product_id=pid,normalized_json=data,normalizer_version=identity.version,updated_at=utcnow())
        c.execute(statement.on_duplicate_key_update(normalized_json=statement.inserted.normalized_json,normalizer_version=statement.inserted.normalizer_version,updated_at=statement.inserted.updated_at))
        if identity.status=='identified':c.execute(update(s.product).where(s.product.c.product_id==pid).values(brand=identity.brand,category_key=identity.category))
        attrs=identity.attributes
        if identity.status!='identified' or identity.scope=='model' or not attrs or any(v=='ambiguous' for v in attrs.values()):return None
        h=payload_hash(attrs)
        existing=c.execute(select(s.variant.c.variant_id).where(s.variant.c.product_id==pid,s.variant.c.attributes_hash==h)).scalar()
        if existing:return existing
        labels={'storage_gb':'存储容量/GB','ram_gb':'运行内存/GB','sales_region':'销售版本','model_number':'机型编号','bundle':'购买范围'}
        values=[dict(key=k,label=labels.get(k,k),value=dict(kind='text',value=str(v))) for k,v in attrs.items()]
        vid=uid('variant');c.execute(insert(s.variant).values(variant_id=vid,product_id=pid,attributes=values,attributes_hash=h,identity_status='extracted_unverified'));return vid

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

    def price_report(self,owner,taskid):
        from datetime import timezone
        from .price_data import validity
        with self.engine.connect() as c:
            task=self._task(c,owner,taskid);runid=task['active_run_id'];quotes=[]
            # Keep the price view on the same result as the comparison. Removed
            # products and rejected discoveries can still have source documents.
            selected=c.execute(select(s.result.c.result_json).where(s.result.c.run_id==runid,
                s.result.c.task_revision==task['revision'],s.result.c.result_id==task['latest_result_id'])).scalar()
            active={i['product_id'] for alt in (selected or {}).get('alternatives',[]) for i in alt['items']}
            docs=c.execute(select(s.document,s.product_source.c.product_id)
                .join(s.product_source,s.product_source.c.document_id==s.document.c.document_id)
                .where(s.document.c.run_id==runid)).mappings().all()
            references={}
            for row in c.execute(select(s.evidence.c.document_id,s.evidence.c.evidence_id,s.evidence.c.version)
                    .join(s.document,s.document.c.document_id==s.evidence.c.document_id)
                    .where(s.document.c.run_id==runid,s.evidence.c.metric_key=='purchase_cost')).mappings():
                references.setdefault(row['document_id'],[]).append(dict(evidence_id=row['evidence_id'],version=row['version']))
            linked=c.execute(select(s.association.c.document_id,s.association.c.target_product_id)
                .where(s.association.c.run_id==runid,s.association.c.decision.in_(('model_reference','exact_variant')))).mappings().all()
            for doc in docs:
                pid=doc['product_id']
                refs=references.get(doc['document_id'],[])
                for original in doc['metadata_json'].get('price_quotes',[]):
                    q=dict(original);q['selection']=validity(q,utcnow().replace(tzinfo=timezone.utc))
                    targets = ([row['target_product_id'] for row in linked if row['document_id']==doc['document_id']]
                               if q['quote_kind']=='official_store' else []) or [pid]
                    for target in dict.fromkeys(targets):
                        if target not in active:continue
                        quotes.append(dict(**q,document_id=doc['document_id'],product_id=target,source_url=doc['source_url'],collected_at=stamp(doc['collected_at']),snapshot_sha256=doc['snapshot_sha256'],
                            freshness='image_capture_time_unknown' if doc['source_kind']=='asset' else 'fresh_snapshot' if (utcnow()-doc['collected_at']).total_seconds()<=300 else 'stale_snapshot',evidence_refs=[dict(r) for r in refs] if q['selection'] in ('single_offer','screenshot_confirmed') else []))
            quotes.sort(key=lambda q: (q['selection'] not in ('single_offer','screenshot_confirmed'),
                q['currency'] != 'CNY', q['quote_kind'] == 'official_store', q['freshness'] == 'stale_snapshot'))
            return dict(task_id=taskid,run_id=runid,task_revision=task['revision'],quotes=quotes,notices=['公开网页标价并非个性化到手价；不自动换汇、计算补贴或推断最低价。','超过5分钟的报价快照标为陈旧，可刷新任务；刷新失败不会拿历史报价冒充新报价。'])

    def review_report(self,owner,taskid):
        from .media_data import MEDIA_SCALARS
        with self.engine.connect() as c:
            task=self._task(c,owner,taskid);runid=task['active_run_id'];measurements=[]
            rows=c.execute(select(s.evidence,s.document.c.source_url,s.document.c.source_kind,s.document.c.platform_key,s.document.c.collected_at,s.document.c.metadata_json,s.document.c.snapshot_sha256)
                .join(s.document).where(s.document.c.run_id==runid,s.evidence.c.metric_key.in_(MEDIA_SCALARS),s.evidence.c.evidence_type=='media_report')).mappings().all()
            result=c.execute(select(s.result.c.result_json).where(s.result.c.run_id==runid)).scalar()
            allowed={r['evidence_id'] for r in (result or {}).get('evidence_refs',[])}
            primary={i['product_id'] for a in (result or {}).get('alternatives',[]) for i in a['items']}
            links=c.execute(select(s.association).where(s.association.c.run_id==runid,s.association.c.decision.in_(['model_reference','exact_variant']))).mappings().all()
            for row in rows:
                if row['evidence_id'] not in allowed:continue
                targets={row['product_id']} & primary
                targets.update(a['target_product_id'] for a in links if a['document_id']==row['document_id'] and a['source_product_id']==row['product_id'] and a['target_product_id'] in primary)
                measurements.append(dict(target_product_ids=sorted(targets),evidence=self.evidence_wire(row)))
            return dict(task_id=taskid,run_id=runid,task_revision=task['revision'],measurements=measurements,notices=['只提供通过型号关联的媒体正文或公开实验表记录，视频时长、产品规格库和广告不作为实验室结果。','测试项目、系统、样机和编码按来源披露；条件未完整核实时不进行跨来源排名或平均。充电曲线在通用结果指标中返回。'])

    def video_report(self,owner,taskid):
        with self.engine.connect() as c:
            task=self._task(c,owner,taskid);runid=task['active_run_id'];videos=[]
            docs=c.execute(select(s.document).where(s.document.c.run_id==runid)).mappings().all()
            result=c.execute(select(s.result.c.result_json).where(s.result.c.run_id==runid)).scalar()
            primary={i['product_id'] for a in (result or {}).get('alternatives',[]) for i in a['items']}
            links=c.execute(select(s.association).where(s.association.c.run_id==runid,s.association.c.decision.in_(['model_reference','exact_variant']))).mappings().all()
            for doc in docs:
                metadata=doc['metadata_json'].get('video_metadata')
                if not metadata:continue
                pid=c.execute(select(s.product_source.c.product_id).where(s.product_source.c.document_id==doc['document_id'])).scalar()
                targets={pid} & primary
                targets.update(a['target_product_id'] for a in links if a['document_id']==doc['document_id'] and a['source_product_id']==pid and a['target_product_id'] in primary)
                videos.append(dict(document_id=doc['document_id'],target_product_ids=sorted(targets),source_url=doc['source_url'],collected_at=stamp(doc['collected_at']),snapshot_sha256=doc['snapshot_sha256'],video=metadata))
            return dict(task_id=taskid,run_id=runid,task_revision=task['revision'],videos=videos,notices=['账号ID匹配不等于平台认证；作者身份与视频型号分别核对。','目前只读取公开视频元数据；公开视频不保证匿名接口提供字幕，未将片长或分辨率作为商品测评。'])

    def evidence_wire(self,row):
        source=dict(kind='asset',asset_id=row['metadata_json']['asset_id'],locator=row['locator_json'],collected_at=stamp(row['collected_at'])) if row['source_kind']=='asset' else dict(kind='web',source_id=row['document_id'],title=(row['metadata_json'].get('title') or '公开来源')[:300],url=row['source_url'],collected_at=stamp(row['collected_at']),locator=row['locator_json'])
        return dict(evidence_id=row['evidence_id'],version=row['version'],product_id=row['product_id'],variant_id=row['variant_id'],metric_id=row['metric_key'],value=row['value_json'],
            conditions=row['conditions_json'],evidence_type=row['evidence_type'],extraction_status=row['review_status'],
            source=source)

    def store_asset(self,owner,assetid,mime,size,sha,key):
        now=utcnow()
        with self.engine.begin() as c: c.execute(insert(s.asset).values(asset_id=assetid,guest_session_hash=owner,mime_type=mime,size_bytes=size,sha256=sha,storage_key=key,created_at=now))
        return dict(asset_id=assetid,mime_type=mime,size_bytes=size,state='stored',created_at=stamp(now))

    def asset_for(self,owner,assetid):
        with self.engine.connect() as c:
            row=c.execute(select(s.asset).where(s.asset.c.asset_id==assetid,s.asset.c.guest_session_hash==owner)).mappings().first()
            if row is None: raise BackendError(404,'ASSET_NOT_FOUND','没有该上传材料。')
            return dict(row)
