"""Deterministic adapter responses with real MySQL/Redis, separate from live-web checks."""
import json
from urllib.parse import urlsplit
import pytest
from test_dynamic_backend import system,call,finish
from dynamic_backend.sources import SourceCollector
from dynamic_backend.discovery import OfficialDiscovery

pytestmark=pytest.mark.skipif(__import__('os').environ.get('RUN_SERVICE_TESTS')!='1',reason='Requires project MySQL/Redis')


def merchant(name,brand,category):
    obj={'@context':'https://schema.org','@type':'Product','name':name,'brand':{'name':brand},'category':category}
    return ('<script type="application/ld+json">'+json.dumps(obj)+'</script>').encode()


def configure(b,wrong=False):
    requests=[]
    def transport(url):
        requests.append(url)
        if 'item.jd.com' in url:
            sku=urlsplit(url).path.split('/')[-1].split('.')[0]
            title={'10001':('Apple iPhone 17 Pro 256GB','Apple','phone'),'10002':('Apple iPhone 17 Pro Max 512GB','Apple','phone'),
                   '20001':('Sony ILCE-7M4 单机身','Sony','camera'),'20002':('Sony ILCE-7M4 套机含镜头','Sony','camera')}[sku]
            return merchant(*title),url
        if url.endswith('/108044'):
            return '<a href="/999771">请参阅 iPhone 17 Pro 的技术规格</a><a href="/999772">请参阅 iPhone 17 Pro Max 的技术规格</a>'.encode(),url
        if 'digital-cameras-interchangeable' in url:
            return b'<a href="/electronics/support/e-mount-body-ilce-7-series/ilce-7m4">ILCE-7M4</a>',url
        if 'support.apple.com' in url:
            is_max=url.endswith('999772') or wrong
            name='iPhone 17 Pro Max' if is_max else 'iPhone 17 Pro'
            return f'<h1>{name} - 技术规格</h1><p>重量： {231 if is_max else 204} 克</p><p>厚度： 8.75 毫米</p>'.encode(),url
        weight=665 if '/second/' in url else 658
        return f'<h1>ILCE-7M4 Specifications</h1><p>WEIGHT (WITH BATTERY AND MEMORY CARD INCLUDED)</p><p>Approx. {weight} g</p>'.encode(),url
    b.collector=SourceCollector(transport);b.discovery=OfficialDiscovery(b.fetch_index)
    return requests


def compare(client,b,urls):
    response=call(client,'POST','/tasks',{'inputs':[{'kind':'link','entry':'share','payload':{'url':u}} for u in urls]},'comparison')
    assert response.status_code==201,response.text
    task=finish(client,b,response.json()['data']);assert task['active_run']['state']=='succeeded',task
    result=call(client,'GET',f'/tasks/{task["task_id"]}/results/{task["latest_result_id"]}').json()['data']
    return task,result


def test_two_new_links_discover_official_specs_and_keep_two_purchase_objects(system):
    client,b,_=system;requests=configure(b)
    task,result=compare(client,b,['https://item.jd.com/10001.html','https://item.jd.com/10002.html'])
    assert len(result['alternatives'])==2
    assert len(task['source_documents'])==4
    assert len([s for s in task['source_documents'] if s['origin']=='official_discovery'])==2
    associations=call(client,'GET',f'/tasks/{task["task_id"]}/associations').json()['data']
    assert len(associations)==2 and {a['decision'] for a in associations}=={'model_reference'}
    discovered=call(client,'GET',f'/tasks/{task["task_id"]}/discovery').json()['data']
    assert all(a['details']['status']=='found' for a in discovered)
    assert sum(u.endswith('/108044') for u in requests)==1
    weight=next(x for x in result['blocks'] if x.get('metric_id')=='carry_weight')
    assert weight['comparability']=='comparable'
    assert {x['value']['value'] for x in weight['data']}=={204.,231.}
    matrix=next(x for x in result['blocks'] if x['type']=='capability_matrix')
    assert {c['value']['value'] for row in matrix['rows'] if row['capability_id']=='storage_gb' for c in row['cells']}=={'256','512'}
    pid=result['alternatives'][0]['items'][0]['product_id']
    product=call(client,'GET','/products/'+pid).json()['data']
    assert product['normalized_identity']['status']=='identified' and product['variants']
    refreshed=call(client,'POST',f'/tasks/{task["task_id"]}/runs',{'reason':'refresh'},'force-official-refresh',1)
    assert refreshed.status_code==201,refreshed.text
    latest=finish(client,b,task)
    assert latest['active_run']['state']=='succeeded'
    assert sum(u.endswith('/108044') for u in requests)==3 # Initial shared index + two explicitly forced target lookups.


