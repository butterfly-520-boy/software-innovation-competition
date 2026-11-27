"""Controlled inference replies for flow tests; real offline inference is verified separately."""
import copy,json,os,uuid
from pathlib import Path
import pytest
from test_dynamic_backend import system,call,finish,GUEST
from dynamic_backend.ocr_data import candidates_from_lines
from dynamic_backend.sources import SourceCollector,SourceFailure

FIX=Path(__file__).parent/'fixtures'
LINES=json.loads((FIX/'ocr-controlled-lines.json').read_text(encoding='utf-8'))['lines']
IMAGE=(FIX/'ocr-controlled-shopping.png').read_bytes()


def test_candidates_preserve_price_kinds_and_model_configuration():
    candidates,model,model_line,notices=candidates_from_lines(LINES)
    assert model=='Apple iPhone 17 Pro 256GB' and model_line
    assert [(c['amount'],c['price_kind']) for c in candidates]==[('6999.00','listed'),('6499.00','member'),('583.25','installment')]
    assert all(c['currency']=='CNY' for c in candidates)
    assert notices and all(0<=c['confidence']<=1 for c in candidates)


def test_bare_capacity_and_discount_do_not_become_product_quotes():
    lines=copy.deepcopy(LINES[:2]);lines[1]['text']='256GB 满1000减100 12个月'
    assert candidates_from_lines(lines)[0]==[]


def test_amount_labels_do_not_leak_between_columns_or_prices():
    lines = [
        dict(line_id='left_label', text='券后价', confidence=.99, bbox=[.05, .2, .15, .23]),
        dict(line_id='left_amount', text='￥4999', confidence=.99, bbox=[.16, .2, .27, .23]),
        dict(line_id='right_plan', text='分期每期 ￥299', confidence=.99, bbox=[.60, .2, .93, .23]),
        dict(line_id='dual', text='标价 ￥5999，定金 ￥200', confidence=.99, bbox=[.05, .4, .80, .45]),
    ]
    values = [(x['amount'], x['price_kind']) for x in candidates_from_lines(lines)[0]]
    assert values == [('4999', 'coupon'), ('299', 'installment'), ('5999', 'listed'), ('200', 'deposit')]


def configured(system):
    client,b,_=system
    class FakeOCR:
        def recognize(self,image):return copy.deepcopy(LINES),'controlled-fake-ocr-for-integration-tests'
    b.ocr=FakeOCR()
    def offline(url):raise SourceFailure('unavailable','Controlled test has no web enhancement.')
    b.collector=SourceCollector(offline)
    r=client.post('/v1/live/assets',headers={'X-Client-Session':GUEST},files={'file':('controlled.png',IMAGE,'image/png')})
    assert r.status_code==201,r.text
    aid=r.json()['data']['asset_id'];report=call(client,'POST',f'/assets/{aid}/ocr').json()['data']
    return client,b,aid,report


def initial_task(client,b,aid,report):
    r=call(client,'POST','/tasks',{'inputs':[dict(kind='asset_ref',entry='upload',payload={'asset_id':aid,'ocr_revision':report['revision']})]},'create-shot')
    assert r.status_code==201,r.text
    task=finish(client,b,r.json()['data']);assert task['active_run']['state']=='needs_confirmation'
    return task


def confirmation(report,amount='6999.00',kind='listed',target=None):
    candidate=next(c for c in report['candidates'] if c['price_kind']==kind)
    return dict(expected_ocr_revision=report['revision'],model_text='Apple iPhone 17 Pro 256GB',price_line_id=candidate['line_id'],amount=amount,currency='CNY',price_kind=kind,conditions_text='测试资料；非真实市场报价',target_product_id=target)


service=pytest.mark.skipif(os.environ.get('RUN_SERVICE_TESTS')!='1',reason='Requires project MySQL/Redis')


