import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import models as m
from mock_api import create_app
from real_api import LiveStore
from real_sources import BY_ID, CATALOG, extract, matches

EXCERPTS = json.loads((Path(__file__).parent/'fixtures/real-spec-excerpts.json').read_text(encoding='utf-8'))
SESSION = 'guest_test_1234567890123456789'


@pytest.mark.parametrize('p', CATALOG, ids=lambda p: p.id)
def test_captured_source_excerpts_preserve_configuration_and_units(p):
    case = EXCERPTS[p.id]
    parsed = extract(p, case['html'].encode())
    facts = {f['metric_id']:f for f in parsed['facts']}
    assert {k:v['value'] for k,v in facts.items()} == case['expected']
    assert facts['carry_weight']['unit'] == 'g'
    assert all(f['excerpt'] and f['scope'] for f in parsed['facts'])
    assert len(case['original_sha256']) == 64


def test_pro_max_does_not_also_select_pro_and_unknown_does_not_guess():
    assert [p.id for p in matches('京东 iPhone 16 Pro Max 256GB')] == ['apple_iphone16promax']
    assert len(matches('iPhone 16 Pro 与 iPhone 16 Pro Max')) == 2
    assert matches('红米K70 这款手机如何') == []


def test_challenge_or_missing_body_never_generates_metrics():
    p = CATALOG[0]
    with pytest.raises(ValueError, match='人工验证'):
        extract(p, b'<script src="https://challenges.cloudflare.com/turnstile/v0/api.js"></script>')
    with pytest.raises(ValueError):
        extract(p, b'<html>generic store navigation</html>')


@pytest.fixture
def api(tmp_path):
    # Real captured excerpts, fixed fixture transport; never call public websites in tests.
    store = LiveStore(tmp_path, fetcher=lambda p: EXCERPTS[p.id]['html'].encode())
    with TestClient(create_app(live_store=store)) as client:
        yield client, store
    if store._pool:
        store._pool.shutdown(wait=True)


def send(client, method, path, *, key=None, revision=None, session=SESSION, **kwargs):
    headers = {'X-Client-Session':session}
    if key: headers['Idempotency-Key'] = key
    if revision is not None: headers['If-Task-Revision'] = str(revision)
    return client.request(method, '/v1/live'+path, headers=headers, **kwargs)


def create(client, text, key='create', extras=None):
    body = {'inputs':[{'kind':'query','entry':'search','payload':{'text':text}}]}
    if extras: body.update(extras)
    res = send(client,'POST','/tasks',key=key,json=body)
    assert res.status_code == 201, res.text
    assert res.headers['X-Data-Mode'] == 'live'
    m.Task.model_validate(res.json()['data'])
    return res.json()['data'], body


def finish(client, task):
    deadline=time.monotonic()+6
    while time.monotonic() < deadline:
        response=send(client,'GET','/tasks/'+task['task_id'])
        current=response.json()['data']
        if current['active_run']['state'] not in ('queued','running'): return current
        time.sleep(.015)
    pytest.fail('local worker did not settle')


def result(client, task):
    current=finish(client,task)
    assert current['active_run']['state']=='succeeded',current
    res=send(client,'GET',f'/tasks/{task["task_id"]}/results/{current["latest_result_id"]}')
    assert res.status_code==200,res.text
    return m.Result.model_validate(res.json()['data']), current


def test_real_journey_has_auditable_evidence_and_no_fake_price_or_curve(api):
    client,store=api
    task,_=create(client,'iPhone 16 Pro 和 iPhone 16 Pro Max')
    r,current=result(client,task)
    assert len(r.alternatives)==2 and len(r.evidence_refs)==6
    assert r.quality=='partial'
    assert not any(b.type=='series_chart' for b in r.blocks)
    weights=next(b for b in r.blocks if getattr(b,'metric_id',None)=='carry_weight')
    assert {d.value.value for d in weights.data}=={199.,227.}
    assert weights.comparability=='comparable'
    e=send(client,'GET',f'/tasks/{task["task_id"]}/evidence/{r.evidence_refs[0].evidence_id}?version=1')
    ev=m.Evidence.model_validate(e.json()['data'])
    assert ev.source.url.host=='support.apple.com'
    assert ev.extraction_status=='unverified'
    assert 'snapshot_sha256' in [a.key for a in ev.conditions]
    assert (store.directory/'snapshots').is_dir()
    assert send(client,'GET',f'/tasks/{task["task_id"]}',session='another_guest_123456789012345').status_code==404


