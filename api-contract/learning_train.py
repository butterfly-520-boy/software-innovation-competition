"""Small supervised relation classifier; exports portable JSON, never pickle."""
import json,math
from pathlib import Path
from dynamic_backend.learning import LABELS,CONTEXT_KEYS,known,AI_VERSION,metric_family
from dynamic_backend.repository import payload_hash
from learning_eval import verify,evaluate

FEATURE_VERSION='pair-relations-2'
MODEL_VERSION='comparability-linear-1'


def relation_features(pair,version=FEATURE_VERSION):
    a,b=(dict(pair[side],metric_id=metric_family(pair[side]['metric_id']) if version==FEATURE_VERSION else pair[side]['metric_id']) for side in ('left','right'))
    result={f'equal_{key}':float(a[key]==b[key]) for key in ('metric_id','unit','category','evidence_type')}
    for key in ('metric_id','category','evidence_type'):
        result[key+'_pair='+'|'.join(sorted([a[key],b[key]]))]=1.
    for key in sorted(CONTEXT_KEYS):
        x,y=a['conditions'].get(key),b['conditions'].get(key);kx,ky=known(x),known(y)
        result[key+'_known_count']=float(kx+ky)
        result[key+'_match']=float(kx and ky and str(x).strip().casefold()==str(y).strip().casefold())
        result[key+'_mismatch']=float(kx and ky and str(x).strip().casefold()!=str(y).strip().casefold())
    # No IDs, model names, source hashes, measured values, or review labels.
    return result


def predict_one(model,pair):
    features=relation_features(pair,model['feature_version']);vector=[features.get(k,0.) for k in model['features']]
    scores=[bias+sum(w*x for w,x in zip(row,vector)) for row,bias in zip(model['coefficients'],model['intercepts'])]
    top=max(scores);exp=[math.exp(x-top) for x in scores];total=sum(exp);prob=[x/total for x in exp];index=max(range(len(prob)),key=prob.__getitem__)
    return dict(label=model['labels'][index] if not model.get('abstain_all',False) and prob[index]>=model['threshold'] else 'abstain',probability=max(prob))


def predictions(model,dataset,partition):
    verify(dataset)
    if model['training_dataset_id']!=dataset['dataset_id']:raise ValueError('模型与冻结数据集不匹配')
    return dict(dataset_id=dataset['dataset_id'],model=model['model_id'],partition=partition,
        predictions=[dict(sample_id=x['sample_id'],**predict_one(model,x['input'])) for x in dataset['items'] if dataset['split']['assignment'][x['sample_id']]==partition])


def fit(dataset,min_train_per_class=5):
    verify(dataset)
    if dataset['schema_version']==AI_VERSION:raise ValueError('AI来源复核数据请显式使用探索性训练，不作为人工验证数据')
    if not dataset['split']['evaluation_ready']:raise ValueError('审核标签、独立来源组或类别覆盖不足，未启动训练')
    assignment=dataset['split']['assignment'];train=[x for x in dataset['items'] if assignment[x['sample_id']]=='train']
    validation=[x for x in dataset['items'] if assignment[x['sample_id']]=='validation']
    if min_train_per_class<5:raise ValueError('训练门槛不得低于每类5条')
    if any(sum(x['target']==label for x in train)<min_train_per_class for label in LABELS):raise ValueError('训练样本过少：每类至少5条审核样本')
    from sklearn.feature_extraction import DictVectorizer
    from sklearn.linear_model import LogisticRegression
    import sklearn
    encoder=DictVectorizer(sparse=False)
    matrix=encoder.fit_transform([relation_features(x['input']) for x in train])
    classifier=LogisticRegression(solver='lbfgs',max_iter=500,class_weight='balanced',random_state=0)
    classifier.fit(matrix,[x['target'] for x in train])
    model=dict(schema_version=MODEL_VERSION,feature_version=FEATURE_VERSION,training_dataset_id=dataset['dataset_id'],
        features=encoder.get_feature_names_out().tolist(),labels=classifier.classes_.tolist(),coefficients=classifier.coef_.tolist(),intercepts=classifier.intercept_.tolist(),
        threshold=0.,sklearn_version=sklearn.__version__,training_sample_ids=[x['sample_id'] for x in train],
        training_parameters=dict(solver='lbfgs',class_weight='balanced',max_iter=500,random_state=0),status='research_candidate_not_deployed')
    # Threshold selection uses validation labels only. Test labels do not enter
    # fitting or threshold selection; dataset verification still checks coverage.
    options=[]
    for threshold in (.0,.5,.6,.7,.8,.9):
        model['threshold']=threshold;covered=[]
        for item in validation:
            prediction=predict_one(model,item['input'])
            if prediction['label']!='abstain':covered.append(prediction['label']==item['target'])
        accuracy=sum(covered)/len(covered) if covered else 0
        options.append(dict(threshold=threshold,coverage=len(covered)/len(validation),accuracy_when_covered=accuracy))
    eligible=[row for row in options if row['accuracy_when_covered']>=.85 and row['coverage']>0]
    chosen=max(eligible,key=lambda row:(row['coverage'],row['accuracy_when_covered'],-row['threshold'])) if eligible else dict(threshold=1.,coverage=0.,accuracy_when_covered=None)
    model['threshold']=chosen['threshold'];model['abstain_all']=not bool(eligible);model['validation_selection']=dict(criterion='max coverage with validation covered accuracy >= 0.85; research heuristic, not calibration',candidates=options,chosen=chosen)
    model['model_id']='linear_'+payload_hash(model)
    return model


