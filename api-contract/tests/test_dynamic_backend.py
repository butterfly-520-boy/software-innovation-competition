"""Integration tests require project MySQL/Redis; no SQLite/fakeredis substitutions."""
import base64
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import json
import os
from pathlib import Path
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select,delete,update,func
from sqlalchemy.engine import make_url

import models as m
from mock_api import create_app
from dynamic_backend.config import Settings
from dynamic_backend import schema as s
from dynamic_backend.repository import digest,utcnow
from dynamic_backend.service import Backend
from dynamic_backend.sources import SourceCollector, SourceFailure
from dynamic_backend.worker import run_once
from test_dynamic_sources import page

pytestmark=pytest.mark.skipif(os.environ.get('RUN_SERVICE_TESTS')!='1',reason='Requires MySQL/Redis; set RUN_SERVICE_TESTS=1')
GUEST='guest_integration_12345678901234567890'


@pytest.fixture
def system(tmp_path):
    original=Settings.load()
    url=make_url(original.database_url).set(database='digital_selection_test')
    settings=Settings(url.render_as_string(hide_password=False),original.redis_url,tmp_path,'test_'+uuid.uuid4().hex,dispatch_seconds=1,retry_seconds=0)
    calls=[]
    def transport(url):
        calls.append(url)
        if '/403.' in url: raise SourceFailure('requires_verification','页面要求验证。')
        if '/401.' in url: raise SourceFailure('requires_authorization','页面要求授权。')
        if '/empty.' in url: return b'<html>empty page</html>',url
        sku=url.split('/')[-1].split('.')[0]
        return page('Unregistered Device '+sku,sku=sku,weight=417 if sku.endswith('1') else 521),url
    backend=Backend(settings,SourceCollector(transport)); backend.repo.initialize()
    class NoAdditionalLab:
        def discover(self,identity,force=False):return [],[]
    backend.socpk=NoAdditionalLab() # Provider regressions enable their own controlled lab responses.
    assert backend.repo.engine.url.database=='digital_selection_test'
    with backend.repo.engine.begin() as c:
        for table in reversed(s.metadata.sorted_tables):
            if table.name!='backend_schema_revision': c.execute(delete(table))
    with TestClient(create_app(backend=backend)) as client:
        yield client,backend,calls
    for key in backend.redis.scan_iter(settings.namespace+':*'): backend.redis.delete(key)
    backend.close()


def call(client,method,path,body=None,key=None,revision=None,guest=GUEST):
    headers={'X-Client-Session':guest}
    if key: headers['Idempotency-Key']=key
    if revision is not None: headers['If-Task-Revision']=str(revision)
    return client.request(method,'/v1/live'+path,json=body,headers=headers)


def create(client,url='https://item.jd.com/987654321.html',key='create'):
    body={'inputs':[{'kind':'link','entry':'share','payload':{'url':url,'shared_title':'USER TITLE IS NOT VERIFIED DATA'}}]}
    r=call(client,'POST','/tasks',body,key)
    assert r.status_code==201,r.text
    return r.json()['data'],body


def finish(client,backend,task):
    for _ in range(10):
        run_once(backend)
        r=call(client,'GET','/tasks/'+task['task_id'])
        assert r.status_code==200,r.text
        current=r.json()['data']
        if current['active_run']['state'] not in ('queued','running'): return current
    pytest.fail('worker did not finish')


def current_comparison(client, task):
    return call(client,'GET',f'/tasks/{task["task_id"]}/results/{task["latest_result_id"]}').json()['data']['alternatives']