@service
def test_private_upload_review_quoted_result_image_evidence_and_old_version(system):
    client,b,aid,report=configured(system);task=initial_task(client,b,aid,report)
    path=f'/tasks/{task["task_id"]}/screenshots/{aid}/review';body=confirmation(report)
    r=call(client,'POST',path,body,'confirm-image',task['revision']);assert r.status_code==200,r.text
    replay=call(client,'POST',path,body,'confirm-image',task['revision']);assert replay.status_code==200
    assert replay.json()['data']['active_run']['run_id']==r.json()['data']['active_run']['run_id']
    done=finish(client,b,r.json()['data']);assert done['active_run']['state']=='succeeded',done
    result=call(client,'GET',f'/tasks/{done["task_id"]}/results/{done["latest_result_id"]}').json()['data']
    metric=next(x for x in result['blocks'] if x.get('metric_id')=='purchase_cost')
    assert metric['data'][0]['value']=={'kind':'money','amount':'6999.00','currency':'CNY'}
    assert metric['data'][0]['value_type']=='user_provided'
    ref=metric['data'][0]['basis']['refs'][0]
    evidence=call(client,'GET',f'/tasks/{done["task_id"]}/evidence/{ref["evidence_id"]}').json()['data']
    assert evidence['source']['kind']=='asset' and evidence['source']['asset_id']==aid
    assert evidence['source']['locator']['bbox']!=[0,0,1,1]
    preview=client.get(f'/v1/live/assets/{aid}/preview?version=2',headers={'X-Client-Session':GUEST})
    assert preview.status_code==200 and preview.headers['content-type']=='image/png'
    quote=call(client,'GET',f'/tasks/{done["task_id"]}/prices').json()['data']['quotes'][0]
    assert quote['quote_kind']=='screenshot_claim' and quote['freshness']=='image_capture_time_unknown' and quote['source_url'] is None
    latest=call(client,'GET',f'/assets/{aid}/ocr').json()['data']
    corrected=confirmation(latest,amount='6899.00')
    change=call(client,'POST',path,corrected,'correct-price',done['revision']);assert change.status_code==200,change.text
    newer=finish(client,b,change.json()['data']);assert newer['revision']==3
    assert len([i for i in newer['inputs'] if i['kind']=='asset_ref'])==1
    newquote=call(client,'GET',f'/tasks/{done["task_id"]}/prices').json()['data']['quotes'][0]
    assert newquote['amount']=='6899.00' and newquote['ocr_revision']==3
    old=call(client,'GET',f'/tasks/{done["task_id"]}/results/{done["latest_result_id"]}').json()['data']
    assert old==result
    assert call(client,'GET',f'/assets/{aid}/ocr?version=2').json()['data']['review']['amount']=='6999.00'
    assert 'pretrained-ocr:' in result['model_version']
    assert not call(client,'GET','/products/search?q=Apple').json()['data']['items']
    pid=result['alternatives'][0]['items'][0]['product_id']
    assert call(client,'GET',f'/products/{pid}').status_code==200
    assert call(client,'GET',f'/products/{pid}',guest='other_guest_12345678901234567890').status_code==404


@service
def test_pending_ocr_never_generates_price_and_cross_guest_cannot_read_assets(system):
    client,b,aid,report=configured(system);task=initial_task(client,b,aid,report)
    assert call(client,'GET',f'/tasks/{task["task_id"]}/prices').json()['data']['quotes']==[]
    for path in (f'/assets/{aid}/ocr',f'/assets/{aid}/preview'):
        assert call(client,'GET',path,guest='other_guest_12345678901234567890').status_code==404
    wrong=confirmation(report);wrong['price_line_id']='line_not_in_image'
    r=call(client,'POST',f'/tasks/{task["task_id"]}/screenshots/{aid}/review',wrong,'bad-line',task['revision'])
    assert r.status_code==422
    assert call(client,'GET',f'/assets/{aid}/ocr').json()['data']['revision']==1


