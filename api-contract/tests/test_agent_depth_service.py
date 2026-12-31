"""Publication, continuation and guest barriers exercised through real SQL/queue/API."""
from datetime import datetime,timedelta,timezone
import os
from unittest.mock import patch
from uuid import uuid4

import pytest
from sqlalchemy import update

from dynamic_backend import schema as s
from dynamic_backend.agent_model import AgentModel
from dynamic_backend.agent_store import AgentStore
from dynamic_backend.agent_worker import run_once
from dynamic_backend.common import utcnow
from dynamic_backend.sources import SourceCollector
from test_agent import MODEL,ScriptedModel,latest
from test_dynamic_backend import system,call,finish,GUEST
from test_price_media import listing
from test_price_media_backend import NoOfficial, run

pytestmark=pytest.mark.skipif(os.getenv("RUN_SERVICE_TESTS")!="1",reason="Requires isolated project MySQL/Redis")


def start_turn(client,task,goal,parent=None,quote=None,owner=GUEST):
    body=dict(mode="purchase",result_id=task["latest_result_id"],goal=goal)
    if parent:body["previous_job_id"]=parent
    if quote:body["jd_quotes"]=[quote]
    with patch.object(AgentModel,"status",return_value={**MODEL,"ready":False}):
        return call(client,"POST",f"/tasks/{task['task_id']}/agents",body,uuid4().hex,guest=owner)


def test_confirmed_guest_page_price_is_not_continuation_history(system):
    client,b,_=system
    def retailer(url):
        return listing({"price":"2399.00","priceCurrency":"CNY"},name="小米 17 12GB+256GB",
                       category="phone",sku="100024",brand="小米"),url
    b.collector=SourceCollector(retailer);b.discovery=NoOfficial()
    task,result=run(client,b,["https://item.jd.com/100024.html"])
    a,=result["alternatives"];p,=a["items"]
    q=dict(alternative_id=a["alternative_id"],product_id=p["product_id"],variant_id=p.get("variant_id"),
           amount="1999.00",kind="页面标价",storage_gb=256,ram_gb=12,
           observed_at=datetime.now(timezone.utc).isoformat(),confirmed=True)
    first=start_turn(client,task,"预算2000元，至少256GB存储",quote=q)
    assert first.status_code==201,first.text
    run_once(b,ScriptedModel([]));old=latest(system,task)
    assert old["shopping"]["rows"][0]["jd_quote"]["amount"]=="1999.00"
    second=start_turn(client,task,"预算再加150元",old["job_id"])
    assert second.status_code==201,second.text
    run_once(b,ScriptedModel([]));new=latest(system,task)
    assert new["shopping"]["intent"]["budget"]=="2150.00"
    assert new["shopping"]["intent"]["min_storage_gb"]==256
    assert new["shopping"]["rows"][0]["jd_quote"] is None
    assert new["shopping"]["status"]=="no_match" # current public price 2399, not previously confirmed 1999
    turn=new["continuation"]
    assert turn["previous_job_id"]==old["job_id"] and turn["current_result_id"]==task["latest_result_id"]
    assert turn["previous_status"]==old["shopping"]["status"] and turn["current_status"]=="no_match"
    assert turn["changes"]==[{"field":"budget","before":"2000.00","after":"2150.00"}]
    assert not turn["clarification_pending"]


def _pair(system):
    client,b,_=system
    links=["https://item.jd.com/10000001.html","https://item.jd.com/10000002.html"]
    response=call(client,"POST","/tasks",{"inputs":[dict(kind="link",entry="share",payload={"url":u}) for u in links]},uuid4().hex)
    assert response.status_code==201,response.text
    task=finish(client,b,response.json()["data"])
    res=call(client,"GET",f"/tasks/{task['task_id']}/results/{task['latest_result_id']}").json()["data"]
    return task,res


def _fake_decision(report,result):
    def row(alt):
        return dict(alternative_id=alt["alternative_id"],label=alt["label"],state="eligible",reasons=[],facts=[])
    return dict(result_id=result["result_id"],intent=dict(budget=None,min_storage_gb=None,min_ram_gb=None,
                max_weight_g=None,priorities=["carry"],excluded=[],clarifications=[],interpretation="rules"),
                status="tradeoff",summary="仅受控负例",tradeoff="",rows=[row(a) for a in result["alternatives"]],
                gaps=[],follow_up="")