def test_legacy_six_links_can_add_remove_refresh_and_readd_product(system):
    client,backend,_=system
    products=[f'https://item.jd.com/{10000100+i}.html' for i in range(4)]
    refs=[f'https://www.soundguys.com/review-{index}' for index in range(2)]
    urls=products[:3]+[products[1]+'?utm_source=legacy']+refs
    def links(addresses):
        return [{'kind':'link','entry':'share','payload':{'url':url}} for url in addresses]
    created=call(client,'POST','/tasks',{'inputs':links(urls)},'legacy-comparison-create')
    assert created.status_code==201,created.text
    task=finish(client,backend,created.json()['data'])
    assert len(task['inputs'])==6 and len(current_comparison(client,task))==3
    path=f'/tasks/{task["task_id"]}'
    add=call(client,'POST',path+'/inputs',{'inputs':links(products[3:]),'add_to_comparison':True},'add-fourth',task['revision'])
    assert add.status_code==200,add.text
    task=finish(client,backend,add.json()['data']['task'])
    alternatives=current_comparison(client,task)
    assert len(alternatives)==4 and len(task['inputs'])==7
    duplicate=call(client,'POST',path+'/inputs',{'inputs':links([products[3]+'?utm_source=repeat'])},'repeat',task['revision'])
    assert duplicate.status_code==409
    assert call(client,'GET',path).json()['data']['result_is_current']
    old_result=task['latest_result_id']
    removed=next(a for a in alternatives if str(10000101) in a['label'])
    mutation={'alternative_id':removed['alternative_id']}
    assert call(client,'POST',path+'/comparison/remove',mutation,'no-revision').status_code==428
    assert call(client,'POST',path+'/comparison/remove',mutation,'old-revision',1).status_code==412
    removal=call(client,'POST',path+'/comparison/remove',mutation,'remove-second',task['revision'])
    assert removal.status_code==200,removal.text
    replay=call(client,'POST',path+'/comparison/remove',mutation,'remove-second',task['revision'])
    assert replay.json()['data']['active_run']==removal.json()['data']['active_run']
    task=finish(client,backend,removal.json()['data'])
    assert all('10000101' not in a['label'] for a in current_comparison(client,task))
    assert {i['payload']['url'] for i in task['inputs']}==set([products[0],*products[2:],*refs])
    assert call(client,'GET',f'{path}/results/{old_result}').status_code==200
    refresh=call(client,'POST',path+'/runs',{'reason':'refresh'},'after-remove',task['revision'])
    assert refresh.status_code==201
    task=finish(client,backend,task)
    assert len(current_comparison(client,task))==3
    again=call(client,'POST',path+'/inputs',{'inputs':links([products[1]]),'add_to_comparison':True},'readd',task['revision'])
    assert again.status_code==200,again.text
    task=finish(client,backend,again.json()['data']['task'])
    assert len(current_comparison(client,task))==4
    ref_index=next(index for index,row in enumerate(task['inputs']) if row['payload']['url']==refs[0])
    trim=call(client,'POST',path+'/comparison/remove',{'input_index':ref_index},'drop-review',task['revision'])
    assert trim.status_code==200,trim.text
    task=finish(client,backend,trim.json()['data'])
    assert len(current_comparison(client,task))==4
    assert refs[0] not in {i['payload']['url'] for i in task['inputs']}


def test_remove_last_product_persists_an_empty_comparison(system):
    client,backend,_=system
    task,_=create(client)
    task=finish(client,backend,task)
    item,=current_comparison(client,task)
    path=f'/tasks/{task["task_id"]}'
    result=call(client,'POST',path+'/comparison/remove',{'alternative_id':item['alternative_id']},'remove-last',task['revision'])
    assert result.status_code==200,result.text
    task=finish(client,backend,result.json()['data'])
    assert task['result_is_current'] and task['inputs']==[] and current_comparison(client,task)==[]


def test_dynamic_journey_persistence_and_auditable_source(system):
    client,b,calls=system
    assert client.get('/v1/live/health').json()['data']['ready']
    with b.repo.engine.connect() as c: assert c.execute(select(func.count()).select_from(s.product)).scalar()==0
    task,_=create(client)
    done=finish(client,b,task)
    assert done['active_run']['state']=='succeeded',done
    assert len(calls)==1 and done['source_documents'][0]['fetch_status']=='parsed'
    result=call(client,'GET',f'/tasks/{task["task_id"]}/results/{done["latest_result_id"]}').json()['data']
    m.Result.model_validate(result)
    assert len(result['evidence_refs'])==2
    ref=result['evidence_refs'][0]
    ev=call(client,'GET',f'/tasks/{task["task_id"]}/evidence/{ref["evidence_id"]}?version=1').json()['data']
    assert ev['evidence_type']=='retailer_listing'
    assert ev['value']['value']==417.
    snapshot=call(client,'GET',f'/tasks/{task["task_id"]}/sources/{done["source_documents"][0]["document_id"]}/snapshot')
    assert snapshot.status_code==200 and snapshot.headers['content-type']=='application/octet-stream'
    assert b'Unregistered Device' in snapshot.content
    pid=result['alternatives'][0]['items'][0]['product_id']
    assert call(client,'GET','/products/'+pid).json()['data']['model']=='Unregistered Device 987654321'
    assert call(client,'GET','/products/search?q=Unregistered').json()['data']['items']
    reopened=Backend(b.settings)
    try: assert reopened.repo.get_task(digest(GUEST),task['task_id'])['latest_result_id']==done['latest_result_id']
    finally: reopened.close()


