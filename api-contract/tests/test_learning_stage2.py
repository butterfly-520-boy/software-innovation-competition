"""Training/assistance checks use controlled fixtures, never pretend real gold."""
from copy import deepcopy
import json,os,re
import pytest
from fastapi.testclient import TestClient
from test_learning import features,candidates,review_body
from test_dynamic_backend import system,call,GUEST
from dynamic_backend.repository import payload_hash,digest
from dynamic_backend.learning import LABELS,VERSION,group_split
from dynamic_backend.learning_model import predict_pair,suggest
from dynamic_backend.agent_model import ModelFailure
from learning_eval import verify
from learning_train import relation_features,fit,predict_one,verify_model,predictions
from learning_experiment import qwen_predictions
from learning_review_app import create_review_app


class DraftModel:
    model='controlled-model'
    def __init__(self,args=None):self.calls=0;self.prompt='';self.args=args or dict(label='insufficient',reason_code='missing_conditions',note='受控测试：尚未披露必要测试条件。',cited_keys=['configuration_scope'])
    def status(self):return dict(ready=True)
    def decide(self,messages,tools,timeout):
        self.calls+=1;self.prompt=json.dumps(messages,ensure_ascii=False)
        return 'submit_comparability_draft',self.args,{},None,{}


def corpus():
    rows=[]
    for group in range(16):
        for index,label in enumerate(LABELS):
            f=features()
            if label=='not_comparable':f['right']['conditions']['configuration_scope']='with_lens'
            if label=='insufficient':f['right']['conditions']={}
            rows.append(dict(sample_id=f'sample_{group}_{index}',input=f,target=label,review_revision=1,leakage_keys=[f'source:{group}'],provenance=[]))
    data=dict(schema_version=VERSION,items=rows,excluded_count=0,split=group_split(rows))
    return dict(**data,dataset_id='dataset_'+payload_hash(data))


def test_qwen_draft_is_blind_and_checks_field_references():
    f=features();f['target']='GOLD_MUST_NOT_BE_SENT';f['left']['observed_value']='MEASUREMENT_MUST_NOT_BE_SENT';f['left']['conditions']['decoded_raw_value']='HIDDEN_RAW_VALUE'
    model=DraftModel();result=predict_pair(f,model)
    assert result['label']=='insufficient'
    assert not any(x in model.prompt for x in ('GOLD_MUST_NOT_BE_SENT','MEASUREMENT_MUST_NOT_BE_SENT','HIDDEN_RAW_VALUE'))
    with pytest.raises(ModelFailure):predict_pair(features(),DraftModel(dict(label='comparable',reason_code='other',note='Controlled invalid key test',cited_keys=['private_secret'])))


def test_relation_features_are_symmetric_and_do_not_memorize_model_names():
    pair=features();expected=relation_features(pair);pair['left']['product_key']='private-model';pair['right']['product_key']='other-model'
    assert relation_features(pair)==expected
    pair['right']['conditions']['configuration_scope']='different'
    assert relation_features(pair)==relation_features(dict(left=pair['right'],right=pair['left']))


def test_actual_linear_training_exports_safe_json_and_prediction_equivalence():
    data=corpus();model=fit(data);verify_model(json.loads(json.dumps(model)))
    assert model['status']=='research_candidate_not_deployed'
    assert set(model['labels'])==set(LABELS)
    result=predictions(model,data,'test')
    assert result['predictions'] and all(x['label'] in (*LABELS,'abstain') for x in result['predictions'])
    altered=deepcopy(model);altered['coefficients'][0][0]+=1
    with pytest.raises(ValueError):verify_model(altered)


def test_test_labels_cannot_change_training_or_threshold_selection():
    data=corpus();first=fit(data);changed=deepcopy(data)
    for row in changed['items']:
        if changed['split']['assignment'][row['sample_id']]=='test':row['target']=LABELS[(LABELS.index(row['target'])+1)%3]
    changed['split']=group_split(changed['items']);changed['dataset_id']='dataset_'+payload_hash({k:v for k,v in changed.items() if k!='dataset_id'})
    second=fit(changed)
    assert first['coefficients']==second['coefficients'] and first['threshold']==second['threshold']
    assert set(first['training_sample_ids']).isdisjoint(sid for sid,p in data['split']['assignment'].items() if p!='train')


