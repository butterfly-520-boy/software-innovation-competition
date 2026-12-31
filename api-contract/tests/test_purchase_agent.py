"""Exercise the real job/analysis queues with isolated services and controlled provider responses."""
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from unittest.mock import patch

import pytest
from sqlalchemy import update

from dynamic_backend import schema as s
from dynamic_backend.agent_worker import run_once
from dynamic_backend.agent_model import AgentModel, ModelFailure
from dynamic_backend.contracts import AgentReport
from dynamic_backend.repository import utcnow
from dynamic_backend.worker import run_once as analyze
from test_agent import ScriptedModel, MODEL, latest
from test_dynamic_backend import system, create, finish, call

pytestmark = pytest.mark.skipif(os.environ.get("RUN_SERVICE_TESTS") != "1", reason="Requires project MySQL and Redis")


def start(system, goal, ready=True, limits=None, task=None):
    client, backend, _ = system
    if task is None:
        raw, _ = create(client)
        task = finish(client, backend, raw)
    path = "/tasks/" + task["task_id"] + "/agents"
    body = dict(mode="purchase", result_id=task["latest_result_id"], goal=goal, limits=limits or {})
    with patch.object(AgentModel, "status", return_value={**MODEL, "ready": ready}):
        response = call(client, "POST", path, body, "shopping-order")
        assert response.status_code == 201, response.text
        job = response.json()["data"]
        assert job["mode"] == "purchase" and not job["shopping"]
        assert call(client, "POST", path, body, "shopping-order").json()["data"]["job_id"] == job["job_id"]
        assert call(client, "POST", path, dict(body, goal="another"), "shopping-order").status_code == 409
    return task, job


def stale(backend):
    with backend.repo.engine.begin() as c:
        c.execute(update(s.document).values(collected_at=utcnow()-timedelta(minutes=15)))


def test_model_outage_allows_verified_budget_screen_without_refresh(system):
    client, backend, calls = system
    task, job = start(system, "预算不能超过2000元", ready=False)
    before = len(calls)
    assert run_once(backend, ScriptedModel([]))
    report = latest(system, task)
    AgentReport.model_validate(report)
    assert report["usage"]["model_calls"] == 0 and len(calls) == before
    decision = report["shopping"]
    assert decision["status"] == "no_match" and decision["rows"][0]["state"] == "excluded"
    assert decision["intent"]["budget"] == "2000.00" and "规则" in decision["follow_up"]
    assert decision["rows"][0]["facts"][0]["evidence_refs"]
    assert call(client, "GET", f'/tasks/{task["task_id"]}/agents/{job["job_id"]}',
                guest="guest_another_client_123456789").status_code == 404


def test_two_turn_purchase_api_preserves_intent_not_client_history(system):
    client, backend, _ = system
    task, first = start(system,"预算2000元",ready=False)
    assert run_once(backend,ScriptedModel([]))
    path = "/tasks/" + task["task_id"] + "/agents"
    body=dict(mode="purchase",result_id=task["latest_result_id"],goal="预算再加1000元",
              previous_job_id=first["job_id"],limits={})
    with patch.object(AgentModel,"status", return_value={**MODEL,"ready":False}):
        assert call(client,"POST",path,dict(body,previous_job_id="agent_unknown"),"bad-parent").status_code==422
        response=call(client,"POST",path,body,"follow-one")
        assert response.status_code==201,response.text
        assert response.json()["data"]["previous_job_id"] == first["job_id"]
        assert call(client,"POST",path,body,"follow-one").json()["data"]["job_id"] == response.json()["data"]["job_id"]
        assert run_once(backend,ScriptedModel([]))
        report=latest(system,task)
        assert report["shopping"]["intent"]["budget"]=="3000.00"
        assert "上一轮" in report["shopping"]["follow_up"]
        assert "previous_intent" not in report and "previous_outcome" not in report
        assert call(client,"POST",path,body,"superseded-parent").status_code==409


