"""Read-only research inference. Does not alter any shopping/audit decision."""
import os
from pathlib import Path
import models as m
from typing import Literal
from .config import ROOT
from .learning import LearningStore,baseline
from .repository import BackendError


class ResearchComparison(m.Model):
    sample_id:m.Id
    model_id:str
    model_status:str
    model_label:str
    uncalibrated_probability:float
    rule:dict
    reference:dict|None
    training_relation:str
    top_logit_contributions:list[dict]
    human_validated:bool
    notices:list[str]

class PairTriage(m.Model):
    metric_id: str
    evidence_refs: list[m.EvidenceRef]
    products: list[str]
    review_priority: Literal['conditions_differ','verify_conditions','standard']
    model_label: Literal['comparable','not_comparable','insufficient','abstain']


class AuditTriage(m.Model):
    task_id: m.Id
    result_id: m.Id
    model_id: str
    items: list[PairTriage]
    truncated: bool


def research_model(model_path=None):
    from learning_train import load_model
    path=Path(model_path or os.environ.get('LEARNING_RESEARCH_MODEL',ROOT/'api-contract/var/learning-models/research.json')).resolve()
    if not path.is_relative_to(ROOT.resolve()):
        raise BackendError(503,'RESEARCH_MODEL_CONFIGURATION','研究模型必须位于本项目目录内。')
    try:
        return load_model(path)
    except (OSError,ValueError,KeyError,TypeError) as exc:
        raise BackendError(503,'RESEARCH_MODEL_UNAVAILABLE','辅助模型暂不可用，可以继续查看证据核对。') from exc


def audit_triage(repo,owner,taskid,resultid):
    from learning_train import predict_one
    store=LearningStore(repo)
    with repo.engine.connect() as connection:
        pairs=list(store.pairs(connection,owner,taskid,resultid,101))
    model=research_model()
    items=[]
    for pair in pairs[:100]:
        rule=pair['suggestion']['label']
        label=predict_one(model,pair['input'])['label']
        # A prediction can elevate review priority, but cannot clear a known gap
        # or convert an incompatible measurement into a comparable one.
        if rule=='not_comparable':
            priority='conditions_differ'
        elif rule!='comparable' or label!='comparable':
            priority='verify_conditions'
        else:
            priority='standard'
        items.append(dict(metric_id=pair['metric_id'],review_priority=priority,model_label=label,
            evidence_refs=[dict(evidence_id=r['evidence_id'],version=r['version']) for r in pair['records']],
            products=[r['product_label'] for r in pair['records']]))
    items.sort(key=lambda x:{'conditions_differ':0,'verify_conditions':1,'standard':2}[x['review_priority']])
    return dict(task_id=taskid,result_id=resultid,model_id=model['model_id'],items=items[:12],truncated=len(items)>12 or len(pairs)>100)


def compare(repo,owner,sid,model_path=None):
    from learning_train import predict_one,relation_features
    sample=LearningStore(repo).detail(owner,sid)['sample']
    model=research_model(model_path)
    prediction=predict_one(model,sample['input']);features=relation_features(sample['input'],model['feature_version'])
    if prediction['label']=='abstain':contributions=[]
    else:
        index=model['labels'].index(prediction['label']);contributions=sorted([dict(feature=key,value=features.get(key,0.),contribution=weight*features.get(key,0.)) for key,weight in zip(model['features'],model['coefficients'][index]) if features.get(key,0.)!=0],key=lambda r:abs(r['contribution']),reverse=True)[:6]
    if sid in model['training_sample_ids']:relation='training_sample'
    elif set(sample['leakage_keys']) & set(model.get('training_leakage_keys',[])):relation='overlapping_source_or_model'
    else:relation='not_in_training_inventory_not_a_verified_test'
    review=sample['annotation'];reference=dict(label=review['label'],origin=review['origin'],status=review['status'],revision=review['revision']) if review else None
    return dict(sample_id=sid,model_id=model['model_id'],model_status=model['status'],model_label=prediction['label'],uncalibrated_probability=prediction['probability'],
        rule=baseline(sample['input']),reference=reference,training_relation=relation,top_logit_contributions=contributions,human_validated=False,
        notices=['这是开发用探索性模型，未通过独立人工测试，不用于替换购物分析结论。','概率没有校准；特征权重贡献不是因果解释。','同源或同机型重叠的样本不能作为独立测试。'])
