"""Actual captured public numerical records plus explicitly controlled failure cases."""
import base64
import copy
import hashlib
import json
from pathlib import Path
import pytest
from dynamic_backend.chart_codec import decode_chart
from dynamic_backend.public_data import PublicArtifact
from dynamic_backend.socpk_data import SOCPKProvider
from dynamic_backend.identification import identify
from dynamic_backend.sources import SourceCollector,parse_source
from dynamic_backend.bilibili_data import parse_video

FIX=Path(__file__).parent/'fixtures'
CAP=json.loads((FIX/'socpk-public-records.json').read_text(encoding='utf-8'))


def catalogue_fetch(capture=None):
    capture=capture or CAP
    def fetch(url,force=False):
        kind='battery' if 'battery-life-5-0' in url else 'charge'
        raw=json.dumps(capture[kind+('_data' if url.endswith('/data') else '_meta')],ensure_ascii=False).encode()
        sha=hashlib.sha256(raw).hexdigest()
        return PublicArtifact(url,raw,sha,'controlled/'+sha,'2026-11-18T10:40:00+00:00')
    return fetch


def test_independent_decoder_matches_published_browser_decoder_reference():
    for row in CAP['battery_data']['series']:
        assert decode_chart(row['p'])==pytest.approx(CAP['expected_scalars'][str(row['id'])],abs=1e-9)
    for row in CAP['charge_data']['series']:
        decoded=decode_chart(row['p']);edges=CAP['expected_curve_edges'][str(row['id'])]
        assert decoded[0]==pytest.approx(edges[0],abs=1e-9)
        assert decoded[-1]==pytest.approx(edges[-1],abs=1e-9)


@pytest.mark.parametrize('payload',['','!!!!',base64.b64encode(b'\x03'+b'\x00'*10).decode(),CAP['battery_data']['series'][0]['p'][:-4]])
def test_chart_decoder_rejects_bad_or_truncated_payloads(payload):
    with pytest.raises(ValueError):decode_chart(payload)


def test_chart_decoder_enforces_counts_and_no_hidden_trailing_bytes():
    payload=CAP['charge_data']['series'][0]['p']
    with pytest.raises(ValueError):decode_chart(payload,max_values=2)
    raw=base64.b64decode(CAP['battery_data']['series'][0]['p'])
    with pytest.raises(ValueError):decode_chart(base64.b64encode(raw+b'\0').decode())


def test_live_catalogue_model_matching_does_not_confuse_xiaomi_and_apple():
    provider=SOCPKProvider(catalogue_fetch())
    for name in ['Apple iPhone 17 Pro','Apple iPhone 17 Pro Max','红米 K90 至尊版']:
        identity=identify(name);records,attempts=provider.discover(identity)
        assert len(records)==2 and all(a.status=='found' for a in attempts)
        assert all(r.identity.model_key==identity.model_key and r.identity.scope=='model' for r in records)
        assert all(r.external_id and r.raw for r in records)
        battery=next(r for r in records if r.external_id.startswith('battery'))
        assert battery.related_videos and {c['key'] for c in battery.facts[0].conditions}>={'publisher','test_protocol','system_version','dataset_version','series_id','video_url'}
        charging=next(r for r in records if r.external_id.startswith('charge'))
        curve=next(f for f in charging.facts if f.value['kind']=='series')
        assert curve.value['x_unit']=='min' and curve.value['y_unit']=='Wh'
        assert len(curve.value['points'])>2
        duration=next(f for f in charging.facts if f.key=='charging_duration_full').value['value']
        assert curve.value['points'][-1]['x']==pytest.approx(duration,abs=1.0)


def test_charging_curve_must_agree_with_independent_full_duration_metadata():
    capture=copy.deepcopy(CAP)
    for s in capture['charge_meta']['series']:s.setdefault('meta',{})['fullDurationMinutes']=1.0
    records,attempts=SOCPKProvider(catalogue_fetch(capture)).discover(identify('Apple iPhone 17 Pro'))
    assert not any(r.external_id.startswith('charge') for r in records)
    assert any(a.status=='unavailable' for a in attempts)