def test_unready_real_dataset_refuses_training_and_qwen_before_loading():
    data=dict(schema_version=VERSION,items=[],excluded_count=6,split=group_split([]));data['dataset_id']='dataset_'+payload_hash(data)
    with pytest.raises(ValueError,match='未启动训练'):fit(data)
    model=DraftModel()
    with pytest.raises(ValueError,match='未调用模型'):qwen_predictions(data,model=model)
    assert model.calls==0


def test_prediction_failure_abstains_instead_of_using_rule_answer():
    class Broken(DraftModel):
        def decide(self,*args):raise ModelFailure('controlled unavailable')
    result=qwen_predictions(corpus(),model=Broken())
    assert all(x['label']=='abstain' for x in result['predictions']) and result['format_success_rate']==0


def test_workbench_does_not_expose_session_and_requires_manual_confirmation():
    class Upstream:
        def request(self,*a,**k):
            import httpx
            return httpx.Response(200,json={'data':{},'meta':{'data_mode':'live'}})
    guest='local_review_guest_123456789012345678'
    with TestClient(create_review_app(guest,client=Upstream()),base_url='http://127.0.0.1:8787') as client:
        page=client.get('/');assert guest not in page.text
        token=re.search("const token='([^']+)'",page.text).group(1)
        body=dict(expected_revision=0,label='comparable',status='reviewed',reason_code='conditions_match',note='Controlled workbench review',manual_confirmed=False)
        assert client.post('/api/samples/sample_test/review',json=body).status_code==403
        assert client.post('/api/samples/sample_test/review',json=body,headers={'X-Review-Token':token}).status_code==422
        body['manual_confirmed']=True
        assert client.post('/api/samples/sample_test/review',json=body,headers={'X-Review-Token':token,'Origin':'https://other.example'}).status_code==403
        assert client.post('/api/samples/sample_test/review',json=body,headers={'X-Review-Token':token}).status_code==200
        assert client.get('/',headers={'Host':'evil.example:8787'}).status_code==403


service=pytest.mark.skipif(os.environ.get('RUN_SERVICE_TESTS')!='1',reason='Requires MySQL/Redis')


@service
def test_suggestion_is_versioned_draft_and_retry_does_not_call_model_again(system):
    client,b,_=system;_,rows=candidates(system);sid=rows[0]['sample_id'];model=DraftModel(dict(label='insufficient',reason_code='missing_conditions',note='Controlled source conditions are missing.',cited_keys=[]))
    result=suggest(b.repo,digest(GUEST),sid,'suggestion-test',0,model)
    assert result['annotation']['origin']=='model_assisted' and result['annotation']['status']=='draft'
    again=suggest(b.repo,digest(GUEST),sid,'suggestion-test',0,model)
    assert again==result and model.calls==1
    assert not call(client,'POST','/learning/export',dict(sample_ids=[sid])).json()['data']['items']


@service
def test_manual_review_wins_if_model_finishes_after_human_edit(system):
    client,b,_=system;_,rows=candidates(system);sid=rows[0]['sample_id']
    class Late(DraftModel):
        def decide(self,*args):
            response=call(client,'POST',f'/learning/samples/{sid}/reviews',review_body(),'manual-edit')
            assert response.status_code==200
            return super().decide(*args)
    with pytest.raises(Exception) as error:suggest(b.repo,digest(GUEST),sid,'late',0,Late(dict(label='insufficient',reason_code='other',note='Controlled delayed model result',cited_keys=[])))
    assert error.value.status==412
    assert call(client,'GET','/learning/samples/'+sid).json()['data']['sample']['annotation']['status']=='reviewed'