@pytest.mark.parametrize('path,status',[('403','requires_verification'),('401','requires_authorization'),('empty','missing_data')])
def test_source_failure_is_not_fake_product_or_metrics(system,path,status):
    client,b,_=system; task,_=create(client,'https://item.jd.com/'+path+'.html')
    done=finish(client,b,task)
    assert done['active_run']['state']=='needs_confirmation'
    assert done['source_documents'][0]['fetch_status']==status
    assert done['latest_result_id'] is None
    assert done['active_run']['confirmations'][0]['candidate_product_ids']==[]


def test_new_inputs_revision_historical_result_and_cache(system):
    client,b,calls=system; task,_=create(client)
    done=finish(client,b,task); old=done['latest_result_id']
    body={'inputs':[{'kind':'link','entry':'share','payload':{'url':'https://item.jd.com/987654322.html'}}]}
    r=call(client,'POST',f'/tasks/{task["task_id"]}/inputs',body,'append',1)
    assert r.status_code==200,r.text
    done=finish(client,b,r.json()['data']['task'])
    assert done['revision']==2 and len(calls)==2 # First URL reused public raw snapshot.
    result=call(client,'GET',f'/tasks/{task["task_id"]}/results/{done["latest_result_id"]}').json()['data']
    assert len(result['alternatives'])==2
    assert call(client,'GET',f'/tasks/{task["task_id"]}/results/{old}').status_code==200
    assert all(v['comparability']=='unknown' for v in result['blocks'] if v['type']=='metric_comparison')
    assert any(b.redis.ttl(k)>0 for k in b.redis.scan_iter(b.settings.namespace+':source:*'))


def test_idempotency_and_revision_conflicts(system):
    client,b,_=system; task,body=create(client)
    assert call(client,'POST','/tasks',body,'create').json()['data']==task
    different={'inputs':[{'kind':'query','entry':'search','payload':{'text':'different'}}]}
    assert call(client,'POST','/tasks',different,'create').status_code==409
    patch={'constraints':{'budget':{'amount':'5000','currency':'CNY','basis':'total_purchase'}}}
    assert call(client,'PATCH','/tasks/'+task['task_id'],patch,'patch',8).status_code==412
    updated=call(client,'PATCH','/tasks/'+task['task_id'],patch,'patch',1)
    assert updated.status_code==200,updated.text
    assert call(client,'PATCH','/tasks/'+task['task_id'],patch,'patch',1).json()['data']==updated.json()['data']
    assert call(client,'GET','/runs/'+task['active_run']['run_id']).json()['data']['state']=='superseded'
    done=finish(client,b,updated.json()['data'])
    assert done['revision']==2


def test_guest_isolation_and_asset_ownership(system):
    client,b,_=system; task,_=create(client)
    assert call(client,'GET','/tasks/'+task['task_id'],guest='another_guest_12345678901234567890').status_code==404
    png=base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aDTsAAAAASUVORK5CYII=')
    r=client.post('/v1/live/assets',headers={'X-Client-Session':GUEST},files={'file':('test.png',png,'image/png')})
    assert r.status_code==201,r.text
    aid=r.json()['data']['asset_id']; body={'inputs':[{'kind':'asset_ref','entry':'upload','payload':{'asset_id':aid}}]}
    assert call(client,'POST','/tasks',body,'other',guest='another_guest_12345678901234567890').status_code==404
    response=call(client,'POST','/tasks',body,'own')
    done=finish(client,b,response.json()['data'])
    assert done['source_documents'][0]['fetch_status']=='awaiting_extraction'


def test_queue_loss_and_worker_crash_recover_from_mysql(system):
    client,b,_=system; task,_=create(client)
    b.redis.delete(b.queue) # Remove ONLY this test's queue, not other users' Redis keys.
    with b.repo.engine.begin() as c:
        c.execute(update(s.outbox).where(s.outbox.c.run_id==task['active_run']['run_id']).values(next_delivery_at=utcnow()-timedelta(seconds=1)))
    b.dispatch(); rid=b.redis.rpop(b.queue); claimed=b.repo.claim(rid)
    assert claimed is not None
    with b.repo.engine.begin() as c:
        c.execute(update(s.run).where(s.run.c.run_id==rid).values(lease_until=utcnow()-timedelta(seconds=1)))
        c.execute(update(s.outbox).where(s.outbox.c.run_id==rid).values(next_delivery_at=utcnow()-timedelta(seconds=1)))
    done=finish(client,b,task)
    assert done['active_run']['state']=='succeeded'
    assert b.process(claimed) is False # Old lease holder cannot overwrite recovered result.


