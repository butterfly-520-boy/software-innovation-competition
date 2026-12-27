"""Real MySQL/Redis with controlled web responses; not live-web performance evidence."""
from datetime import timedelta
import json
import os
import pytest
from sqlalchemy import update
from test_dynamic_backend import system,call,finish
from test_price_media import article,listing
from dynamic_backend.sources import SourceCollector,SourceFailure
from dynamic_backend.discovery import Discovery
from dynamic_backend import schema as s
from dynamic_backend.repository import utcnow

pytestmark=pytest.mark.skipif(os.environ.get('RUN_SERVICE_TESTS')!='1',reason='Requires project MySQL/Redis')


class NoOfficial:
    def discover(self,identity,force=False):return Discovery('unsupported_family','Controlled test skips official lookup.',identity.model_key)


def configure(b,wrong=False):
    calls=[]
    def transport(url):
        calls.append(url)
        if 'electronics.sony.com' in url:
            model='4' if 'xm4' in url else '5'
            return listing({'@type':'Offer','price':'234.50' if model=='5' else '123.40','priceCurrency':'USD'},name='Sony WH1000XM'+model+'/B',sku='sku'+model),url
        if 'sitemap-catalog.xml' in url:return b'<sitemapindex><sitemap><loc>https://www.soundguys.com/sitemap-products.xml?page=1</loc></sitemap></sitemapindex>',url
        if 'sitemap-products.xml' in url:return b'<urlset><url><loc>https://www.soundguys.com/product/sony-wh-1000xm4/</loc></url><url><loc>https://www.soundguys.com/product/sony-wh-1000xm5/</loc></url></urlset>',url
        model='4' if 'xm4' in url else '5'
        if '/product/' in url:return f'<a href="/sony-wh-1000xm{model}-review-123/">Full review</a>'.encode(),url
        return article(hours=14 if model=='4' else 15,brand='Sony WH-1000XM'+('6' if wrong else model)),url
    b.collector=SourceCollector(transport);b.discovery=NoOfficial()
    return calls


def run(client,b,urls):
    r=call(client,'POST','/tasks',{'inputs':[dict(kind='link',entry='share',payload={'url':url}) for url in urls]},'price-media')
    assert r.status_code==201,r.text
    task=finish(client,b,r.json()['data']);assert task['active_run']['state']=='succeeded',task
    result=call(client,'GET',f'/tasks/{task["task_id"]}/results/{task["latest_result_id"]}').json()['data']
    return task,result


def test_store_to_dynamic_media_to_typed_visualisation_with_provenance(system):
    client,b,_=system;calls=configure(b)
    task,result=run(client,b,['https://electronics.sony.com/p/wh1000xm4-b','https://electronics.sony.com/p/wh1000xm5-b'])
    assert len(result['alternatives'])==2
    assert len([d for d in task['source_documents'] if d['origin']=='media_discovery'])==2
    prices=call(client,'GET',f'/tasks/{task["task_id"]}/prices').json()['data']
    assert len(prices['quotes'])==2 and all(q['evidence_refs'] and not q['checkout_verified'] for q in prices['quotes'])
    assert all(q['freshness']=='fresh_snapshot' and q['product_id'] for q in prices['quotes'])
    reviews=call(client,'GET',f'/tasks/{task["task_id"]}/reviews').json()['data']
    assert len(reviews['measurements'])==4 and all(len(x['target_product_ids'])==1 for x in reviews['measurements'])
    chart=next(x for x in result['blocks'] if x.get('metric_id')=='battery_runtime_anc_on')
    assert {d['value']['value'] for d in chart['data']}=={874,934}
    assert chart['comparability']=='unknown' # Firmware/protocol not fully established.
    assert next(x for x in result['blocks'] if x.get('metric_id')=='purchase_cost')['comparability']=='unknown'
    assert sum('sitemap-products.xml' in u for u in calls)==1 # Shared index cached by Redis.
    with b.repo.engine.begin() as c:c.execute(update(s.document).where(s.document.c.run_id==task['active_run']['run_id']).values(collected_at=utcnow()-timedelta(minutes=10)))
    assert all(q['freshness']=='stale_snapshot' for q in call(client,'GET',f'/tasks/{task["task_id"]}/prices').json()['data']['quotes'])
    for endpoint in ('prices','reviews'):
        assert call(client,'GET',f'/tasks/{task["task_id"]}/'+endpoint,guest='another_guest_1234567890123456789').status_code==404