def test_wrong_model_page_is_recorded_but_not_used_as_evidence_for_target(system):
    client,b,_=system;configure(b,wrong=True)
    task,result=compare(client,b,['https://item.jd.com/10001.html'])
    associations=call(client,'GET',f'/tasks/{task["task_id"]}/associations').json()['data']
    assert associations[0]['decision']=='rejected'
    assert len(result['alternatives'])==1
    assert not any(x.get('metric_id')=='carry_weight' for x in result['blocks'])


def test_body_reference_never_becomes_camera_kit_total(system):
    client,b,_=system;configure(b)
    task,result=compare(client,b,['https://item.jd.com/20001.html','https://item.jd.com/20002.html'])
    assert len(result['alternatives'])==2
    weight=next(x for x in result['blocks'] if x.get('metric_id')=='carry_weight')
    assert sum(d['value']['kind']=='number' for d in weight['data'])==1
    assert sum(d['value']['kind']=='missing' for d in weight['data'])==1
    assert weight['comparability']=='unknown'
    assert any(i['code']=='scope_mismatch' for block in result['blocks'] if block['type']=='evidence_issues' for i in block['issues'])


def test_conflicting_official_numbers_are_not_averaged(system):
    client,b,_=system;configure(b)
    task,result=compare(client,b,['https://item.jd.com/20001.html','https://www.sony.com/first/specifications','https://www.sony.com/second/specifications'])
    weight=next(x for x in result['blocks'] if x.get('metric_id')=='carry_weight')
    assert weight['data'][0]['value']['kind']=='missing'
    issues=[i for x in result['blocks'] if x['type']=='evidence_issues' for i in x['issues']]
    assert any(i['code']=='conflicting_evidence' and len(i['evidence_refs'])==2 for i in issues)


def test_cross_category_physical_fields_not_forced_onto_same_chart(system):
    client,b,_=system;configure(b)
    task,result=compare(client,b,['https://item.jd.com/10001.html','https://item.jd.com/20001.html'])
    assert next(x for x in result['blocks'] if x.get('metric_id')=='carry_weight')['comparability']=='not_comparable'


def test_new_name_query_discovers_official_model_without_claiming_sku_variant(system):
    client,b,_=system;configure(b)
    response=call(client,'POST','/tasks',{'inputs':[{'kind':'query','entry':'search','payload':{'text':'Apple iPhone 17 Pro 256GB'}}]},'model-search')
    assert response.status_code==201,response.text
    task=finish(client,b,response.json()['data']);assert task['active_run']['state']=='succeeded',task
    result=call(client,'GET',f'/tasks/{task["task_id"]}/results/{task["latest_result_id"]}').json()['data']
    assert len(result['alternatives'])==1
    matrix=next(x for x in result['blocks'] if x['type']=='capability_matrix')
    storage=next(r for r in matrix['rows'] if r['capability_id']=='storage_gb')
    assert storage['cells'][0]['value']['kind']=='missing'


def test_official_page_verification_failure_keeps_listing_and_failure_trace(system):
    from dynamic_backend.sources import SourceFailure
    client,b,_=system;configure(b)
    original=b.collector.transport
    def transport(url):
        if url.endswith('/999771'):raise SourceFailure('requires_verification','来源要求验证。')
        return original(url)
    b.collector=SourceCollector(transport)
    task,result=compare(client,b,['https://item.jd.com/10001.html'])
    assert len(result['alternatives'])==1
    links=call(client,'GET',f'/tasks/{task["task_id"]}/associations').json()['data']
    assert links[0]['decision']=='source_unavailable' and links[0]['source_product_id'] is None
    assert not any(b.get('metric_id')=='carry_weight' for b in result['blocks'])


def test_two_user_supplied_official_variants_remain_two_objects(system):
    client,b,_=system
    def transport(url):
        capacity='256' if '/one/' in url else '512'
        return f'<h1>iPhone 17 Pro {capacity}GB - 技术规格</h1><p>重量：204 克</p>'.encode(),url
    b.collector=SourceCollector(transport)
    task,result=compare(client,b,['https://support.apple.com/one/spec','https://support.apple.com/two/spec'])
    assert len(result['alternatives'])==2
    links=call(client,'GET',f'/tasks/{task["task_id"]}/associations').json()['data']
    assert links and all(a['decision']=='rejected' for a in links)
