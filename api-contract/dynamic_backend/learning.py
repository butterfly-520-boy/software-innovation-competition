"""Reviewable evidence pairs; rule suggestions are never training ground truth."""
import hashlib
import itertools
import json
from typing import Annotated,Literal
from pydantic import Field,model_validator
from sqlalchemy import select,insert,tuple_
from sqlalchemy.dialects.mysql import insert as mysql_insert
import models as m
from . import schema as s
from .repository import BackendError,payload_hash,stamp,utcnow
from .evidence_audit import UNKNOWN

VERSION='comparability-data-1'
BASELINE_VERSION='condition-baseline-2'
AI_VERSION='comparability-ai-source-data-1'
GENERATION='evidence-pairs-2'
LABELS=('comparable','not_comparable','insufficient')
CONTEXT_KEYS={'configuration_scope','reference_scope','measurement_scope','test_protocol','dataset_version','system_version','ambient_temperature','screen_brightness','workload','sound_level','codec','firmware_version','anc','sample_status','charger_power_w','energy_scope','price_kind','quote_kind','market','seller','checkout_conditions','purchase_conditions'}
PRICE_FIELDS = ('storage_gb','ram_gb','sales_region','package','bundle','availability','price_valid_until')
CONTEXT_KEYS.update(PRICE_FIELDS)
Label=Literal['comparable','not_comparable','insufficient']


class SourceCheck(m.Model):
    evidence_id:m.Id
    version:Annotated[int,Field(ge=1)]
    source_snapshot:Annotated[str,Field(pattern=r'^[a-f0-9]{64}$')]
    checked_fields:Annotated[list[str],Field(min_length=1,max_length=30)]


class LearningReview(m.Model):
    expected_revision: Annotated[int,Field(ge=0)]
    label: Label
    status: Literal['draft','reviewed','excluded']='draft'
    origin: Literal['manual','model_assisted','ai_source_reviewed']='manual'
    reason_code: Literal['conditions_match','conditions_mismatch','metric_scope_mismatch','missing_conditions','other']
    note: Annotated[str,Field(min_length=8,max_length=1000)]
    source_checks:list[SourceCheck]=Field(default_factory=list)

    @model_validator(mode='after')
    def honest_review(self):
        if len(self.note.strip())<8:raise ValueError('请填写具体标注依据，至少8个字符')
        if self.status=='reviewed' and self.origin=='model_assisted':raise ValueError('模型辅助草稿不能直接成为已审核标签')
        if self.origin=='ai_source_reviewed' and self.status=='reviewed' and len(self.source_checks)!=2:raise ValueError('AI来源复核必须逐条绑定两条原文快照及核查字段')
        return self


class LearningSample(m.Model):
    sample_id: m.Id
    task_id: m.Id
    result_id: m.Id
    metric_id: str
    records: list[dict]
    input: dict
    leakage_keys: list[str]
    suggestion: dict
    annotation_revision: int
    annotation: dict | None
    generation_version:str='evidence-pairs-1'


class LearningPage(m.Model):
    items: list[LearningSample]
    next_cursor: int | None=None


class LearningDetail(m.Model):
    sample: LearningSample
    history: list[dict]


class LearningExport(m.Model):
    sample_ids: Annotated[list[m.Id],Field(min_length=1,max_length=1000)]
    label_policy:Literal['manual_only','ai_source_reviewed_exploratory']='manual_only'


class LearningDataset(m.Model):
    schema_version: str
    dataset_id: str
    items: list[dict]
    excluded_count: int
    split: dict
    label_policy:Literal['ai_source_reviewed_exploratory']|None=None
    requires_human_validation:bool|None=None


def known(value):
    text=str(value or '').strip().lower()
    return bool(text) and text not in UNKNOWN and not any(t in text for t in ('未核实','未披露','unknown','unspecified','not specified'))


def metric_family(metric):
    return 'battery_runtime_audio' if metric in ('battery_runtime_anc_on','battery_runtime_anc_off') else metric