def fit_exploratory(dataset):
    """Explicit user-authorized AI-reference training, with no held-out claims."""
    verify(dataset)
    if dataset['schema_version']!=AI_VERSION:raise ValueError('探索性入口仅接受明确标记的AI来源复核数据集')
    train=dataset['items']
    if any(sum(row['target']==label for row in train)<5 for label in LABELS):raise ValueError('探索性训练仍要求每类至少5条来源复核样本')
    from sklearn.feature_extraction import DictVectorizer
    from sklearn.linear_model import LogisticRegression
    import sklearn
    encoder=DictVectorizer(sparse=False);matrix=encoder.fit_transform([relation_features(row['input']) for row in train])
    classifier=LogisticRegression(solver='lbfgs',max_iter=500,class_weight='balanced',random_state=0)
    classifier.fit(matrix,[row['target'] for row in train])
    model=dict(schema_version=MODEL_VERSION,feature_version=FEATURE_VERSION,training_dataset_id=dataset['dataset_id'],
        features=encoder.get_feature_names_out().tolist(),labels=classifier.classes_.tolist(),coefficients=classifier.coef_.tolist(),intercepts=classifier.intercept_.tolist(),
        threshold=.7,abstain_all=False,sklearn_version=sklearn.__version__,training_sample_ids=[row['sample_id'] for row in train],
        training_parameters=dict(solver='lbfgs',class_weight='balanced',max_iter=500,random_state=0),
        status='exploratory_ai_reference_not_deployed',label_origin='ai_source_reviewed',requires_human_validation=True,
        training_protocol='all_ai_source_reviewed_samples_train_only',independent_test=False,
        training_leakage_keys=sorted({key for row in train for key in row['leakage_keys']}),
        threshold_basis='fixed research threshold 0.7, not calibrated or selected on held-out labels')
    model['model_id']='linear_'+payload_hash(model)
    return model


def verify_model(model):
    if model.get('schema_version')!=MODEL_VERSION or model.get('feature_version') not in ('pair-relations-1',FEATURE_VERSION):raise ValueError('不支持的模型格式')
    if model.get('model_id')!='linear_'+payload_hash({k:v for k,v in model.items() if k!='model_id'}):raise ValueError('模型文件指纹不一致')
    if set(model['labels'])!=set(LABELS) or len(model['labels'])!=3:raise ValueError('模型标签不完整')
    size=len(model['features'])
    if size<1 or size>1024 or len(set(model['features']))!=size:raise ValueError('模型特征不合法')
    if len(model['coefficients'])!=3 or len(model['intercepts'])!=3 or any(len(row)!=size for row in model['coefficients']):raise ValueError('模型维度不正确')
    if not 0<=model['threshold']<=1 or any(not math.isfinite(v) for row in model['coefficients'] for v in row) or any(not math.isfinite(v) for v in model['intercepts']):raise ValueError('模型数值不合法')
    return model


def load_model(path):
    path=Path(path)
    if path.stat().st_size>5_000_000:raise ValueError('模型文件过大')
    return verify_model(json.loads(path.read_text(encoding='utf-8')))
