"""Actual HTTP + separate worker + MySQL/Redis verification, with user-supplied URLs."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import uuid

import httpx
from sqlalchemy import select,func

import models as m
from dynamic_backend.service import Backend
from dynamic_backend import schema as s
from dynamic_backend.repository import stamp,utcnow

ROOT=Path(__file__).resolve().parent
OUT=ROOT.parent/'output/dynamic-backend'


def main():
    global OUT
    parser=argparse.ArgumentParser(); parser.add_argument('--url',action='append',required=True); parser.add_argument('--allow-metadata-only',action='store_true'); parser.add_argument('--output-dir',type=Path);parser.add_argument('--expect-associations',type=int);parser.add_argument('--expect-prices',type=int);parser.add_argument('--expect-review-measurements',type=int);parser.add_argument('--expect-videos',type=int);parser.add_argument('--expect-curves',type=int);args=parser.parse_args()
    if args.output_dir:OUT=args.output_dir.resolve()
    report_prefix='retailer-' if args.allow_metadata_only else ''
    OUT.mkdir(parents=True,exist_ok=True)
    with socket.socket() as sock: sock.bind(('127.0.0.1',0)); port=sock.getsockname()[1]
    env={**os.environ,'PYTHONUTF8':'1'}
    creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0
    owner='verification_'+uuid.uuid4().hex
    rows=[]; processes=[]
    with (OUT/(report_prefix+'http-api.log')).open('w',encoding='utf-8') as api_log,(OUT/(report_prefix+'http-worker.log')).open('w',encoding='utf-8') as worker_log:
        def start_api():
            p=subprocess.Popen([sys.executable,'-m','uvicorn','server:app','--host','127.0.0.1','--port',str(port)],cwd=ROOT,env=env,stdout=api_log,stderr=subprocess.STDOUT,creationflags=creationflags)
            processes.append(p)
            for _ in range(100):
                if p.poll() is not None: raise RuntimeError('API exited; inspect http-api.log')
                try:
                    with httpx.Client(trust_env=False,timeout=2) as c:
                        if c.get(f'http://127.0.0.1:{port}/v1/live/health').status_code==200: return p
                except httpx.TransportError: pass
                time.sleep(.1)
            raise RuntimeError('API readiness check failed')
        try:
            api=start_api()
            worker=subprocess.Popen([sys.executable,'-m','dynamic_backend.worker'],cwd=ROOT,env=env,stdout=worker_log,stderr=subprocess.STDOUT,creationflags=creationflags)
            processes.append(worker)
            with httpx.Client(base_url=f'http://127.0.0.1:{port}/v1/live',trust_env=False,timeout=10,headers={'X-Client-Session':owner}) as client:
                def call(method,path,expected=200,**kwargs):
                    response=client.request(method,path,**kwargs)
                    assert response.status_code==expected,response.text
                    assert response.headers['X-Data-Mode']=='live'
                    body=response.json(); assert body['meta']['data_mode']=='live'
                    rows.append(dict(method=method,path=path,status=response.status_code,body=body))
                    return body['data']
                def finish(task):
                    deadline=time.monotonic()+120
                    while time.monotonic()<deadline:
                        current=call('GET','/tasks/'+task['task_id'])
                        if current['active_run']['state'] not in ('queued','running'): return current
                        if worker.poll() is not None: raise RuntimeError('Worker exited; inspect http-worker.log')
                        time.sleep(.25)
                    raise RuntimeError('Worker did not finish within 120 seconds')
                cap=call('GET','/capabilities'); assert cap['catalogue']=='dynamic_inputs'
                call('GET','/health')
                body={'inputs':[dict(kind='link',entry='share',payload=dict(url=url)) for url in args.url]}
                task=call('POST','/tasks',201,json=body,headers={'Idempotency-Key':'create'})
                assert call('POST','/tasks',201,json=body,headers={'Idempotency-Key':'create'})['task_id']==task['task_id']
                done=finish(task); assert done['active_run']['state']=='succeeded',done
                result=call('GET',f'/tasks/{task["task_id"]}/results/{done["latest_result_id"]}')
                m.Result.model_validate(result)
                audit=call('GET',f'/tasks/{task["task_id"]}/results/{result["result_id"]}/audit')
                assert audit['result_id']==result['result_id'] and audit['run_id']==result['run_id']
                from dynamic_backend.comparison import RULES_VERSION
                assert result['rules_version']==RULES_VERSION,'A stale worker processed this task; restart API and all workers together'
                if not args.allow_metadata_only: assert result['evidence_refs']
                associations=call('GET',f'/tasks/{task["task_id"]}/associations')
                discoveries=call('GET',f'/tasks/{task["task_id"]}/discovery')
                prices=call('GET',f'/tasks/{task["task_id"]}/prices')
                reviews=call('GET',f'/tasks/{task["task_id"]}/reviews')
                videos=call('GET',f'/tasks/{task["task_id"]}/videos')
                if args.expect_videos is not None:assert len(videos['videos'])>=args.expect_videos,videos
                if args.expect_curves is not None:
                    curves=[b for b in result['blocks'] if b['type']=='series_chart'];assert len(curves)>=args.expect_curves,result
                    durations={pid:m['evidence']['value']['value'] for m in reviews['measurements'] if m['evidence']['metric_id']=='charging_duration_full' for pid in m['target_product_ids']}
                    for curve in curves:
                        for series in curve['series']:
                            alt=next(a for a in result['alternatives'] if a['alternative_id']==series['alternative_id'])
                            duration=durations.get(alt['items'][0]['product_id'])
                            if curve.get('metric_id')=='charging_input_energy' and duration is not None:
                                assert curve['x_axis']['unit']=='min' and abs(series['points'][-1]['x']-duration)<max(1,duration*.02),'Charging time axis disagrees with reported full duration'
                if args.expect_prices is not None:
                    assert len(prices['quotes'])>=args.expect_prices,prices
                    assert all(not q['checkout_verified'] and q['snapshot_sha256'] and q['evidence_refs'] for q in prices['quotes']),prices
                if args.expect_review_measurements is not None:
                    assert len(reviews['measurements'])>=args.expect_review_measurements,reviews
                    assert all(x['target_product_ids'] and x['evidence']['source']['url'] for x in reviews['measurements']),reviews
                if args.expect_associations is not None:
                    assert len([a for a in associations if a['decision'] in ('model_reference','exact_variant')])==args.expect_associations,associations
                    assert len(result['alternatives'])==args.expect_associations
                call('GET','/runs/'+done['active_run']['run_id'])
                sources=call('GET',f'/tasks/{task["task_id"]}/sources')
                for doc in sources:
                    if doc['snapshot_sha256']:
                        response=client.get(f'/tasks/{task["task_id"]}/sources/{doc["document_id"]}/snapshot')
                        assert response.status_code==200
                        assert hashlib.sha256(response.content).hexdigest()==doc['snapshot_sha256']
                for ref in result['evidence_refs']:
                    call('GET',f'/tasks/{task["task_id"]}/evidence/{ref["evidence_id"]}?version={ref["version"]}')
                for alt in result['alternatives']:
                    pid=alt['items'][0]['product_id']; product=call('GET','/products/'+pid)
                    assert product['identity_status'] in ('source_extracted','metadata_only')
                call('GET','/products/search',params={'q':result['alternatives'][0]['label']})
                patch={'constraints':{'budget':{'amount':'8000','currency':'CNY','basis':'total_purchase'}}}
                changed=call('PATCH','/tasks/'+task['task_id'],json=patch,headers={'Idempotency-Key':'budget','If-Task-Revision':'1'})
                updated=finish(changed); assert updated['revision']==2
                call('GET',f'/tasks/{task["task_id"]}/results/{done["latest_result_id"]}')
                denied=client.get('/tasks/'+task['task_id'],headers={'X-Client-Session':'other_guest_'+uuid.uuid4().hex})
                assert denied.status_code==404
                api.terminate(); api.wait(timeout=8); api=start_api()
                persisted=call('GET','/tasks/'+task['task_id'])
                assert persisted['latest_result_id']==updated['latest_result_id']
                call('GET','/tasks')
                storage=Backend()
                try:
                    with storage.repo.engine.connect() as c:
                        evidence_rows=c.execute(select(func.count()).select_from(s.evidence)).scalar()
                    ttl=[storage.redis.ttl(k) for k in storage.redis.scan_iter(storage.settings.namespace+':source:*')]
                    assert any(t>0 for t in ttl)
                finally: storage.close()
                report=dict(passed=True,checked_at=stamp(utcnow()),request_count=len(rows),input_urls=args.url,source_count=len(sources),evidence_in_first_result=len(result['evidence_refs']),
                    mysql_evidence_rows=evidence_rows,redis_cache_ttls=ttl,separate_worker=True,persisted_after_api_restart=True,device_tested=False,associations=associations,discovery=discoveries,prices=prices,reviews=reviews,videos=videos,exchanges=rows)
                report['evidence_audit']=audit
                (OUT/'actual-audit.json').write_text(json.dumps(dict(data=audit,meta=dict(data_mode='live',request_id='audit_verification')),ensure_ascii=False,indent=2),encoding='utf-8')
                (OUT/(report_prefix+'http-verification.json')).write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
                (OUT/(report_prefix+'actual-result.json')).write_text(json.dumps(dict(data=result,meta=dict(data_mode='live',request_id='request_verification')),ensure_ascii=False,indent=2),encoding='utf-8')
                print(f'PASS: {len(rows)} HTTP requests; {len(sources)} dynamic sources; {len(result["evidence_refs"])} evidence fields; separate worker; MySQL/Redis and API restart verified')
        except Exception as exc:
            (OUT/(report_prefix+'http-failure.json')).write_text(json.dumps(dict(passed=False,error_type=type(exc).__name__,exchanges=rows),ensure_ascii=False,indent=2),encoding='utf-8')
            raise
        finally:
            for p in processes:
                if p.poll() is None: p.terminate(); p.wait(timeout=10)


if __name__=='__main__': main()
