"""AI-source labels remain explicit weak references, never manual benchmark gold."""
import os
from copy import deepcopy
import pytest
from test_dynamic_backend import system,call,GUEST
from test_learning import candidates,review_body
from test_learning_stage2 import corpus
from dynamic_backend.learning import LearningReview,AI_VERSION,ai_train_only_split,metric_family
from dynamic_backend.repository import payload_hash
from learning_eval import verify,evaluate
from learning_train import fit,fit_exploratory,predictions,verify_model,relation_features
from dynamic_backend.learning_comparison import compare


def ai_body(sample):
    return LearningReview(expected_revision=sample['annotation_revision'],label='insufficient',status='reviewed',origin='ai_source_reviewed',reason_code='missing_conditions',note='Controlled AI-source fixture: source context was checked.',
        source_checks=[dict(evidence_id=r['evidence_id'],version=r['version'],source_snapshot=r['source_snapshot'],checked_fields=['metric_id','unit']) for r in sample['records']]).model_dump(mode='json')


def ai_corpus():
    data=corpus()
    for i,row in enumerate(data['items']):
        row['label_origin']='ai_source_reviewed'
        row['provenance']=[dict(evidence_id=f'evidence_{i}_{j}',version=1,source_snapshot=str(j)*64) for j in range(2)]
        row['source_checks']=[dict(**ref,checked_fields=['metric_id']) for ref in row['provenance']]
    body=dict(schema_version=AI_VERSION,label_policy='ai_source_reviewed_exploratory',requires_human_validation=True,items=data['items'],excluded_count=0,split=ai_train_only_split(data['items']))
    return dict(**body,dataset_id='dataset_'+payload_hash(body))


def test_ai_review_requires_two_provenance_checks():
    with pytest.raises(ValueError):LearningReview(**dict(review_body(),origin='ai_source_reviewed'))


def test_exploratory_fit_is_explicit_and_has_no_test_partition():
    data=ai_corpus();verify(data)
    with pytest.raises(ValueError,match='探索性'):fit(data)
    model=fit_exploratory(data);verify_model(model)
    assert model['independent_test'] is False and model['requires_human_validation'] is True
    assert set(data['split']['assignment'].values())=={'train'}
    assert set(model['training_sample_ids'])=={x['sample_id'] for x in data['items']}
    assert predictions(model,data,'test')['predictions']==[]
    with pytest.raises(ValueError):evaluate(data,dict(dataset_id=data['dataset_id'],partition='train',predictions=[]),'train')


def test_ai_manifest_cannot_hide_origin_or_foreign_snapshot():
    for change in ('origin','snapshot'):
        data=ai_corpus()
        if change=='origin':data['items'][0]['label_origin']='manual'
        else:data['items'][0]['source_checks'][0]['source_snapshot']='f'*64
        data['dataset_id']='dataset_'+payload_hash({k:v for k,v in data.items() if k!='dataset_id'})
        with pytest.raises(ValueError):verify(data)


def test_anc_pair_uses_same_metric_family_but_keeps_real_condition_difference():
    assert metric_family('battery_runtime_anc_on')==metric_family('battery_runtime_anc_off')
    pair=corpus()['items'][0]['input'];pair['left']['metric_id']='battery_runtime_anc_on';pair['right']['metric_id']='battery_runtime_anc_off'
    pair['left']['conditions']['anc']='on';pair['right']['conditions']['anc']='off'
    features=relation_features(pair)
    assert features['equal_metric_id']==1 and features['anc_mismatch']==1


service=pytest.mark.skipif(os.environ.get('RUN_SERVICE_TESTS')!='1',reason='Requires MySQL/Redis')


