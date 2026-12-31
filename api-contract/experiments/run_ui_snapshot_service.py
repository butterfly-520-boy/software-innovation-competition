"""Temporary loopback backend for emulator UI journeys using only verified public snapshots.

Actual MySQL/Redis and normal analysis/Agent workers, model explicitly unavailable.
Do not run concurrently with tests which clear digital_selection_test. No external user
accounts, no purchases or private device data; unknown source URLs return unavailable.
"""
import argparse
import json,hashlib
from pathlib import Path
from threading import Event,Thread
from unittest.mock import patch
from uuid import uuid4
import sys
import traceback

import uvicorn
from sqlalchemy.engine import make_url

API=Path(__file__).resolve().parents[1];ROOT=API.parent;sys.path.insert(0,str(API))
from verify_multicategory_release import Snapshots
from application import create_app
from dynamic_backend.agent_model import AgentModel
from dynamic_backend.agent_worker import run_once as agent_once
from dynamic_backend.config import Settings
from dynamic_backend.service import Backend
from dynamic_backend.sources import SourceCollector
from dynamic_backend.worker import run_once as analysis_once


def main():
    p=argparse.ArgumentParser();p.add_argument("--port",type=int,default=18765)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--close-connections",action="store_true",help="0.25 ADB tunnel control only; default keeps Uvicorn's usual keep-alive")
    a=p.parse_args()
    assert 1024<=a.port<=65535
    store=Snapshots(ROOT/"output/roadmap-023-resume")
    catalogue=ROOT/"output/roadmap-025-resume/catalog-public"
    manifest=catalogue/"manifest.json"
    if manifest.is_file():
        from dynamic_backend.sources import normalize_url
        receipts=json.loads(manifest.read_text("utf-8-sig"))
        for row in receipts["records"]:
            if row["status"]!="parsed":continue
            raw=(catalogue/row["file"]).read_bytes()
            assert hashlib.sha256(raw).hexdigest()==row["sha256"]
            store.sources[normalize_url(row["url"])]=(raw,row["final_url"],row["sha256"],receipts["captured_at"])
    orig=Settings.load();db=make_url(orig.database_url).set(database="digital_selection_test")
    settings=Settings(db.render_as_string(hide_password=False),orig.redis_url,a.out.resolve(),
                      "qa025_"+uuid4().hex,dispatch_seconds=1,retry_seconds=0)
    backends=[Backend(settings,SourceCollector(store)) for _ in range(3)]
    api,analysis,agent=backends
    assert api.repo.engine.url.database=="digital_selection_test"
    api.repo.initialize();stop=Event()
    def loop(backend,worker):
        try:
            while not stop.is_set():
                if not worker(backend):stop.wait(.1)
        except Exception:traceback.print_exc()
    workers=[Thread(target=loop,args=(analysis,analysis_once),daemon=True),
             Thread(target=loop,args=(agent,agent_once),daemon=True)]
    with patch.object(AgentModel,"status",return_value=dict(ready=False,provider="ollama",
            model="isolated-emulator-rule-fallback",inference_location="local_pc")):
        for w in workers:w.start()
        try:
            # Default exactly the ordinary Uvicorn connection policy. The explicit
            # 0.25 control can isolate Windows ADB reverse idle socket failures.
            connection_policy=({"timeout_keep_alive":0,"headers":[("connection","close")]} if a.close_connections else {})
            uvicorn.run(create_app(backend=api,include_demo=False),host="127.0.0.1",port=a.port,
                        access_log=True,log_level="info",**connection_policy)
        finally:
            stop.set()
            for w in workers:w.join(timeout=3)
            for key in api.redis.scan_iter(settings.namespace+":*"):api.redis.delete(key)
            for b in backends:b.close()

if __name__=="__main__":main()