def test_wrong_model_review_is_saved_but_not_attached_to_purchase_result(system):
    client,b,_=system;configure(b,wrong=True)
    task,result=run(client,b,['https://electronics.sony.com/p/wh1000xm5-b'])
    assert len(result['alternatives'])==1
    links=call(client,'GET',f'/tasks/{task["task_id"]}/associations').json()['data']
    assert any(a['decision']=='rejected' for a in links)
    assert not call(client,'GET',f'/tasks/{task["task_id"]}/reviews').json()['data']['measurements']
    assert not any(x.get('metric_id')=='battery_runtime_anc_on' for x in result['blocks'])


def test_supplied_matching_review_supplements_instead_of_creating_third_product(system):
    client,b,_=system;calls=configure(b)
    task,result=run(client,b,['https://electronics.sony.com/p/wh1000xm5-b','https://www.soundguys.com/sony-wh-1000xm5-review-123/'])
    assert len(result['alternatives'])==1
    assert not any('sitemap-' in u for u in calls)
    assert len(call(client,'GET',f'/tasks/{task["task_id"]}/reviews').json()['data']['measurements'])==2


def test_failed_refresh_does_not_serve_old_prices_as_new_quotes(system):
    client,b,_=system;configure(b)
    task,result=run(client,b,['https://electronics.sony.com/p/wh1000xm5-b'])
    def blocked(url):raise SourceFailure('requires_verification','Controlled verification failure.')
    b.collector=SourceCollector(blocked)
    r=call(client,'POST',f'/tasks/{task["task_id"]}/runs',{'reason':'refresh'},'refresh',task['revision'])
    assert r.status_code==201,r.text
    latest=finish(client,b,task)
    assert latest['active_run']['state']=='needs_confirmation'
    assert call(client,'GET',f'/tasks/{task["task_id"]}/prices').json()['data']['quotes']==[]
    assert call(client,'GET',f'/tasks/{task["task_id"]}/results/{result["result_id"]}').status_code==200


def test_pinned_variant_must_belong_to_product_and_survive_a_new_listing_read(system):
    client,b,_=system
    storage = {'100001':256, '100002':512}
    def transport(url):
        sku=url.rsplit('/',1)[1].split('.')[0]
        return listing({'price':'3599.99','priceCurrency':'CNY'}, name='小米 17',
                       sku=sku,brand='小米',category='phone',
                       additionalProperty=[{'name':'ROM','value':storage[sku],'unitText':'GB'},
                                           {'name':'RAM','value':12,'unitText':'GB'}]),url
    b.collector=SourceCollector(transport)
    b.discovery=NoOfficial()
    _,result=run(client,b,['https://item.jd.com/100001.html','https://item.jd.com/100002.html'])
    a,b_item = [a['items'][0] for a in result['alternatives']]
    assert a['variant_id'] and b_item['variant_id'] and a['variant_id']!=b_item['variant_id']
    def create_with_variant(variant,key):
        payload=dict(product_id=a['product_id'],variant_id=variant)
        return call(client,'POST','/tasks',dict(inputs=[dict(kind='product_ref',entry='search',payload=payload)]),key)
    rejected=create_with_variant(b_item['variant_id'],'wrong-variant')
    assert rejected.status_code==422 and rejected.json()['error']['code']=='UNKNOWN_VARIANT'
    accepted=create_with_variant(a['variant_id'],'right-variant')
    assert accepted.status_code==201,accepted.text
    task=finish(client,b,accepted.json()['data'])
    path='/tasks/'+task['task_id']
    quote,=call(client,'GET',path+'/prices').json()['data']['quotes']
    assert quote['configuration']=='12GB+256GB · 公开标价' and quote['evidence_refs']
    storage['100001']=512
    changed=call(client,'POST',path+'/runs',dict(reason='refresh'),'different-capacity',task['revision'])
    assert changed.status_code==201,changed.text
    done=finish(client,b,task)
    assert done['active_run']['state']=='succeeded'
    assert any(i['code']=='variant_mismatch' for i in done['active_run']['issues'])
    assert not call(client,'GET',path+'/prices').json()['data']['quotes']
    final=call(client,'GET',path+'/results/'+done['latest_result_id']).json()['data']
    assert not any(block.get('metric_id')=='purchase_cost' for block in final['blocks'])
    assert call(client,'GET',path+'/results/'+task['latest_result_id']).status_code==200
