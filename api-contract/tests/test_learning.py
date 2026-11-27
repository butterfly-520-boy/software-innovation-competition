"""Data-workflow regressions, not measured ML quality on real shopping tasks."""
import os
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
import pytest
from test_dynamic_backend import system,call,create,finish,GUEST
from dynamic_backend.learning import LearningStore,LearningReview,group_split,baseline,LABELS,VERSION
from dynamic_backend.repository import digest,payload_hash
from learning_eval import verify,baseline_predictions,evaluate,write_bundle


def features():
    record=dict(metric_id='carry_weight',unit='g',category='phone',product_key='controlled-phone',evidence_type='manufacturer_spec',conditions=dict(configuration_scope='model'))
    return dict(left=deepcopy(record),right=deepcopy(record))


def dataset():
    items=[]
    for component in range(3):
        for i,label in enumerate(LABELS):
            items.append(dict(sample_id=f'sample_{component}_{i}',input=features(),target=label,review_revision=1,leakage_keys=[f'source:{component}'],provenance=[]))
    body=dict(schema_version=VERSION,items=items,excluded_count=0,split=group_split(items))
    return dict(**body,dataset_id='dataset_'+payload_hash(body))


def test_connected_components_prevent_transitive_model_and_source_leakage():
    items=[dict(sample_id='sample_a',target='comparable',leakage_keys=['source:one','model:phone_a']),dict(sample_id='sample_b',target='insufficient',leakage_keys=['source:two','model:phone_a']),dict(sample_id='sample_c',target='not_comparable',leakage_keys=['source:two','model:phone_b'])]
    split=group_split(items)
    assert len(split['groups'])==1 and set(split['assignment'].values())=={'train'}
    assert not split['evaluation_ready']


def test_dataset_fingerprint_and_partition_are_verified():
    original=dataset();verify(original)
    damaged=deepcopy(original);damaged['items'][0]['target']='insufficient'
    with pytest.raises(ValueError,match='指纹'):verify(damaged)
    damaged=deepcopy(original);damaged['split']['assignment']['sample_0_0']='test'
    damaged['dataset_id']='dataset_'+payload_hash({k:v for k,v in damaged.items() if k!='dataset_id'})
    with pytest.raises(ValueError,match='划分'):verify(damaged)


def test_large_dataset_reserves_more_than_one_independent_test_group():
    items=[dict(sample_id=f'sample_{i}',target=LABELS[i%3],leakage_keys=[f'source:{i}']) for i in range(30)]
    split=group_split(items)
    assert sum(x['partition']=='test' for x in split['groups'].values())==4
    assert sum(x['partition']=='validation' for x in split['groups'].values())==4
    assert split==group_split(list(reversed(items)))


def test_evaluation_counts_abstention_and_missing_predictions():
    data=dataset();ids=[sid for sid,p in data['split']['assignment'].items() if p=='test'];gold={x['sample_id']:x['target'] for x in data['items']}
    predictions=dict(dataset_id=data['dataset_id'],model='controlled_fixture',partition='test',predictions=[dict(sample_id=ids[0],label=gold[ids[0]]),dict(sample_id=ids[1],label='abstain')])
    score=evaluate(data,predictions)
    assert score['accuracy']==pytest.approx(1/3) and score['coverage']==pytest.approx(1/3)
    assert score['macro_f1']==pytest.approx(1/3) and score['missing_predictions']==1
    predictions['predictions'].append(dict(sample_id='sample_foreign',label='comparable'))
    with pytest.raises(ValueError):evaluate(data,predictions)


def test_baseline_and_blind_inputs_do_not_read_targets(tmp_path):
    data=dataset();pred=baseline_predictions(data)
    assert all(x['label']=='comparable' for x in pred['predictions'])
    write_bundle(data,tmp_path/'bundle')
    inputs=(tmp_path/'bundle/test.inputs.jsonl').read_text(encoding='utf-8')
    assert '"target"' not in inputs and 'suggestion' not in inputs and 'review_revision' not in inputs
    with pytest.raises(ValueError,match='非空'):write_bundle(data,tmp_path/'bundle')