@service
def test_installment_is_preserved_without_becoming_full_product_price(system):
    client,b,aid,report=configured(system);task=initial_task(client,b,aid,report)
    body=confirmation(report,amount='583.25',kind='installment')
    r=call(client,'POST',f'/tasks/{task["task_id"]}/screenshots/{aid}/review',body,'installment',task['revision']);assert r.status_code==200,r.text
    done=finish(client,b,r.json()['data'])
    result=call(client,'GET',f'/tasks/{done["task_id"]}/results/{done["latest_result_id"]}').json()['data']
    assert not any(b.get('metric_id')=='purchase_cost' for b in result['blocks'])
    q=call(client,'GET',f'/tasks/{done["task_id"]}/prices').json()['data']['quotes'][0]
    assert q['selection']=='not_total_price' and not q['evidence_refs']


@service
def test_wrong_sku_target_and_stale_revision_are_rejected(system):
    from test_price_media_backend import configure,run
    client,b,_=system;configure(b)
    task,result=run(client,b,['https://electronics.sony.com/p/wh1000xm5-b'])
    # Configure screenshot responses after establishing an unrelated real-format target.
    client,b,aid,report=configured(system)
    body=confirmation(report,target=result['alternatives'][0]['items'][0]['product_id'])
    r=call(client,'POST',f'/tasks/{task["task_id"]}/screenshots/{aid}/review',body,'wrong-model',task['revision'])
    assert r.status_code==422 and r.json()['error']['code']=='SCREENSHOT_PRODUCT_MISMATCH'
    body['target_product_id']=None
    r=call(client,'POST',f'/tasks/{task["task_id"]}/screenshots/{aid}/review',body,'wrong-task-revision',999)
    assert r.status_code==412


@service
def test_matching_image_adds_private_quote_without_new_candidate_or_public_metric_leak(system):
    from test_chinese_media_backend import configure,run
    client,b,_=system;configure(b)
    task,result=run(client,b,['https://item.jd.com/20001.html','https://item.jd.com/20002.html'])
    target=result['alternatives'][0]['items'][0]['product_id']
    before=call(client,'GET','/products/'+target).json()['data']['available_metric_ids']
    client,b,aid,report=configured(system)
    body=confirmation(report,target=target)
    r=call(client,'POST',f'/tasks/{task["task_id"]}/screenshots/{aid}/review',body,'match-target',task['revision']);assert r.status_code==200,r.text
    done=finish(client,b,r.json()['data']);assert done['active_run']['state']=='succeeded',done
    final=call(client,'GET',f'/tasks/{task["task_id"]}/results/{done["latest_result_id"]}').json()['data']
    # Offline retailer reads may fail on this run; the explicitly selected target
    # remains the only screenshot subject, not an invented duplicate SKU.
    assert sum(i['product_id']==target for a in final['alternatives'] for i in a['items'])==1
    quote=call(client,'GET',f'/tasks/{task["task_id"]}/prices').json()['data']['quotes'][0]
    assert quote['product_id']==target and quote['asset_id']==aid
    after=call(client,'GET','/products/'+target,guest='another_guest_12345678901234567890').json()['data']['available_metric_ids']
    assert set(before)==set(after) and 'purchase_cost' not in after


@service
def test_reusing_asset_without_pinning_review_cannot_reuse_prior_task_association(system):
    client,b,aid,report=configured(system);task=initial_task(client,b,aid,report)
    r=call(client,'POST',f'/tasks/{task["task_id"]}/screenshots/{aid}/review',confirmation(report),'review-source',task['revision'])
    assert r.status_code==200,r.text
    done=finish(client,b,r.json()['data']);assert done['active_run']['state']=='succeeded'
    other=call(client,'POST','/tasks',{'inputs':[dict(kind='asset_ref',entry='upload',payload={'asset_id':aid})]},'unreviewed-reuse')
    assert other.status_code==201,other.text
    pending=finish(client,b,other.json()['data'])
    assert pending['active_run']['state']=='needs_confirmation'
    assert call(client,'GET',f'/tasks/{pending["task_id"]}/prices').json()['data']['quotes']==[]
