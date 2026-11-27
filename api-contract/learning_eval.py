"""Frozen dataset checks and reproducible baseline evaluation. No training claims."""
import json
from pathlib import Path
from dynamic_backend.learning import VERSION,AI_VERSION,LABELS,baseline,group_split,ai_train_only_split
from dynamic_backend.repository import payload_hash


def verify(dataset):
    if dataset.get('schema_version') not in (VERSION,AI_VERSION):raise ValueError('不支持的数据集版本')
    payload={k:v for k,v in dataset.items() if k!='dataset_id'}
    if dataset.get('dataset_id')!='dataset_'+payload_hash(payload):raise ValueError('数据集指纹不一致，文件可能已改变')
    items=dataset['items'];ids=[x['sample_id'] for x in items]
    if len(ids)!=len(set(ids)):raise ValueError('数据集样本编号重复')
    if any(x['target'] not in LABELS or not x['leakage_keys'] for x in items):raise ValueError('标签或划分依据不合法')
    if dataset['schema_version']==AI_VERSION:
        if dataset.get('label_policy')!='ai_source_reviewed_exploratory' or dataset.get('requires_human_validation') is not True or any(x.get('label_origin')!='ai_source_reviewed' for x in items):raise ValueError('AI参考标签来源声明不完整')
        for row in items:
            if len(row.get('source_checks',[]))!=2:raise ValueError('AI参考标签缺少双来源核查记录')
            refs={(p['evidence_id'],p['version'],p['source_snapshot']) for p in row['provenance']}
            if {(p['evidence_id'],p['version'],p['source_snapshot']) for p in row['source_checks']}!=refs:raise ValueError('来源复核记录与样本出处不一致')
        expected=ai_train_only_split(items)
    else:expected=group_split(items)
    if dataset['split']!=expected:raise ValueError('划分清单与样本不一致')
    return dataset


def baseline_predictions(dataset,partition='test'):
    verify(dataset);assignment=dataset['split']['assignment']
    return dict(dataset_id=dataset['dataset_id'],model='deterministic-rule-'+VERSION,partition=partition,
        predictions=[dict(sample_id=x['sample_id'],label=baseline(x['input'])['label']) for x in dataset['items'] if assignment[x['sample_id']]==partition])


def evaluate(dataset,predictions,partition='test'):
    verify(dataset)
    if predictions.get('dataset_id')!=dataset['dataset_id']:raise ValueError('预测不属于该冻结数据集')
    if predictions.get('partition')!=partition:raise ValueError('预测划分不一致')
    if partition not in ('validation','test'):raise ValueError('评估仅支持validation或test，不能用训练集冒充测试')
    gold={x['sample_id']:x['target'] for x in dataset['items'] if dataset['split']['assignment'][x['sample_id']]==partition}
    if not gold:raise ValueError('当前没有独立评估样本；请补充审核数据，而不是随机拆分重复来源')
    found={}
    for row in predictions['predictions']:
        sid=row['sample_id'];label=row['label']
        if sid in found or sid not in gold:raise ValueError('预测包含重复编号或非本划分样本')
        if label not in (*LABELS,'abstain'):raise ValueError('未知预测标签；无法判断请使用abstain')
        found[sid]=label
    confusion={a:{b:0 for b in (*LABELS,'abstain')} for a in LABELS}
    for sid,label in gold.items():confusion[label][found.get(sid,'abstain')]+=1
    per_class={};correct=covered=0
    for label in LABELS:
        tp=confusion[label][label];support=sum(confusion[label].values());predicted=sum(confusion[a][label] for a in LABELS)
        precision=tp/predicted if predicted else 0;recall=tp/support if support else 0
        per_class[label]=dict(support=support,precision=precision,recall=recall,f1=2*precision*recall/(precision+recall) if precision+recall else 0)
        correct+=tp;covered+=support-confusion[label]['abstain']
    complete=all(row['support'] for row in per_class.values())
    return dict(dataset_id=dataset['dataset_id'],model=predictions.get('model','unspecified'),partition=partition,samples=len(gold),coverage=covered/len(gold),
        accuracy=correct/len(gold),accuracy_when_covered=correct/covered if covered else None,
        macro_f1=sum(x['f1'] for x in per_class.values())/len(LABELS) if complete else None,
        per_class=per_class,confusion=confusion,missing_predictions=len(gold)-len(found),three_class_evaluation_valid=complete,
        notices=[] if complete else ['该划分缺少部分标签，未报告完整三分类macro-F1。'])


def write_bundle(dataset,directory):
    verify(dataset);path=Path(directory)
    if path.exists() and any(path.iterdir()):raise ValueError('导出目录非空，请换一个新目录以保留旧数据集')
    path.mkdir(parents=True,exist_ok=True)
    (path/'manifest.json').write_text(json.dumps(dataset,ensure_ascii=False,indent=2),encoding='utf-8')
    for partition in ('train','validation','test'):
        rows=[x for x in dataset['items'] if dataset['split']['assignment'][x['sample_id']]==partition]
        inputs=[dict(sample_id=x['sample_id'],input=x['input']) for x in rows]
        labels=[dict(sample_id=x['sample_id'],target=x['target'],review_revision=x['review_revision']) for x in rows]
        for suffix,values in [('inputs',inputs),('labels',labels)]:
            (path/f'{partition}.{suffix}.jsonl').write_text(''.join(json.dumps(v,ensure_ascii=False)+'\n' for v in values),encoding='utf-8')
    return path
