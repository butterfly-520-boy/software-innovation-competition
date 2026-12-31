"""Verify real publisher bytes over loopback HTTP, worker, MySQL and Redis.

This script uses only the explicit local acceptance database. Network access for
source collection is replaced with receipt-verified bytes; no device or account.
Do not count this as live Internet discovery. Missing URLs return unavailable.
"""
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import socket
import sys
import threading
import time
from uuid import uuid4

import httpx
from sqlalchemy.engine import make_url
import uvicorn

API = Path(__file__).resolve().parents[1]
ROOT = API.parent
sys.path.insert(0, str(API))
from application import create_app
from dynamic_backend.category_specs import FIELDS
from dynamic_backend.config import Settings
from dynamic_backend.socpk_efficiency import METRIC_PREFIX
from dynamic_backend.independent_labs import LAB_FIELDS
from dynamic_backend.media_data import MEDIA_FIELDS
from dynamic_backend.service import Backend
from dynamic_backend.sources import SourceCollector, SourceFailure, normalize_url
from dynamic_backend.worker import run_once

MODELS = dict(phone='iphone16pro',tablet='ipadpro13m4',laptop='macbookair13m4',
              headphones='sonywh1000xm5',camera='sony6700',watch='watchseries10')


def load(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


class Snapshots:
    def __init__(self, work, acquire_missing=False):
        from dynamic_backend.sources import PublicTransport
        self.sources, self.official, self.media, self.calls, self.blocked = {}, {}, {}, [], set()
        for row in load(Path(__file__).with_name('multicategory_023_sources.json')):
            source=(ROOT/row['path']).resolve()
            assert source.is_relative_to(ROOT/'output')
            cached=work/'reacquired'/row['sha256']
            if source.is_file():
                raw=source.read_bytes()
                if row.get('legacy_crlf') and hashlib.sha256(raw).hexdigest()!=row['sha256']:
                    raw=raw.replace(bytes((13,10)),bytes((10,)))
            elif cached.is_file():
                raw=cached.read_bytes()
            elif acquire_missing:
                raw,final=PublicTransport()(row['url'])
                if final!=row['final_url'] or hashlib.sha256(raw).hexdigest()!=row['sha256']:
                    raise ValueError('Publisher revision changed; cannot replay historical receipt: '+row['url'])
                cached.parent.mkdir(parents=True,exist_ok=True);cached.write_bytes(raw)
            else:
                raise FileNotFoundError(f"Missing recorded bytes for {row['url']}; use --acquire-missing to try the same public revision.")
            assert hashlib.sha256(raw).hexdigest()==row['sha256'],row['url']
            self.sources[normalize_url(row['url'])]=(raw,row['final_url'],row['sha256'],row['capture'])
            if row['role']=='official':self.official[row['label']]=row['url']
            elif row['role']=='review':self.media[row['label']]=row['url']

    def __call__(self, url):
        key=normalize_url(url);self.calls.append(key)
        if key not in self.sources or key in self.blocked:
            raise SourceFailure('unavailable','此离线回放没有该地址本轮的原始响应。')
        return self.sources[key][:2]


@contextmanager
def loopback(backend):
    sock=socket.socket();sock.bind(('127.0.0.1',0));sock.listen(32)
    port=sock.getsockname()[1]
    server=uvicorn.Server(uvicorn.Config(create_app(backend=backend,include_demo=False),log_level='error'))
    thread=threading.Thread(target=server.run,kwargs={'sockets':[sock]},daemon=True);thread.start()
    try:
        for _ in range(100):
            if server.started:break
            time.sleep(.1)
        assert server.started
        with httpx.Client(base_url=f'http://127.0.0.1:{port}/v1/live',timeout=60,trust_env=False) as http:
            yield http
    finally:
        server.should_exit=True;thread.join(8);sock.close()


def data(client, method, path, owner, **kw):
    headers={'X-Client-Session':owner}
    if method=='POST':headers['Idempotency-Key']=uuid4().hex
    r=client.request(method,path,headers=headers,**kw)
    assert r.status_code in {200,201},(path,r.status_code,r.text[:1100])
    return r.json()['data']


def verify_case(client, backend, store, owner, category, urls, *, expect_media=True, export_directory=None):
    start=len(store.calls)
    task=data(client,'POST','/tasks',owner,json={'inputs':[dict(kind='link',entry='share',payload={'url':u}) for u in urls]})
    path='/tasks/'+task['task_id']
    for _ in range(15):
        run_once(backend)
        task=data(client,'GET',path,owner)
        if task['active_run']['state'] not in ('running','queued'):break
    assert task['active_run']['state']=='succeeded',(category,task['active_run'])
    rpath=path+'/results/'+task['latest_result_id']
    result=data(client,'GET',rpath,owner)
    assert len(result['alternatives'])==1,(category,result['alternatives'])
    if export_directory:
        export_directory.mkdir(parents=True,exist_ok=True)
        for name,route in [('result',rpath),('reviews',path+'/reviews')]:
            envelope=client.get(route,headers={'X-Client-Session':owner})
            envelope.raise_for_status()
            (export_directory/f'actual-professional-{category}-{name}.json').write_bytes(envelope.content)
    audit=data(client,'GET',rpath+'/audit',owner)
    reviews=data(client,'GET',path+'/reviews',owner)
    discoveries=data(client,'GET',path+'/discovery',owner)
    documents={d['document_id']:d for d in data(client,'GET',path+'/sources',owner)}
    coverage=next(b for b in result['blocks'] if b['block_id']=='professional_evidence_coverage')
    listed={(r['evidence_id'],r['version']) for r in result['evidence_refs']}
    groups={g['metric_id'] for g in audit['groups']}
    out={'category':category,'input_urls':urls,'task_id':task['task_id'],'result_id':result['result_id'],
         'target':result['alternatives'][0]['label'],'official':{},'sample':{},'chip':{},'coverage':{},
         'review_metrics':sorted(x['evidence']['metric_id'] for x in reviews['measurements']),
         'attempts':[{'provider':x['details'].get('provider'),'status':x['details'].get('status'),
                      'steps':[{'url':s['url'],'sha256':s.get('snapshot_sha256')} for s in x['details'].get('steps',[])]}
                     for x in discoveries]}
    snapshots={}
    for row in coverage['rows']:
        cell=row['cells'][0];value=cell['value'];out['coverage'][row['capability_id']]=value.get('value', value.get('reason'))
    for block in result['blocks']:
        k=block.get('metric_id')
        if k not in FIELDS and k not in MEDIA_FIELDS and k not in LAB_FIELDS and not (k or '').startswith(METRIC_PREFIX):continue
        for cell in block.get('data',block.get('series',[])):
            if 'points' not in cell and cell['value']['kind']!='number':continue
            basis=cell['basis']
            for ref in basis.get('refs',basis.get('input_refs',[])):
                pair=(ref['evidence_id'],ref['version'])
                assert pair in listed
                e=data(client,'GET',path+'/evidence/'+pair[0]+'?version='+str(pair[1]),owner)
                assert k==e['metric_id'] and e['source']['locator'] and k in groups,(k,e['source'],groups)
                d=documents[e['source']['source_id']]
                if d['document_id'] not in snapshots:
                    raw=client.get(path+'/sources/'+d['document_id']+'/snapshot',headers={'X-Client-Session':owner})
                    assert raw.status_code==200 and hashlib.sha256(raw.content).hexdigest()==d['snapshot_sha256']
                    if d['platform_key']=='socpk':
                        original=load_bundle(raw.content,store)
                    else:
                        matched=store.sources[normalize_url(d['source_url'])]
                        assert d['snapshot_sha256']==matched[2]
                        original=[dict(url=d['source_url'],sha256=matched[2],source_capture=matched[3])]
                    snapshots[d['document_id']]=original
                expected='manufacturer_spec' if k in FIELDS else 'media_report'
                assert e['evidence_type']==expected
                val=e['value'];display=(dict(points=len(val['points']),x_unit=val['x_unit'],y_unit=val['y_unit'])
                                         if val['kind']=='series' else val)
                bucket=out['official' if k in FIELDS else 'chip' if k.startswith(METRIC_PREFIX) else 'sample']
                if k.startswith(METRIC_PREFIX):
                    terms={c['key']:c['value'].get('value') for c in e['conditions']}
                    assert terms['measurement_scope']=='芯片测试样机的主板功耗' and terms['sample_format']
                    assert e['value']['x_unit']=='W' and len(e['value']['points'])>=2
                bucket[k]=dict(source_value=display,published_value=cell.get('value',display),evidence_id=pair[0],version=pair[1],source=d['source_url'],
                               origin=d['origin'],snapshot_sha256=d['snapshot_sha256'])
    assert out['official'],(category,'empty official layer',out)
    assert expect_media is None or bool(out['sample'])==expect_media,(category,'unexpected published sample metrics',out)
    assert all(k in out['sample'] for k in out['review_metrics'])
    if expect_media:assert out['review_metrics']
    for key,layer in [('official_metrics','official'),('sample_metrics','sample')]:
        value=out['coverage'][key]
        assert value==(f"{len(out[layer])} 项有依据" if out[layer] else 'unavailable'),(value,layer,list(out[layer]))
    if out['chip']:
        assert out['coverage']['chip_metrics']==f"{len(out['chip'])} 项有依据"
        assert not set(out['chip']) & set(out['review_metrics'])
    out['source_receipts']=list(snapshots.values())
    out['transport_urls']=sorted(set(store.calls[start:]))
    return out


def load_bundle(raw,store):
    items=[]
    for item in json.loads(raw)['artifacts']:
        data,_,sha,timestamp=store.sources[normalize_url(item['url'])]
        assert item['snapshot_sha256']==sha and item['payload']==json.loads(data)
        items.append(dict(url=item['url'],sha256=sha,source_capture=timestamp))
    return items


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--work',type=Path,default=ROOT/'output/roadmap-023-resume')
    parser.add_argument('--android-fixtures',type=Path,help='Optional directory for public camera result and reviews HTTP envelopes.')
    parser.add_argument('--acquire-missing',action='store_true',help='Try public URLs only when local snapshot bytes are absent; reject any changed SHA.')
    args=parser.parse_args();work=args.work.resolve();work.mkdir(parents=True,exist_ok=True);store=Snapshots(work,args.acquire_missing)
    original=Settings.load()
    db=make_url(original.database_url).set(database='digital_selection_test')
    name='qa023_'+uuid4().hex
    settings=Settings(db.render_as_string(hide_password=False),original.redis_url,work/'service-store',name,
                      dispatch_seconds=1,retry_seconds=0)
    api=Backend(settings,SourceCollector(store));worker=Backend(settings,SourceCollector(store))
    assert api.repo.engine.url.database==worker.repo.engine.url.database=='digital_selection_test'
    api.repo.initialize()
    owner='guest_'+uuid4().hex;other='guest_'+uuid4().hex
    report={'run_started':datetime.now(timezone.utc).isoformat(),
            'method':'loopback HTTP / real worker, MySQL, Redis / receipt-verified publisher snapshot replay; not online search',
            'cases':[],'controls':{}}
    try:
        with loopback(api) as http:
            # No seed articles, historical inputs or guest history. Verify bounded publisher-directory cold search.
            report['cold_start']={}
            for cat in ('camera','tablet','laptop'):
                row=verify_case(http,worker,store,'guest_'+uuid4().hex,cat,[store.official[MODELS[cat]]])
                candidates=[a for a in row['attempts'] if a['status']=='found' and a['steps']]
                assert len(candidates)==1 and all(v['origin']=='media_discovery' for v in row['sample'].values()),(cat,row)
                for step in candidates[0]['steps']:
                    assert step['sha256']==store.sources[normalize_url(step['url'])][2]
                assert normalize_url(store.media[cat]) in row['transport_urls']
                report['cold_start'][cat]=row
                print('publisher directory',cat,len(row['sample']),flush=True)
            for category,model in MODELS.items():
                urls=[store.official[model]]
                if category in store.media:urls.append(store.media[category])
                row=verify_case(http,worker,store,owner,category,urls,
                                export_directory=args.android_fixtures if category=='camera' else None)
                report['cases'].append(row)
                print(category,len(row['official']),len(row['sample']),flush=True)
            # The same chip tested once on the publisher's board is not two whole-device tests.
            report['shared_chip_controls']={}
            for brand in ('oppo','vivo'):
                row=verify_case(http,worker,store,'guest_'+uuid4().hex,'phone',[store.official[brand]],expect_media=None)
                assert row['chip'],(brand,row['coverage'])
                report['shared_chip_controls'][brand]=row
                print('official chipset not whole-device',brand,len(row['chip']),len(row['sample']),flush=True)
            assert report['shared_chip_controls']['oppo']['chip'].keys()==report['shared_chip_controls']['vivo']['chip'].keys()
            for key,guest,expected,blocked in [('same_guest_refetch',owner,True,False),
                    ('different_guest_no_reuse',other,False,False),('unavailable_no_stale_fallback',owner,False,True)]:
                if blocked:store.blocked.add(normalize_url(store.media['watch']))
                row=verify_case(http,worker,store,guest,'watch',[store.official[MODELS['watch']]],expect_media=expected)
                attempts=[a for a in row['attempts'] if a['provider']=='guest_public_review_index']
                assert bool(attempts)==(guest==owner),(key,row['attempts'])
                if guest==owner:assert normalize_url(store.media['watch']) in row['transport_urls']
                report['controls'][key]=row
                print(key,len(row['sample']),flush=True)
            unrelated=http.get('/tasks/'+report['cases'][0]['task_id'],headers={'X-Client-Session':other})
            assert unrelated.status_code==404
            report['controls']['other_guest_task_denied']=404
        report['finished']=True
    finally:
        (work/'release-http-replay.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        for key in worker.redis.scan_iter(name+':*'):worker.redis.delete(key)
        worker.close();api.close()


if __name__=='__main__':main()