@pytest.mark.parametrize("attack",["wrong_candidate","foreign_reference","expired_worker"])
def test_store_rejects_unbound_or_expired_publish(system,attack):
    client,b,_=system;task,result=_pair(system)
    job=start_turn(client,task,"优先轻便");assert job.status_code==201
    store=AgentStore(b.repo);report=store.claim()
    decision=_fake_decision(report,result)
    report.update(state="completed",shopping=decision)
    metric=next(block for block in result["blocks"] if block.get("metric_id")=="carry_weight")
    if attack in {"wrong_candidate","foreign_reference"}:
        first,second=decision["rows"]
        cell=next(c for c in metric["data"] if c["alternative_id"]==second["alternative_id"])
        wrong=cell["basis"]["refs"][0]
        first["facts"]=[dict(field="carry",display="521 g",evidence_refs=[
            wrong if attack=="wrong_candidate" else {"evidence_id":"outside_snapshot","version":1}])]
    else:
        with b.repo.engine.begin() as c:
            c.execute(update(s.agent_job).where(s.agent_job.c.job_id==report["job_id"]).values(
                lease_until=utcnow()-timedelta(seconds=1)))
        assert not store.heartbeat(report["job_id"])
    store.save(report)
    final=latest(system,task)
    assert final["state"]=="failed" and final["shopping"] is None and final["continuation"] is None


def test_unconfirmed_parent_cannot_cross_task_even_for_same_guest(system):
    client,b,_=system;task,_=_pair(system)
    first=start_turn(client,task,"预算2000元")
    assert first.status_code==201
    run_once(b,ScriptedModel([]))
    second,_=_pair(system)
    assert start_turn(client,second,"预算再加500元",first.json()["data"]["job_id"]).status_code==422
    assert start_turn(client,task,"预算再加500元",first.json()["data"]["job_id"],
                      owner="guest_"+uuid4().hex).status_code==404
    response=call(client,"POST",f"/tasks/{task['task_id']}/agents",
                  dict(mode="purchase",goal="继续",result_id=task["latest_result_id"],
                       previous_job_id=first.json()["data"]["job_id"],previous_intent={"budget":"999.99"}),
                  uuid4().hex)
    assert response.status_code==422


@pytest.mark.parametrize("third_unavailable",[False,True])
def test_agent_selected_third_candidate_is_checked_within_read_limit(system,third_unavailable):
    from concurrent.futures import ThreadPoolExecutor
    from time import monotonic,sleep
    from dynamic_backend.discovery import Discovery
    from dynamic_backend.sources import SourceFailure
    from dynamic_backend.worker import run_once as analyze
    from test_price_media import article
    client,b,_=system
    models=("4","5","6");urls=[f"https://item.jd.com/2400000{x}.html" for x in models]
    media={x:f"https://www.soundguys.com/sony-wh-1000xm{x}-review-123/" for x in models}
    visited=[];available=False
    class Catalogue:
        def discover(self,identity,force=False):
            model=identity.model_key[-1]
            visited.append((model,force))
            return Discovery("found" if available else "not_found","controlled catalogue",identity.model_key,
                             candidates=[media[model]] if available else [])
    def transport(url):
        if url in urls:
            x=urls.index(url)
            model=models[x]
            return listing({"price":"2300.00","priceCurrency":"CNY"},name="Sony WH-1000XM"+model,
                           sku="sku"+model,category="headphones",brand="Sony"),url
        model=next((x for x,v in media.items() if v==url),None)
        if model=="6" and third_unavailable:raise SourceFailure("unavailable","fixture source out")
        if model:return article(hours=15,brand="Sony WH-1000XM"+model),url
        raise SourceFailure("unavailable","not in controlled fixture")
    b.collector=SourceCollector(transport);b.discovery=NoOfficial();b.media_discovery=Catalogue()
    task,original=run(client,b,urls)
    assert len(original["alternatives"])==3
    third=original["alternatives"][2]["items"][0]["product_id"]
    assert "XM6" in original["alternatives"][2]["label"]
    available=True;visited.clear()
    with patch.object(AgentModel,"status",return_value=MODEL):
        started=call(client,"POST",f"/tasks/{task['task_id']}/agents",dict(mode="purchase",goal="优先续航",
                      result_id=original["result_id"],limits=dict(model_calls=2,source_reads=1,tool_calls=3,seconds=25)),uuid4().hex)
    assert started.status_code==201,started.text
    with ThreadPoolExecutor(max_workers=1) as pool:
        work=pool.submit(run_once,b,ScriptedModel([("choose_evidence",{"route":"r3"})]))
        deadline=monotonic()+25
        while not work.done() and monotonic()<deadline:
            analyze(b);sleep(.06)
        assert work.result(timeout=5)
    final=latest(system,task);assert final["shopping"] is not None,final
    assert final["usage"]["analysis_updates"]==1 and final["usage"]["source_reads"]==1
    assert visited[0]==("6",False)
    assert [v[0] for v in visited if v[1]][0]=="6"
    assert len([v for v in visited if v[1]])<=2
    path=f"/tasks/{task['task_id']}"
    updated=call(client,"GET",path).json()["data"]
    assert len(updated["inputs"])==3 and "_agent_source_priority" not in updated["constraints"]
    reviews=call(client,"GET",path+"/reviews").json()["data"]["measurements"]
    assert any(third in row["target_product_ids"] for row in reviews)==(not third_unavailable)
    assert final["shopping"]["status"]!="recommend"  # incomplete cohort; not a ranking
    result=call(client,"GET",path+"/results/"+final["current_result_id"]).json()["data"]
    assert len(result["alternatives"])==3 and result["result_id"]!=original["result_id"]
    assert final["shopping"]["result_id"]==result["result_id"]