def test_rule_baseline_does_not_invent_missing_context_or_ignore_mismatch():
    f=features();f['left']['conditions']={};assert baseline(f)['label']=='insufficient'
    f=features();f['right']['conditions']['configuration_scope']='with_lens';assert baseline(f)['label']=='not_comparable'
    f=features();f['left']['conditions']['configuration_scope']='来源未披露';assert baseline(f)['label']=='insufficient'


def test_model_assisted_annotation_cannot_silently_become_gold():
    with pytest.raises(ValueError):LearningReview(expected_revision=0,label='comparable',status='reviewed',origin='model_assisted',reason_code='conditions_match',note='This is model assisted only')


service=pytest.mark.skipif(os.environ.get('RUN_SERVICE_TESTS')!='1',reason='Requires MySQL/Redis')


def candidates(system):
    client,b,_=system;task,_=create(client)
    task=finish(client,b,task)
    append=call(client,'POST',f'/tasks/{task["task_id"]}/inputs',dict(inputs=[dict(kind='link',entry='share',payload=dict(url='https://item.jd.com/987654322.html'))]),'second',task['revision'])
    task=finish(client,b,append.json()['data']['task'])
    r=call(client,'POST',f'/tasks/{task["task_id"]}/results/{task["latest_result_id"]}/learning-samples',{},'samples')
    assert r.status_code==200,r.text
    assert r.json()['data']['items'],r.text
    return task,r.json()['data']['items']


def review_body(revision=0,status='reviewed'):
    return LearningReview(expected_revision=revision,label='insufficient',status=status,origin='manual',reason_code='missing_conditions',note='Controlled fixture: configuration scope is missing.').model_dump(mode='json')


@service
def test_collection_is_scoped_versioned_and_suggestions_are_not_gold(system):
    client,b,_=system;task,rows=candidates(system)
    assert all(x['annotation'] is None and x['annotation_revision']==0 for x in rows)
    assert all('observed_value' not in str(x['input']) for x in rows)
    same=call(client,'POST',f'/tasks/{task["task_id"]}/results/{task["latest_result_id"]}/learning-samples',{},'samples').json()['data']['items']
    assert same==rows
    sid=rows[0]['sample_id'];foreign='another_guest_12345678901234567890'
    assert call(client,'GET','/learning/samples/'+sid,guest=foreign).status_code==404
    assert call(client,'POST','/learning/export',dict(sample_ids=[sid]),guest=foreign).status_code==404
    export=call(client,'POST','/learning/export',dict(sample_ids=[sid])).json()['data']
    assert export['items']==[] and export['excluded_count']==1 and not export['split']['evaluation_ready']
    verify(export)


@service
def test_annotation_history_idempotency_revision_and_frozen_export(system):
    client,b,_=system;task,rows=candidates(system);sid=rows[0]['sample_id'];path=f'/learning/samples/{sid}/reviews'
    first=call(client,'POST',path,review_body(),'review1');assert first.status_code==200,first.text
    assert call(client,'POST',path,review_body(),'review1').json()['data']==first.json()['data']
    assert call(client,'POST',path,review_body(),'stale').status_code==412
    frozen=call(client,'POST','/learning/export',dict(sample_ids=[sid])).json()['data'];assert len(frozen['items'])==1;verify(frozen)
    assert 'suggestion' not in frozen['items'][0] and 'note' not in frozen['items'][0]
    changed=call(client,'POST',path,review_body(1,'excluded'),'review2');assert changed.status_code==200
    latest=call(client,'POST','/learning/export',dict(sample_ids=[sid])).json()['data'];assert not latest['items']
    assert verify(frozen)['items'][0]['review_revision']==1
    assert len(call(client,'GET','/learning/samples/'+sid).json()['data']['history'])==2


@service
def test_concurrent_review_does_not_lose_updates(system):
    _,b,_=system;_,rows=candidates(system);sid=rows[0]['sample_id'];store=LearningStore(b.repo)
    def annotate(key):
        try:store.review(digest(GUEST),sid,key,review_body());return 200
        except Exception as e:return e.status
    with ThreadPoolExecutor(max_workers=2) as pool:statuses=list(pool.map(annotate,['one','two']))
    assert sorted(statuses)==[200,412]