def baseline(features):
    """Conservative, versioned baseline; no labels or measured numbers are read."""
    left,right=features['left'],features['right']
    if left['metric_id']!=right['metric_id'] or left['unit']!=right['unit']:
        return dict(label='not_comparable',reason='指标定义或单位不一致',version=BASELINE_VERSION)
    if left['category']!=right['category'] and known(left['category']) and known(right['category']):
        return dict(label='not_comparable',reason='品类范围不同',version=BASELINE_VERSION)
    if left['evidence_type']!=right['evidence_type']:
        return dict(label='not_comparable',reason='证据性质不同，需人工核对定义',version=BASELINE_VERSION)
    metric=left['metric_id']
    keys=['configuration_scope']
    a,b=left['conditions'],right['conditions']
    if metric=='purchase_cost':
        keys=['quote_kind','price_kind','market','seller','checkout_conditions']
        if left['category'] in ('phone','tablet','laptop','computer'):
            keys.extend(('storage_gb','ram_gb','sales_region'))
        keys.extend(k for k in (*PRICE_FIELDS,'purchase_conditions') if k in a or k in b)
    elif left['evidence_type']=='media_report':
        keys=['measurement_scope','test_protocol','system_version','ambient_temperature']
        if metric=='battery_runtime_socpk_5':
            keys.extend(('dataset_version', 'screen_brightness','workload'))
        elif metric.startswith('charging_'):
            keys.extend(('dataset_version','charger_power_w'))
        elif metric.startswith('battery_runtime_anc_'):
            keys.extend(('sound_level','codec','firmware_version','anc'))
    if any(known(a.get(k)) and known(b.get(k)) and a[k]!=b[k] for k in keys):
        return dict(label='not_comparable',reason='已披露的关键条件存在差异',version=BASELINE_VERSION)
    if not known(left['category']) or not known(right['category']) or any(not known(a.get(k)) or not known(b.get(k)) for k in keys):
        return dict(label='insufficient',reason='尚缺确定可比性所需的条件',version=BASELINE_VERSION)
    return dict(label='comparable',reason='现有规则所要求的字段一致，仍需人工审核',version=BASELINE_VERSION)


def group_split(items):
    """Connected components keep shared models AND source snapshots together."""
    parent=list(range(len(items)))
    def find(i):
        while parent[i]!=i:parent[i]=parent[parent[i]];i=parent[i]
        return i
    seen={}
    for i,item in enumerate(items):
        for key in item['leakage_keys']:
            if key in seen:parent[find(i)]=find(seen[key])
            else:seen[key]=i
    components={}
    for i,item in enumerate(items):components.setdefault(find(i),[]).append(item['sample_id'])
    ordered=sorted(components.values(),key=lambda ids:payload_hash(sorted(ids)))
    test_groups=max(1,int(len(ordered)*.15));validation_groups=max(1,int(len(ordered)*.15))
    groups={};assignment={}
    for i,ids in enumerate(ordered):
        # Three independent components are the minimum for a nonempty split.
        part=('test' if i<test_groups else 'validation' if i<test_groups+validation_groups else 'train') if len(ordered)>=3 else 'train'
        gid='component_'+payload_hash(sorted(ids))[:20];groups[gid]=dict(partition=part,sample_ids=sorted(ids))
        for sid in ids:assignment[sid]=part
    warnings=[]
    if len(ordered)<3:warnings.append('独立来源/机型连通组不足3个；当前全部保留在train，不生成虚假的独立测试集。')
    support={part:{label:sum(assignment[x['sample_id']]==part and x['target']==label for x in items) for label in LABELS} for part in ('train','validation','test')}
    missing=any(support[p][label]==0 for p in support for label in LABELS)
    if missing:warnings.append('至少一个划分未覆盖全部三类，尚不足以进行完整三分类对照。')
    return dict(groups=groups,assignment=assignment,label_support=support,evaluation_ready=bool(items) and len(ordered)>=3 and not missing,warnings=warnings)


def ai_train_only_split(items):
    split=group_split(items)
    for group in split['groups'].values():group['partition']='train'
    split['assignment']={x['sample_id']:'train' for x in items}
    split['label_support']={part:{label:sum(x['target']==label for x in items) if part=='train' else 0 for label in LABELS} for part in ('train','validation','test')}
    split.update(evaluation_ready=False,warnings=['AI来源复核标签仅供探索性训练；全部样本用于训练，没有独立验证或测试集，不得报告真实泛化准确率。'])
    return split