def test_parallel_same_key_is_one_transaction_and_one_task(system):
    client,b,_=system
    body=m.TaskCreate(inputs=[{'kind':'query','entry':'search','payload':{'text':'new product'}}]).model_dump(mode='json')
    with ThreadPoolExecutor(max_workers=4) as pool:
        values=list(pool.map(lambda _:b.repo.create(digest(GUEST),'parallel',body),range(4)))
    assert len({v['task_id'] for v in values})==1
    with b.repo.engine.connect() as c: assert c.execute(select(func.count()).select_from(s.task)).scalar()==1


def test_redis_outage_leaves_durable_task_and_no_inline_fallback(system,monkeypatch):
    import redis
    client,b,calls=system
    monkeypatch.setattr(b,'enqueue',lambda _:(_ for _ in ()).throw(redis.ConnectionError('offline')))
    task,_=create(client)
    assert task['active_run']['state']=='queued' and not calls
    with b.repo.engine.connect() as c: assert c.execute(select(func.count()).select_from(s.outbox)).scalar()==1
    assert not call(client,'GET','/tasks').json()['data']['items'][0]['source_documents']


def test_explicit_refresh_bypasses_cache_and_indexed_query_is_dynamic(system):
    client,b,calls=system; task,_=create(client)
    done=finish(client,b,task)
    product_id=call(client,'GET',f'/tasks/{task["task_id"]}/results/{done["latest_result_id"]}').json()['data']['alternatives'][0]['items'][0]['product_id']
    product=call(client,'GET','/products/'+product_id).json()['data']
    assert any(i['external_id']=='987654321' and i['identity_kind']=='platform_sku' for i in product['identities'])
    q=call(client,'POST','/tasks',{'inputs':[{'kind':'query','entry':'search','payload':{'text':product['model']}}]},'lookup')
    indexed=finish(client,b,q.json()['data'])
    assert indexed['active_run']['state']=='succeeded'
    assert len(calls)==1
    refreshed=call(client,'POST',f'/tasks/{task["task_id"]}/runs',{'reason':'refresh'},'refresh',1)
    assert refreshed.status_code==201,refreshed.text
    done=finish(client,b,task)
    assert done['active_run']['state']=='succeeded' and len(calls)==2


def test_product_link_pasted_as_query_and_unknown_model_are_not_preset(system):
    client,b,_=system
    body={'inputs':[{'kind':'query','entry':'search','payload':{'text':'请分析 https://item.jd.com/987654321.html。'}}]}
    response=call(client,'POST','/tasks',body,'pasted')
    assert response.status_code==201,response.text
    assert finish(client,b,response.json()['data'])['active_run']['state']=='succeeded'
    response=call(client,'POST','/tasks',{'inputs':[{'kind':'query','entry':'search','payload':{'text':'A never indexed model ZX-2027'}}]},'unknown')
    done=finish(client,b,response.json()['data'])
    assert done['active_run']['state']=='needs_confirmation'
    assert done['active_run']['confirmations'][0]['candidate_product_ids']==[]


def test_learning_sku_promotes_existing_source_url_record(system):
    from dynamic_backend.sources import ParsedSource
    client,b,_=system
    first=ParsedSource('https://item.jd.com/product/NewOpaque.html','jd','retailer','metadata_only','metadata',title='New device',identity_status='metadata_only')
    with b.repo.engine.begin() as c: pid=b.repo.save_product(c,first)
    first.external_id='7777788888'
    with b.repo.engine.begin() as c:
        assert b.repo.save_product(c,first)==pid
        assert c.execute(select(func.count()).select_from(s.product)).scalar()==1
        assert c.execute(select(func.count()).select_from(s.identity)).scalar()==2


def test_upload_limits_and_credential_urls_rejected(system):
    client,b,_=system
    headers={'X-Client-Session':GUEST}
    invalid=client.post('/v1/live/assets',headers=headers,files={'file':('bad.png',b'not an image','image/png')})
    assert invalid.status_code==422
    large=client.post('/v1/live/assets',headers=headers,files={'file':('big.png',b'\x89PNG\r\n\x1a\n'+b'0'*10485760,'image/png')})
    assert large.status_code==413 and large.json()['meta']['data_mode']=='live'
    response=call(client,'POST','/tasks',{'inputs':[{'kind':'query','entry':'search','payload':{'text':'https://user:password@item.jd.com/123.html'}}]},'credentials')
    assert response.status_code==422