@service
def test_ai_labels_export_only_with_explicit_policy_and_survive_old_manual_workflow(system):
    client,b,_=system;_,rows=candidates(system);sample=rows[0]
    result=call(client,'POST',f'/learning/samples/{sample["sample_id"]}/reviews',ai_body(sample),'source-reviewed')
    assert result.status_code==200,result.text
    ids=dict(sample_ids=[sample['sample_id']])
    assert call(client,'POST','/learning/export',ids).json()['data']['items']==[]
    exported=call(client,'POST','/learning/export',dict(**ids,label_policy='ai_source_reviewed_exploratory'))
    assert exported.status_code==200,exported.text
    data=exported.json()['data'];verify(data)
    assert data['items'][0]['label_origin']=='ai_source_reviewed' and not data['split']['evaluation_ready']


@service
def test_ai_snapshot_check_cannot_reference_other_evidence_or_override_manual_review(system):
    client,b,_=system;_,rows=candidates(system);sample=rows[0];body=ai_body(sample)
    body['source_checks'][0]['source_snapshot']='f'*64
    path=f'/learning/samples/{sample["sample_id"]}/reviews'
    assert call(client,'POST',path,body,'wrong-source').status_code==422
    assert call(client,'POST',path,review_body(),'manual-reviewed').status_code==200
    body=ai_body(sample);body['expected_revision']=1
    assert call(client,'POST',path,body,'ai-after-manual').status_code==409


@service
def test_research_inference_discloses_training_and_source_overlap_without_editing_audit(system,tmp_path):
    import json
    from dynamic_backend.repository import digest
    client,b,_=system;task,rows=candidates(system);sample=rows[0]
    model=fit_exploratory(ai_corpus())
    model['training_sample_ids'].append(sample['sample_id']);model['training_leakage_keys']=sample['leakage_keys']
    model['model_id']='linear_'+payload_hash({k:v for k,v in model.items() if k!='model_id'})
    from dynamic_backend.config import ROOT
    path=ROOT/'output/domain-learning-stage3/test-research-model.json';path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(model),encoding='utf-8')
    old=b.repo.get_audit(digest(GUEST),task['task_id'],task['latest_result_id'])
    try:
        result=compare(b.repo,digest(GUEST),sample['sample_id'],path)
        assert result['training_relation']=='training_sample' and result['human_validated'] is False
        model['training_sample_ids']=[];model['model_id']='linear_'+payload_hash({k:v for k,v in model.items() if k!='model_id'});path.write_text(json.dumps(model),encoding='utf-8')
        assert compare(b.repo,digest(GUEST),sample['sample_id'],path)['training_relation']=='overlapping_source_or_model'
        assert b.repo.get_audit(digest(GUEST),task['task_id'],task['latest_result_id'])==old
    finally:path.unlink(missing_ok=True)


@service
def test_product_triage_keeps_existing_audit_and_record_ownership(system,monkeypatch):
    from dynamic_backend import learning_comparison
    from dynamic_backend.repository import digest
    client,backend,_=system
    task,rows=candidates(system)
    task_id=task['task_id']
    result_id=task['latest_result_id']
    path=f'/tasks/{task_id}/results/{result_id}/audit/triage'
    before=backend.repo.get_audit(digest(GUEST),task_id,result_id)
    monkeypatch.setattr(learning_comparison,'research_model',lambda:{'model_id':'linear_test'})
    monkeypatch.setattr('learning_train.predict_one',lambda model,pair:{'label':'comparable'})
    # This fixture's default physical scope is shared. Exercise the no-promotion
    # guard explicitly with a baseline that has identified a condition gap.
    monkeypatch.setattr('dynamic_backend.learning.baseline',lambda features:{'label':'insufficient'})
    response=call(client,'GET',path)
    assert response.status_code==200,response.text
    report=response.json()['data']
    assert report['result_id']==result_id and report['model_id']=='linear_test'
    assert report['items']
    candidates_refs={(r['evidence_id'],r['version']) for sample in rows for r in sample['records']}
    for item in report['items']:
        assert item['review_priority']=='verify_conditions'
        assert len(item['evidence_refs'])==2
        assert all((ref['evidence_id'],ref['version']) in candidates_refs for ref in item['evidence_refs'])
    assert call(client,'GET',path,guest='another_guest_12345678901234567890').status_code==404
    assert backend.repo.get_audit(digest(GUEST),task_id,result_id)==before
