"""Explicit opt-in diagnostic. Real local model + isolated MySQL/Redis, controlled public page responses."""
import json
import os
from pathlib import Path
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from test_dynamic_backend import system, call
from test_price_media import listing
from test_price_media_backend import NoOfficial, run
from test_purchase_agent import stale
from dynamic_backend.agent_model import AgentModel
from dynamic_backend.agent_worker import run_once
from dynamic_backend.sources import SourceCollector
from dynamic_backend.worker import run_once as analyze

pytestmark = pytest.mark.skipif(os.environ.get("RUN_SERVICE_TESTS") != "1", reason="Requires isolated services")


def test_local_model_and_real_queues(system):
    client, backend, _ = system
    model = AgentModel()
    assert model.location == "local_pc" and model.status()["ready"]
    seen = []
    def transport(url):
        sku = url.rsplit("/",1)[1].split(".")[0]
        assert sku in {"100001","100002"}
        seen.append(sku)
        ram, disk, price = (12,256,"2699.00") if sku=="100001" else (16,512,"4099.00")
        return listing({"price":price,"priceCurrency":"CNY"},name="小米 17",sku=sku,brand="小米",category="phone",
                       additionalProperty=[{"name":"ROM","value":disk,"unitText":"GB"},
                                           {"name":"RAM","value":ram,"unitText":"GB"}]),url
    backend.discovery = NoOfficial()
    backend.collector = SourceCollector(transport)
    task, first = run(client,backend,["https://item.jd.com/100001.html","https://item.jd.com/100002.html"])
    stale(backend)
    path = "/tasks/"+task["task_id"]
    goal = "预算三千，至少256GB，经常切换应用，担心后台重载"
    response = call(client,"POST", path+"/agents",dict(result_id=first["result_id"],goal=goal,mode="purchase"),
                    "local-controlled-diagnostic")
    assert response.status_code == 201
    job_id = response.json()["data"]["job_id"]
    with ThreadPoolExecutor(max_workers=1) as pool:
        work = pool.submit(run_once,backend,model)
        deadline = time.monotonic()+185
        while not work.done() and time.monotonic()<deadline:
            analyze(backend)
            time.sleep(.2)
        assert work.result(timeout=6)
    report = call(client,"GET",path+"/agents/"+job_id).json()["data"]
    out = ROOT.parent/"output/agent-decision"
    out.mkdir(parents=True,exist_ok=True)
    (out/"real-model-controlled-offers.json").write_text(json.dumps(dict(
        scope="Controlled product pages, live local model, real test queues. Not a live JD price or device test.",
        observed_fixture_skus=seen, job=report),ensure_ascii=False,indent=2),encoding="utf8")
    assert report["state"] == "completed", report["stop_reason"]
    decision = report["shopping"]
    assert decision["intent"]["priorities"] == ["ram"]
    assert decision["intent"]["interpretation"] == "model_assisted"
    assert decision["intent"]["budget"]=="3000.00" and decision["intent"]["min_storage_gb"] == 256
    assert report["usage"]["analysis_updates"] == 1 and report["usage"]["model_calls"] == 2
    assert report["current_result_id"] != first["result_id"]
    assert sorted(row["state"] for row in decision["rows"]) == ["eligible","excluded"]
    assert decision["status"]=="recommend"
    result = call(client,"GET",path+"/results/"+report["current_result_id"]).json()["data"]
    for row in decision["rows"]:
        assert {fact["field"] for fact in row["facts"]} == {"ram","storage","price"}
        for fact in row["facts"]:
            for ref in fact["evidence_refs"]:
                assert ref in result["evidence_refs"]
                link = path + "/evidence/" + ref["evidence_id"] + "?version=" + str(ref["version"])
                source = call(client, "GET", link)
                assert source.status_code == 200
                body = source.json()["data"]
                assert body["evidence_id"] == ref["evidence_id"] and body["version"] == ref["version"]