def test_mixed_dataset_revisions_never_publish_measurements():
    capture=copy.deepcopy(CAP);capture['battery_data']['dataVersion']='mismatch'
    records,attempts=SOCPKProvider(catalogue_fetch(capture)).discover(identify('Apple iPhone 17 Pro'))
    assert not any(r.external_id.startswith('battery') for r in records)
    assert any(a.status=='unavailable' for a in attempts)


def test_component_curves_or_wrong_units_cannot_become_whole_phone_metrics():
    identity=identify('Sony WH-1000XM5');assert SOCPKProvider(catalogue_fetch()).discover(identity)==([],[])
    capture=copy.deepcopy(CAP);capture['charge_meta']['config']['xUnit']='W';capture['charge_meta']['config']['yUnit']='分'
    records,_=SOCPKProvider(catalogue_fetch(capture)).discover(identify('Apple iPhone 17 Pro'))
    assert not any(f.value['kind']=='series' for r in records for f in r.facts)


def test_bilibili_uses_account_id_and_keeps_duration_out_of_product_metrics():
    raw=(FIX/'bilibili-mediastorm-public.json').read_bytes();url='https://www.bilibili.com/video/BV1yXtjeSEDZ/'
    p=parse_video(url,raw)
    assert p.status=='metadata_only' and not p.facts
    assert p.video_metadata['publisher']=='影视飓风'
    assert p.video_metadata['measurement_extracted'] is False
    assert p.video_metadata['subtitle_status']=='not_exposed_in_public_metadata'
    spoof=json.loads(raw);spoof['data']['owner']['mid']=123;spoof['data']['owner']['name']='影视飓风'
    assert parse_video(url,json.dumps(spoof).encode()).video_metadata['publisher'] is None


def test_bilibili_only_returns_official_cdn_covers():
    video=json.loads((FIX/'bilibili-mediastorm-public.json').read_bytes())
    url='https://www.bilibili.com/video/BV1yXtjeSEDZ/'
    video['data']['pic']='//i2.hdslb.com/bfs/archive/example.jpg'
    parsed=parse_video(url,json.dumps(video).encode())
    assert parsed.video_metadata['cover_url']=='https://i2.hdslb.com/bfs/archive/example.jpg'
    for bogus in ('https://i2.hdslb.com.evil.example/bfs/archive/example.jpg','http://127.0.0.1/bfs/archive/example.jpg',
                  'https://i2.hdslb.com/bfs/archive/../../example.jpg'):
        video['data']['pic']=bogus
        assert 'cover_url' not in parse_video(url,json.dumps(video).encode()).video_metadata


def test_wrong_video_id_is_not_silently_adopted():
    raw=(FIX/'bilibili-mediastorm-public.json').read_bytes()
    p=parse_video('https://www.bilibili.com/video/BV1z83G6hEAj/',raw)
    assert p.video_metadata is None and not p.facts


def test_bilibili_collector_requests_public_metadata_and_reparses_cache():
    calls=[];raw=(FIX/'bilibili-mediastorm-public.json').read_bytes()
    def transport(url):calls.append(url);return raw,url
    p=SourceCollector(transport).collect('https://www.bilibili.com/video/BV1yXtjeSEDZ/')
    assert calls==['https://api.bilibili.com/x/web-interface/view?bvid=BV1yXtjeSEDZ']
    assert p.external_id=='BV1yXtjeSEDZ'
    cached=parse_source(p.url,p.raw)
    assert cached.video_metadata==p.video_metadata


def test_xiaomi_capacity_and_canon_camera_names_remain_distinct():
    assert identify('小米17ProMax512GB').model_key==identify('17 Pro Max',brand='小米').model_key
    assert identify('红米 K90 至尊版').model_key==identify('K90 Ultra',brand='Redmi').model_key
    assert identify('佳能EOS R5 C评测').model_key==identify('Canon EOS R5 C 单机身').model_key