def test_structured_multi_turn_clarification_does_not_commit_proposal(system):
    client,b,_=system;task,_=_pair(system)
    first=start_turn(client,task,"预算2000元，至少256GB存储")
    assert first.status_code==201
    run_once(b,ScriptedModel([]));parent=latest(system,task)
    ambiguous=start_turn(client,task,"预算再加500元，预算不限",parent["job_id"])
    assert ambiguous.status_code==201
    run_once(b,ScriptedModel([]));pending=latest(system,task)
    assert pending["shopping"]["status"]=="clarify" and pending["shopping"]["intent"]["budget"]=="2000.00"
    assert pending["continuation"]["clarification_pending"] and not pending["continuation"]["changes"]
    clarified=start_turn(client,task,"预算改为2500元，其他不变",pending["job_id"])
    assert clarified.status_code==201
    run_once(b,ScriptedModel([]));done=latest(system,task)
    assert done["shopping"]["intent"]["budget"]=="2500.00"
    assert done["shopping"]["intent"]["min_storage_gb"]==256
    assert not done["shopping"]["intent"]["clarifications"] and not done["continuation"]["clarification_pending"]


def test_selected_explanation_only_emphasizes_current_facts(system):
    client,b,_=system;task,_=_pair(system)
    baseline=start_turn(client,task,"预算3000元，优先轻便")
    assert baseline.status_code==201
    run_once(b,ScriptedModel([]));rules=latest(system,task)["shopping"]
    with patch.object(AgentModel,"status",return_value=MODEL):
        response=call(client,"POST",f"/tasks/{task['task_id']}/agents",
            dict(mode="purchase",result_id=task["latest_result_id"],goal="预算3000元，优先轻便"),uuid4().hex)
    assert response.status_code==201
    run_once(b,ScriptedModel([("choose_explanation",{"reason":"e1"})]))
    out=latest(system,task);assert out["state"] in {"completed","needs_input"} and out["shopping"]
    decision=out["shopping"]
    assert decision["explanation_source"]=="model_selected" and decision["explanation_evidence_refs"]
    assert rules["status"]==decision["status"] and rules["rows"]==decision["rows"]
    assert set((r["evidence_id"],r["version"]) for r in decision["explanation_evidence_refs"]) <= {
        (r["evidence_id"],r["version"]) for row in decision["rows"] for fact in row["facts"] for r in fact["evidence_refs"]}


@pytest.mark.parametrize("ready,bad_model",[ (False,False),(True,True) ])
def test_unresolved_concrete_scene_never_recommends_budget_only(system,ready,bad_model):
    from dynamic_backend.agent_model import ModelFailure
    client,b,_=system;task,_=_pair(system)
    with patch.object(AgentModel,"status",return_value={**MODEL,"ready":ready}):
        response=call(client,"POST",f"/tasks/{task['task_id']}/agents",
                dict(mode="purchase",result_id=task["latest_result_id"],goal="预算3000元，出差经常找不到插座"),uuid4().hex)
    assert response.status_code==201
    run_once(b,ScriptedModel([ModelFailure("offline")] if bad_model else []))
    report=latest(system,task)
    assert report["shopping"]["status"]=="clarify"
    assert report["shopping"]["intent"]["budget"]=="3000.00"
    assert report["shopping"]["intent"]["clarifications"]
    assert report["usage"]["source_reads"]==0 and report["usage"]["analysis_updates"]==0
