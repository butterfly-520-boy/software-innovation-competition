"""Loopback HTTP verification using freshly acquired REAL sources, no phone required."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time

import httpx

import models as m
from real_api import LiveStore
from real_sources import CATALOG, now

ROOT = Path(__file__).resolve().parent
OUT = ROOT.parent/'output/real-source-integration'


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    original = LiveStore()
    directory = OUT/'http-data'
    seeded = LiveStore(directory)
    for p in CATALOG:
        snapshot = original.get('source', p.id)
        if snapshot is None:
            raise RuntimeError('Run ingest_real_sources.py first: '+p.id)
        seeded.put('source', p.id, snapshot)
        dest = directory/'snapshots'; dest.mkdir(exist_ok=True)
        shutil.copy2(original.directory/'snapshots'/(snapshot['sha256']+'.html'), dest/(snapshot['sha256']+'.html'))
    seeded.db.close(); original.db.close()
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0)); port = sock.getsockname()[1]
    environment = {**os.environ, 'PYTHONUTF8':'1', 'DIGITAL_SELECTION_DATA_DIR':str(directory)}
    commands = [sys.executable, '-m', 'uvicorn', 'pilot_server:app', '--host', '127.0.0.1', '--port', str(port)]
    rows = []
    session = 'http_verification_'+os.urandom(16).hex()

    def start(log):
        process = subprocess.Popen(commands, cwd=ROOT, env=environment, stdout=log, stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
        for _ in range(100):
            if process.poll() is not None: raise RuntimeError('Verification server exited')
            try:
                with httpx.Client(trust_env=False) as client:
                    if client.get(f'http://127.0.0.1:{port}/v1/live/capabilities').status_code==200: return process
            except httpx.TransportError: pass
            time.sleep(.05)
        process.terminate(); process.wait(timeout=5)
        raise RuntimeError('Verification server did not become ready')

    process = None
    try:
        with (OUT/'real-http.log').open('w', encoding='utf-8') as log:
            process = start(log)
            with httpx.Client(base_url=f'http://127.0.0.1:{port}/v1/live', trust_env=False, timeout=10,
                              headers={'X-Client-Session':session}) as client:
                def call(method, path, expected=200, **kwargs):
                    response = client.request(method, path, **kwargs)
                    assert response.status_code==expected, response.text
                    assert response.headers['X-Data-Mode']=='live'
                    assert response.json()['meta']['data_mode']=='live'
                    rows.append(dict(method=method,path=path,status=response.status_code,body=response.json()))
                    return response.json()['data'] if response.status_code<400 else response.json()
                cap=call('GET','/capabilities'); assert len(cap['categories'])==6
                found=call('GET','/products/search?q=iPhone%2016%20Pro%20Max')
                assert len(found['items'])==1
                call('GET','/products/apple_iphone16promax')
                body=dict(inputs=[dict(kind='link',entry='share',payload=dict(url='https://item.jd.com/123.html',shared_title='iPhone 16 Pro 与 iPhone 16 Pro Max'))])
                task=call('POST','/tasks',201,json=body,headers={'Idempotency-Key':'real-http-create'})
                def finish(task):
                    for _ in range(40):
                        run=call('GET','/runs/'+task['active_run']['run_id'])
                        if run['state']=='succeeded': break
                        assert run['state'] in ('queued','running'),run
                        time.sleep(.05)
                    else: raise RuntimeError('Analysis did not finish')
                    return call('GET',f'/tasks/{task["task_id"]}/results/{run["result_id"]}')
                r=finish(task); m.Result.model_validate(r)
                assert len(r['evidence_refs'])==6
                weights=next(b for b in r['blocks'] if b.get('metric_id')=='carry_weight')
                assert {d['value']['value'] for d in weights['data']}=={199.,227.}
                tid=task['task_id']; call('GET','/tasks/'+tid)
                ref=r['evidence_refs'][0]
                e=call('GET',f'/tasks/{tid}/evidence/{ref["evidence_id"]}?version=1'); m.Evidence.model_validate(e)
                patch={'constraints':{'budget':{'amount':'5000','currency':'CNY','basis':'total_purchase'}}}
                changed=call('PATCH','/tasks/'+tid,json=patch,headers={'Idempotency-Key':'real-http-patch','If-Task-Revision':'1'})
                r2=finish(changed); assert r2['task_revision']==2
                call('GET',f'/tasks/{tid}/results/{r["result_id"]}')
                process.terminate(); process.wait(timeout=8); process=None
                process=start(log)
                persisted=call('GET','/tasks/'+tid)
                assert persisted['latest_result_id']==r2['result_id']
                call('GET',f'/tasks/{tid}/evidence/{ref["evidence_id"]}?version=1')
                # Save a real envelope to exercise the Kotlin parser independently of UI.
                result_row=next(row for row in rows if row['path'].endswith(r['result_id']))
                (OUT/'real-result.json').write_text(json.dumps(result_row['body'],ensure_ascii=False,indent=2),encoding='utf-8')
    finally:
        if process is not None:
            process.terminate(); process.wait(timeout=8)
    report=dict(passed=True,checked_at=now(),request_count=len(rows),real_sources=7,evidence_count=6,
                network_acquisition_report='network-refresh-report.json',persisted_after_server_restart=True,
                device_tested=False,exchanges=rows)
    (OUT/'real-http-report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(f'PASS: {len(rows)} loopback HTTP requests; real source data; persistence after restart; no phone operations')


if __name__=='__main__':
    main()