class LearningStore:
    def __init__(self,repo):self.repo=repo

    def _sample(self,c,owner,sid,lock=False):
        q=select(s.learning_sample).where(s.learning_sample.c.sample_id==sid,s.learning_sample.c.owner_hash==owner)
        row=c.execute(q.with_for_update() if lock else q).mappings().first()
        if row is None:raise BackendError(404,'SAMPLE_NOT_FOUND','样本不存在或不属于当前会话。')
        return row

    def _wire(self,c,row):
        result=dict(row['sample_json']);last=c.execute(select(s.learning_review).where(s.learning_review.c.sample_id==row['sample_id']).order_by(s.learning_review.c.revision.desc()).limit(1)).mappings().first()
        result['annotation_revision']=last['revision'] if last else 0;result['annotation']=last['review_json'] if last else None
        return result

    def collect(self,owner,taskid,resultid,key,limit):
        with self.repo.engine.begin() as c:
            sk,kk,replay=self.repo._replay(c,owner+'|learning '+resultid,key,dict(limit=limit))
            if replay:return replay
            created=[]
            for sample in self.pairs(c,owner,taskid,resultid,limit):
                sid=sample['sample_id']
                statement=mysql_insert(s.learning_sample).values(sample_id=sid,owner_hash=owner,task_id=taskid,result_id=resultid,sample_json=sample,created_at=utcnow())
                c.execute(statement.on_duplicate_key_update(sample_id=statement.inserted.sample_id))
                created.append(self._wire(c,self._sample(c,owner,sid)))
            response=dict(items=created,next_cursor=None);self.repo._save_replay(c,sk,kk,response);return response

    def pairs(self,c,owner,taskid,resultid,limit):
        """Build bounded pairs for a specific result without writing annotations."""
        count=0
        self.repo._task(c,owner,taskid)
        result=c.execute(select(s.result).where(s.result.c.task_id==taskid,s.result.c.result_id==resultid)).mappings().first()
        if not result:raise BackendError(404,'RESULT_NOT_FOUND','分析结果不存在。')
        refs={(r['evidence_id'],r['version']) for r in result['result_json']['evidence_refs']}
        rows=[]
        if refs:
            rows=c.execute(select(s.evidence,s.document.c.snapshot_sha256,s.document.c.metadata_json,s.document.c.source_kind,s.document.c.platform_key)
                .join(s.document).where(s.document.c.task_id==taskid,s.document.c.run_id==result['run_id'],tuple_(s.evidence.c.evidence_id,s.evidence.c.version).in_(refs),s.document.c.source_kind.in_(['manufacturer','media','retailer']))).mappings().all()
        records={}
        for row in rows:
            if not row['snapshot_sha256'] or row['value_json']['kind'] not in ('number','money','series'):continue
            identity=row['metadata_json'].get('normalized_identity') or {}
            value=row['value_json'];unit=value.get('unit') or value.get('currency') or value.get('y_unit','')
            normalized_unit={'kg':'g','g':'g','cm':'mm','mm':'mm','h':'min','hour':'min','min':'min'}.get(unit,unit)
            conditions={x['key']:str(x['value'].get('value',''))[:500] for x in row['conditions_json'] if x['key'] in CONTEXT_KEYS}
            conditions['reference_scope']=identity.get('scope') or 'unknown'
            feature=dict(metric_id=row['metric_key'],category=identity.get('category') or 'unknown',product_key=identity.get('model_key') or 'unknown',evidence_type=row['evidence_type'],unit=normalized_unit,conditions=conditions)
            # Values remain review material; they are not model input features.
            view=dict(evidence_id=row['evidence_id'],version=row['version'],source_snapshot=row['snapshot_sha256'],publisher=row['platform_key'],product_label=identity.get('model') or '型号待确认',feature=feature,source_excerpt=row['locator_json'].get('section','')[:1000],
                observed_value=value if value['kind']!='series' else dict(kind='series',points_count=len(value.get('points',[])),unit=normalized_unit))
            fingerprint=payload_hash(dict(feature=feature,value=view['observed_value'],snapshot=row['snapshot_sha256']))
            view['fingerprint']=fingerprint;records.setdefault(fingerprint,view)
        for a,b in itertools.combinations(sorted(records.values(),key=lambda r:r['fingerprint']),2):
            if metric_family(a['feature']['metric_id'])!=metric_family(b['feature']['metric_id']):continue
            if a['source_snapshot']==b['source_snapshot'] and a['feature']==b['feature'] and a['observed_value']==b['observed_value']:continue
            inputs=dict(left=a['feature'],right=b['feature']);sid='sample_'+payload_hash([owner,GENERATION,a['fingerprint'],b['fingerprint']])[:40]
            leakage=sorted(set(['source:'+r['source_snapshot'] for r in (a,b)]+['model:'+r['feature']['product_key'] if known(r['feature']['product_key']) else 'model:unresolved' for r in (a,b)]))
            sample=dict(sample_id=sid,task_id=taskid,result_id=resultid,metric_id=metric_family(a['feature']['metric_id']),records=[a,b],input=inputs,leakage_keys=leakage,suggestion=baseline(inputs),annotation_revision=0,annotation=None,generation_version=GENERATION)
            yield sample
            count+=1
            if count>=limit:return

    def list(self,owner,offset=0,limit=50):
        with self.repo.engine.connect() as c:
            rows=c.execute(select(s.learning_sample).where(s.learning_sample.c.owner_hash==owner).order_by(s.learning_sample.c.created_at,s.learning_sample.c.sample_id).offset(offset).limit(limit+1)).mappings().all()
            return dict(items=[self._wire(c,r) for r in rows[:limit]],next_cursor=offset+limit if len(rows)>limit else None)

    def detail(self,owner,sid):
        with self.repo.engine.connect() as c:
            row=self._sample(c,owner,sid)
            history=c.execute(select(s.learning_review.c.review_json).where(s.learning_review.c.sample_id==sid).order_by(s.learning_review.c.revision)).scalars().all()
            return dict(sample=self._wire(c,row),history=history)

    def review(self,owner,sid,key,body):
        body=dict(body)
        if not body.get('source_checks'):body.pop('source_checks',None)
        with self.repo.engine.begin() as c:
            sk,kk,replay=self.repo._replay(c,owner+'|review '+sid,key,body)
            if replay:return replay
            row=self._sample(c,owner,sid,lock=True);current=self._wire(c,row)['annotation_revision']
            if body['expected_revision']!=current:raise BackendError(412,'REVIEW_REVISION_CONFLICT','标注已更新，请先重新读取样本。',current_revision=current)
            if body['origin']=='ai_source_reviewed':
                previous=self._wire(c,row)['annotation']
                if previous and previous['origin']=='manual' and previous['status'] in ('reviewed','excluded'):raise BackendError(409,'MANUAL_REVIEW_PROTECTED','AI复核不覆盖已确认的人工结果。')
                records=row['sample_json']['records']
                expected={(r['evidence_id'],r['version'],r['source_snapshot']) for r in records}
                checks=body.get('source_checks',[])
                if {(r['evidence_id'],r['version'],r['source_snapshot']) for r in checks}!=expected:raise BackendError(422,'SOURCE_CHECK_MISMATCH','复核所引用的来源快照或证据版本不属于该样本。')
                for check in checks:
                    record=next(r for r in records if r['evidence_id']==check['evidence_id'] and r['version']==check['version'])
                    allowed=set(record['feature'])|set(record['feature']['conditions'])|({'source_excerpt'} if record.get('source_excerpt') else set())
                    if set(check['checked_fields'])-allowed:raise BackendError(422,'SOURCE_CHECK_MISMATCH','复核引用了未提供的字段。')
            data=dict(**body,revision=current+1,created_at=stamp(utcnow()))
            c.execute(insert(s.learning_review).values(sample_id=sid,revision=current+1,review_json=data,created_at=utcnow()))
            response=self._wire(c,row);self.repo._save_replay(c,sk,kk,response);return response

    def export(self,owner,ids,label_policy='manual_only'):
        items=[];excluded=0
        with self.repo.engine.connect() as c:
            for sid in sorted(set(ids)):
                row=self._wire(c,self._sample(c,owner,sid));review=row['annotation']
                allowed_origin='manual' if label_policy=='manual_only' else 'ai_source_reviewed'
                if not review or review['status']!='reviewed' or review['origin']!=allowed_origin:excluded+=1;continue
                items.append(dict(sample_id=sid,input=row['input'],leakage_keys=row['leakage_keys'],target=review['label'],review_revision=review['revision'],
                    label_origin=review['origin'],source_checks=review.get('source_checks',[]),
                    provenance=[dict(evidence_id=r['evidence_id'],version=r['version'],source_snapshot=r['source_snapshot']) for r in row['records']]))
        exploratory=label_policy=='ai_source_reviewed_exploratory'
        payload=dict(schema_version=AI_VERSION if exploratory else VERSION,items=items,excluded_count=excluded,split=ai_train_only_split(items) if exploratory else group_split(items))
        if exploratory:payload.update(label_policy=label_policy,requires_human_validation=True)
        return dict(**payload,dataset_id='dataset_'+payload_hash(payload))