def test_share_text_resolves_but_link_only_needs_confirmation(api):
    client,_=api
    task,_=create(client,'请识别商品',extras={'inputs':[{'kind':'link','entry':'share','payload':{'url':'https://item.jd.com/123.html','shared_title':'iPhone 16 Pro Max 256GB'}}]})
    r,_=result(client,task)
    assert len(r.alternatives)==1
    assert r.alternatives[0].items[0].product_id=='apple_iphone16promax'
    task,_=create(client,'请识别商品',key='link-only',extras={'inputs':[{'kind':'link','entry':'share','payload':{'url':'http://127.0.0.1/private'}}]})
    done=finish(client,task)
    assert done['active_run']['state']=='needs_confirmation'
    # The incoming arbitrary link is not passed to fetcher; no SSRF or guessed SKU lookup.


def test_variant_confirmation_is_explicit_and_cross_category_not_ranked(api):
    client,_=api
    task,_=create(client,'Apple Watch Series 10 42mm 蜂窝版')
    done=finish(client,task)
    assert done['active_run']['state']=='needs_confirmation'
    assert done['active_run']['confirmations'][0]['code']=='ambiguous_variant'
    task,_=create(client,'Sony a6700 与 iPhone 16 Pro',key='cross')
    r,_=result(client,task)
    assert all(b.comparability=='not_comparable' for b in r.blocks if b.type=='metric_comparison')


def test_revision_replay_persistence_and_no_budget_invention(api):
    client,store=api
    task,body=create(client,'WH-1000XM5')
    r,_=result(client,task)
    assert send(client,'POST','/tasks',key='create',json=body).json()['data']==task
    assert send(client,'POST','/tasks',key='create',json={'inputs':[{'kind':'query','entry':'search','payload':{'text':'different'}}]}).status_code==409
    patch={'constraints':{'budget':{'amount':'1000','currency':'CNY','basis':'total_purchase'}}}
    assert send(client,'PATCH','/tasks/'+task['task_id'],key='bad-rev',revision=8,json=patch).status_code==412
    updated=send(client,'PATCH','/tasks/'+task['task_id'],key='patch',revision=1,json=patch).json()['data']
    r2,current=result(client,updated)
    assert r2.task_revision==2
    assert any('缺少真实售价' in c.text for b in r2.blocks if b.type=='summary' for c in b.claims)
    assert send(client,'PATCH','/tasks/'+task['task_id'],key='patch',revision=1,json=patch).json()['data']==updated
    reopened=LiveStore(store.directory)
    assert reopened.task(store.owner(SESSION),task['task_id'])['latest_result_id']==current['latest_result_id']
    assert send(client,'GET',f'/tasks/{task["task_id"]}/results/{r.result_id}').status_code==200


def test_source_failure_is_partial_and_unsupported_input_is_rejected(api):
    client,store=api
    def fail(p): raise OSError('network unavailable')
    store.fetcher=fail
    task,_=create(client,'iPhone 16 Pro')
    r,_=result(client,task)
    assert not r.evidence_refs
    assert any(i.code=='source_unavailable' for b in r.blocks if b.type=='evidence_issues' for i in b.issues)
    invalid={'inputs':[{'kind':'asset_ref','entry':'upload','payload':{'asset_id':'image_demo'}}]}
    res=send(client,'POST','/tasks',key='image',json=invalid)
    assert res.status_code==422 and res.json()['meta']['data_mode']=='live'
    assert client.get('/v1/live/capabilities').status_code==200
    assert client.post('/v1/live/tasks',json=invalid).status_code==422


def test_failed_refresh_preserves_timestamp_and_marks_stale(tmp_path):
    def fail(p): raise OSError('offline')
    store=LiveStore(tmp_path,fetcher=fail)
    p=CATALOG[0]
    snapshot=store.snapshot(p,EXCERPTS[p.id]['html'].encode())
    snapshot['collected_at']='2020-01-01T00:00:00+00:00'
    store.put('source',p.id,snapshot)
    actual,problem=store.acquire(p)
    assert actual['collected_at']==snapshot['collected_at']
    assert problem['code']=='source_stale'