def test_scene_selection_cannot_change_the_budget(system):
    _, backend, _ = system
    task, _ = start(system, "预算3000元，出差经常找不到插座")
    assert run_once(backend, ScriptedModel([("infer_preferences", {"priorities":["battery"]})]))
    report = latest(system, task)
    assert report["usage"]["model_calls"] == 1
    assert report["state"] == "needs_input" and report["shopping"]["status"] == "insufficient"
    intent = report["shopping"]["intent"]
    assert intent["interpretation"] == "model_assisted" and intent["budget"] == "3000.00"
    assert intent["priorities"] == ["battery"] and report["shopping"]["gaps"][0]["field"] == "battery"


def test_invalid_semantic_response_does_not_inject_limits(system):
    _, backend, _ = system
    task, _ = start(system, "预算3000元，经常出差")
    model = ScriptedModel([("infer_preferences", {"priorities":["carry"], "budget":"1.00"})])
    run_once(backend, model)
    report = latest(system,task)
    assert report["shopping"]["intent"]["budget"] == "3000.00"
    assert report["shopping"]["intent"]["interpretation"] == "rules"
    assert any(e["status"] == "failed" for e in report["events"])
    assert report["usage"]["analysis_updates"] == 0


def test_agent_rechecks_stale_offer_and_recomputes_linked_decision(system):
    client, backend, calls = system
    task, _ = start(system, "预算3000元")
    stale(backend)
    before = len(calls)
    with ThreadPoolExecutor(max_workers=1) as pool:
        work = pool.submit(run_once,backend,ScriptedModel([("choose_evidence",{"route":"r1"})]))
        import time
        deadline = time.monotonic() + 25
        while not work.done() and time.monotonic() < deadline:
            analyze(backend)
            time.sleep(.06)
        if not work.done():
            call(client,"POST",f'/tasks/{task["task_id"]}/agents/{latest(system,task)["job_id"]}/cancel',{})
        assert work.result(timeout=5)
    report = latest(system,task)
    assert report["state"] == "completed", report
    assert report["usage"]["model_calls"] == 1 and report["usage"]["analysis_updates"] == 1
    assert report["usage"]["source_reads"] == 1 and len(calls)>before
    assert report["base_result_id"] != report["current_result_id"]
    decision = report["shopping"]
    assert decision["result_id"] == report["current_result_id"] and decision["status"] == "recommend"
    assert "从 1 项变为 0 项" in decision["follow_up"]
    result = call(client,"GET",f'/tasks/{task["task_id"]}/results/{decision["result_id"]}').json()["data"]
    assert result["run_id"] == report["expected_run_id"]
    for ref in decision["rows"][0]["facts"][0]["evidence_refs"]:
        assert ref in result["evidence_refs"]


@pytest.mark.parametrize("action", [
    ("choose_evidence", {"route":"invented"}),
    ("refresh_analysis", {}),
    ("choose_evidence", {"route":"r1", "url":"https://example.org"}),
    ModelFailure("offline"),
])
def test_only_returned_route_ids_can_authorize_refresh(system,action):
    _, backend, calls = system
    task, _ = start(system,"预算3000元")
    stale(backend)
    before = len(calls)
    run_once(backend,ScriptedModel([action]))
    report = latest(system,task)
    assert len(calls) == before and report["usage"]["analysis_updates"] == 0
    assert report["state"] == "needs_input" and report["shopping"]["gaps"][0]["field"] == "price"
    assert report["shopping"]["rows"][0]["facts"] == []
    assert any(e["status"] == "failed" for e in report["events"])


def test_no_source_budget_retains_actionable_gaps(system):
    _, backend, _ = system
    task, _ = start(system,"预算3000元",limits={"source_reads":0})
    stale(backend)
    run_once(backend,ScriptedModel([]))
    report = latest(system, task)
    assert report["state"] == "budget_exhausted"
    assert report["usage"]["source_reads"] == report["usage"]["model_calls"] == 0
    assert report["shopping"]["gaps"] and report["requests"]


