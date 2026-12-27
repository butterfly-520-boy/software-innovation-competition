"""Real MySQL/Redis; web replies here are controlled, separate from live verification."""
import copy,json,os
from urllib.parse import urlsplit,parse_qs
import pytest
from test_dynamic_backend import system,call,finish
from test_chinese_media import CAP,FIX
from dynamic_backend.socpk_data import SOCPKProvider
from dynamic_backend.sources import SourceCollector
from dynamic_backend.discovery import Discovery

pytestmark=pytest.mark.skipif(os.environ.get('RUN_SERVICE_TESTS')!='1',reason='Requires project MySQL/Redis')


def configure(b,revision_mismatch=False):
    calls=[];capture=copy.deepcopy(CAP)
    if revision_mismatch:capture['battery_data']['dataVersion']='changed'
    ids={row['meta']['videoUrl'].split('/video/')[1].split('/')[0]:row['name'] for row in capture['battery_meta']['series']}
    ifixit_models={
        '/api/2.0/wikis/CATEGORY/iPhone_16_Pro':'iPhone 16 Pro',
        '/api/2.0/wikis/CATEGORY/iPhone_17_Pro':'iPhone 17 Pro',
        '/api/2.0/wikis/CATEGORY/iPhone_17_Pro_Max':'iPhone 17 Pro Max',
    }
    def transport(url):
        calls.append(url);p=urlsplit(url)
        if p.hostname=='www.ifixit.com' and p.path in ifixit_models:
            # This media fixture supplies the exact model page without a RAM field.
            title=ifixit_models[p.path]
            return json.dumps({'namespace':'CATEGORY','title':title,'contents_raw':f'== {title} ==\nDevice overview.'}).encode(),url
        if p.hostname=='www.apple.com.cn' and p.path in ('/shop/buy-iphone/iphone-16-pro','/shop/buy-iphone/iphone-17-pro'):
            # A storefront response without an offer for the requested configuration.
            return b'<html><head><title>Apple Store</title></head><body>No matching configuration offered.</body></html>',url
        if p.hostname=='item.jd.com':
            name='iPhone 17 Pro Max 512GB' if p.path=='/20002.html' else 'iPhone 17 Pro 256GB'
            return ('<script type="application/ld+json">'+json.dumps({'@type':'Product','name':'Apple '+name,'brand':'Apple','category':'phone','sku':p.path[1:-5]})+'</script>').encode(),url
        if p.hostname=='socpk.com':
            key=('battery' if 'battery-life' in p.path else 'charge')+('_data' if p.path.endswith('/data') else '_meta')
            return json.dumps(capture[key],ensure_ascii=False).encode(),url
        if p.hostname=='api.bilibili.com' and p.path=='/x/web-interface/view':
            bvid=parse_qs(p.query).get('bvid',[''])[0]
            if bvid=='BV1yXtjeSEDZ':return (FIX/'bilibili-mediastorm-public.json').read_bytes(),url
            if bvid=='BV16kJkzpE3k':
                # The known editorial supplement is absent from this controlled video catalogue.
                return b'{"code":-404,"message":"Video unavailable"}',url
            if bvid in ids:
                return json.dumps({'code':0,'data':{'bvid':bvid,'title':'极客湾测试录像 Apple '+ids[bvid],'owner':{'mid':3546579269060966,'name':'极客湾测试录像'},'duration':99999,'pages':[],'subtitle':{'list':[]}}},ensure_ascii=False).encode(),url
        raise AssertionError('Unexpected controlled request')
    b.collector=SourceCollector(transport);b.socpk=SOCPKProvider(b.fetch_public)
    class NoOfficial:
        def discover(self,identity,force=False):return Discovery('unsupported_family','Controlled test skips official lookup.',identity.model_key)
    b.discovery=NoOfficial()
    return calls


def run(client,b,urls):
    r=call(client,'POST','/tasks',{'inputs':[dict(kind='link',entry='share',payload={'url':u}) for u in urls]},'chinese-media')
    assert r.status_code==201,r.text
    task=finish(client,b,r.json()['data']);assert task['active_run']['state']=='succeeded',task
    result=call(client,'GET',f'/tasks/{task["task_id"]}/results/{task["latest_result_id"]}').json()['data']
    return task,result


def test_two_shopping_links_attach_whole_phone_tests_curves_and_recording_sources(system):
    client,b,_=system;requests=configure(b)
    task,result=run(client,b,['https://item.jd.com/20001.html','https://item.jd.com/20002.html'])
    assert len(result['alternatives'])==2 and len(task['source_documents'])==8
    reviews=call(client,'GET',f'/tasks/{task["task_id"]}/reviews').json()['data']
    assert len(reviews['measurements'])==4
    assert {m['evidence']['metric_id'] for m in reviews['measurements']}=={'battery_runtime_socpk_5','charging_duration_full'}
    curves=[x for x in result['blocks'] if x['type']=='series_chart']
    assert len(curves)==2 and all(len(c['series'])==1 for c in curves)
    assert all(c['x_axis']['unit']=='min' and c['y_axis']['unit']=='Wh' for c in curves)
    assert all(len(c['series'][0]['points'])>2 for c in curves)
    battery=next(x for x in result['blocks'] if x.get('metric_id')=='battery_runtime_socpk_5')
    assert {d['value']['value'] for d in battery['data']}=={439.0,534.0}
    videos=call(client,'GET',f'/tasks/{task["task_id"]}/videos').json()['data']
    assert len(videos['videos'])==2 and all(len(v['target_product_ids'])==1 for v in videos['videos'])
    assert all(v['video']['measurement_extracted'] is False for v in videos['videos'])
    assert not any(x.get('metric_id')=='video_duration' for x in result['blocks'])
    # One actual catalogue/data fetch shared between both targets.
    assert sum('/api/pages/battery-life-5-0/data' in u for u in requests)==1
    assert sum('/api/pages/charge-curves/data' in u for u in requests)==1
    assert call(client,'GET',f'/tasks/{task["task_id"]}/videos',guest='another_guest_1234567890123456789').status_code==404


def test_data_revision_conflict_preserves_missing_and_other_available_test(system):
    client,b,_=system;configure(b,revision_mismatch=True)
    task,result=run(client,b,['https://item.jd.com/20001.html'])
    assert not any(x.get('metric_id')=='battery_runtime_socpk_5' for x in result['blocks'])
    assert any(x['type']=='series_chart' for x in result['blocks'])
    assert call(client,'GET',f'/tasks/{task["task_id"]}/videos').json()['data']['videos']==[]


def test_mediastorm_video_can_be_supplied_without_becoming_an_unrelated_third_product(system):
    client,b,_=system;configure(b)
    task,result=run(client,b,['https://item.jd.com/20001.html','https://www.bilibili.com/video/BV1yXtjeSEDZ/'])
    assert len(result['alternatives'])==1 # Video is iPhone16Pro; shopping item is 17Pro.
    report=call(client,'GET',f'/tasks/{task["task_id"]}/videos').json()['data']
    video=next(v for v in report['videos'] if v['video']['publisher']=='影视飓风')
    assert video['target_product_ids']==[] and video['video']['analysis_status']=='metadata_only'


def test_raw_public_artifact_cache_keeps_original_observation_time_and_refresh_bypasses(system):
    _,b,_=system;requests=configure(b)
    url='https://socpk.com/api/pages/battery-life-5-0'
    first=b.fetch_public(url);cached=b.fetch_public(url)
    assert first.collected_at==cached.collected_at and first.sha256==cached.sha256 and len(requests)==1
    fresh=b.fetch_public(url,force=True)
    assert fresh.collected_at>=first.collected_at and len(requests)==2


def test_name_query_can_discover_published_phone_tests_without_registered_product(system):
    client,b,_=system;configure(b)
    r=call(client,'POST','/tasks',{'inputs':[dict(kind='query',entry='search',payload={'text':'红米 K90 至尊版'})]},'query-lab')
    assert r.status_code==201,r.text
    task=finish(client,b,r.json()['data']);assert task['active_run']['state']=='succeeded',task
    result=call(client,'GET',f'/tasks/{task["task_id"]}/results/{task["latest_result_id"]}').json()['data']
    assert len(result['alternatives'])==1 and any(x['type']=='series_chart' for x in result['blocks'])
    assert any(x.get('metric_id')=='battery_runtime_socpk_5' for x in result['blocks'])


def test_official_spec_and_matching_video_are_one_purchase_subject(system):
    client,b,_=system;configure(b);original=b.collector.transport
    def transport(url):
        if 'support.apple.com' in url:return '<h1>iPhone 16 Pro - 技术规格</h1><p>重量：199 克</p>'.encode(),url
        return original(url)
    b.collector=SourceCollector(transport)
    task,result=run(client,b,['https://www.bilibili.com/video/BV1yXtjeSEDZ/','https://support.apple.com/zh-cn/test16'])
    assert len(result['alternatives'])==1
    videos=call(client,'GET',f'/tasks/{task["task_id"]}/videos').json()['data']['videos']
    assert len(videos)==1 and videos[0]['target_product_ids']==[result['alternatives'][0]['items'][0]['product_id']]