@pytest.mark.parametrize("cancel", [False, True])
def test_cancel_or_repeated_analysis_invalidates_planned_read(system, cancel):
    client, backend, _ = system
    task, job = start(system,"预算3000元")
    stale(backend)
    def competing_action():
        path = f'/tasks/{task["task_id"]}'
        if cancel:
            call(client,"POST",path+f'/agents/{job["job_id"]}/cancel',{})
        else:
            call(client,"POST",path+"/runs",{"reason":"refresh"},"user-run",task["revision"])
        return "choose_evidence", {"route":"r1"}
    run_once(backend,ScriptedModel([competing_action]))
    report = latest(system,task)
    assert report["state"] == ("cancelled" if cancel else "superseded")
    assert report["shopping"] is None and report["usage"]["analysis_updates"] == 0


def test_task_refresh_in_final_commit_window_discards_the_advice(system):
    from dynamic_backend.agent_store import AgentStore
    client, backend, _ = system
    task, _ = start(system, "预算3000", ready=False)
    save = AgentStore.save
    def commit(store, report):
        if report.get("shopping"):
            response = call(client, "POST", f'/tasks/{task["task_id"]}/runs',
                            {"reason":"refresh"}, "last-second-refresh", task["revision"])
            assert response.status_code == 201
        return save(store, report)
    with patch.object(AgentStore, "save", commit):
        run_once(backend, ScriptedModel([]))
    report = latest(system, task)
    assert report["state"] == "superseded" and report["shopping"] is None


def test_media_missing_then_found_rebinds_references_without_claiming_superiority(system):
    from test_chinese_media_backend import configure, run
    from types import SimpleNamespace
    client, backend, _ = system
    hits = configure(backend)
    provider = backend.socpk
    backend.socpk = SimpleNamespace(discover=lambda *args, **kwargs: ([], []))
    task, first = run(client,backend,["https://item.jd.com/20001.html","https://item.jd.com/20002.html"])
    assert not any(b.get("metric_id") == "battery_runtime_socpk_5" for b in first["blocks"])
    backend.socpk = provider
    start(system,"优先续航",task=task)
    with ThreadPoolExecutor(max_workers=1) as pool:
        work = pool.submit(run_once,backend,ScriptedModel([("choose_evidence",{"route":"r1"})]))
        import time
        deadline = time.monotonic() + 25
        while not work.done() and time.monotonic() < deadline:
            analyze(backend)
            time.sleep(.06)
        if not work.done():
            call(client,"POST",f'/tasks/{task["task_id"]}/agents/{latest(system,task)["job_id"]}/cancel',{})
        assert work.result(timeout=5)
    report = latest(system,task)
    assert report["state"] == "needs_input", report
    assert report["current_result_id"] != first["result_id"]
    assert report["usage"]["analysis_updates"] == 1
    assert any(e["tool"] == "discover_media_tests" for e in report["events"])
    assert any("battery-life" in h for h in hits)
    decision = report["shopping"]
    assert decision["status"] == "insufficient"
    assert len(decision["rows"]) == 2 and all(r["state"] == "pending" for r in decision["rows"])
    assert all("样机参考" in r["facts"][0]["display"] for r in decision["rows"])
    assert all(g["field"] == "battery" for g in decision["gaps"])


def test_no_prefetch_if_ambiguous_or_empty_goal(system):
    client,backend,calls = system
    task,_ = start(system,"预算五六千，喜欢拍照")
    count = len(calls)
    run_once(backend,ScriptedModel([]))
    report = latest(system,task)
    assert report["shopping"]["status"] == "clarify" and report["requests"]
    assert report["usage"]["model_calls"] == 0 and len(calls) == count
    for more in ({}, {"goal":"  "}):
        body = dict(result_id=task["latest_result_id"], mode="purchase", **more)
        assert call(client,"POST", f'/tasks/{task["task_id"]}/agents',body,"empty-goal").status_code == 422
