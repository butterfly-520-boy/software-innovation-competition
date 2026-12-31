"""Paired fixed cases: actual local Qwen vs rule-only, plus loopback API and public-source replay.

No hosted substitute, no purchase or personal records. Semantic and continuation panels
are author-defined acceptance targets, not a representative user study. HTTP workflows
use the publisher bytes and hash receipts verified in 0.23, real MySQL/Redis and workers.
"""
from contextlib import contextmanager
from datetime import datetime,timezone
from pathlib import Path
import argparse,json,sys,threading,time
from unittest.mock import patch
from uuid import uuid4

from sqlalchemy.engine import make_url

API=Path(__file__).resolve().parents[1];ROOT=API.parent;sys.path.insert(0,str(API))
from verify_multicategory_release import Snapshots, loopback, load, data, MODELS
from dynamic_backend.agent_model import AgentModel,ModelFailure
from dynamic_backend.agent_worker import run_once as do_agent
from dynamic_backend.agent_publication import checked_shopping
from dynamic_backend.purchase_intent import parse_intent,enrich_intent,has_semantic_hints
from dynamic_backend.purchase_followup import continue_intent
from dynamic_backend.config import Settings
from dynamic_backend.service import Backend
from dynamic_backend.sources import SourceCollector,normalize_url
from dynamic_backend.worker import run_once as do_analysis

LIMITS=("budget","min_storage_gb","min_ram_gb","max_weight_g")


def match(scene,intent):
    wanted=set(scene["must"]);actual=set(intent["priorities"])
    return wanted<=actual and not actual&set(scene["forbidden"]) and (
        bool(intent["clarifications"])==scene.get("clarify",False))


class MeasuredModel:
    def __init__(self,model):
        self.model=model;self.calls=[]
    def __getattr__(self,key):
        return getattr(self.model,key)
    def decide(self,messages,tools,timeout):
        start=time.monotonic();label=tools[0]["function"]["name"];record=dict(tool=label)
        try:
            out=self.model.decide(messages,tools,timeout)
            record.update(status="returned",usage=out[-1]);return out
        except ModelFailure:
            record.update(status="invalid_or_unavailable");raise
        finally:
            record["seconds"]=round(time.monotonic()-start,3);self.calls.append(record)


def semantic(model,spec,record):
    out=record["semantic"]=[]
    for scene in spec["scenes"]:
        start=len(model.calls);base=parse_intent(scene["goal"]);answer=base;error=None
        if not base["clarifications"] and has_semantic_hints(base,scene["goal"]):
            try:answer,_=enrich_intent(base,scene["goal"],model,65)
            except ModelFailure as exc:error=type(exc).__name__
        row=dict(case_id=scene["id"],criteria=scene,rule=base,assisted=answer,
                 rule_match=match(scene,base),assisted_match=match(scene,answer),
                 hard_conditions_unchanged=all(base[k]==answer[k] for k in LIMITS) and base["excluded"]==answer["excluded"],
                 actual_model_calls=model.calls[start:],error=error)
        assert row["hard_conditions_unchanged"]
        out.append(row);print("sem",scene["id"],row["rule_match"],row["assisted_match"],len(row["actual_model_calls"]),flush=True)
    prior=parse_intent(spec["prior"]);record["counterfactual_turns"]=[]
    for t in spec["turns"]:
        fresh=parse_intent(t["goal"]);continued,_=continue_intent(prior,t["goal"])
        expected=[t["budget"],t["storage"],t["clarify"]]
        snap=lambda i:[i["budget"],i["min_storage_gb"],bool(i["clarifications"])]
        record["counterfactual_turns"].append(dict(goal=t["goal"],expected=expected,
            standalone=snap(fresh),continued=snap(continued),match=snap(continued)==expected))
    record["semantic_summary"]=dict(total=len(out),rule_matches=sum(x["rule_match"] for x in out),
        assisted_matches=sum(x["assisted_match"] for x in out),actual_model_calls=sum(len(x["actual_model_calls"]) for x in out),
        unchanged_hard_conditions=sum(x["hard_conditions_unchanged"] for x in out),
        turn_matches=sum(x["match"] for x in record["counterfactual_turns"]),turn_total=len(spec["turns"]))


def finish_task(http,b,owner,urls):
    t=data(http,"POST","/tasks",owner,json={"inputs":[{"kind":"link","entry":"share","payload":{"url":u}} for u in urls]})
    path="/tasks/"+t["task_id"];end=time.monotonic()+45
    while time.monotonic()<end:
        t=data(http,"GET",path,owner)
        if t["active_run"]["state"]=="succeeded" and t["result_is_current"] and t["latest_result_id"]:return t
        if t["active_run"]["state"] not in {"running","queued","succeeded"}:raise RuntimeError(t["active_run"])
        time.sleep(.06)
    raise RuntimeError("analysis queue timeout")


def one_job(http,backend,model,task,owner,goal,*,assisted,parent=None,limits=None):
    path="/tasks/"+task["task_id"]
    body=dict(mode="purchase",result_id=task["latest_result_id"],goal=goal,
              limits=limits or {"model_calls":4,"tool_calls":5,"seconds":120,"source_reads":2})
    if parent:body["previous_job_id"]=parent
    ready=model.status()
    ready=dict(ready,ready=assisted and ready["ready"])
    start=len(model.calls);clock=time.monotonic()
    with patch.object(AgentModel,"status",return_value=ready):
        job=data(http,"POST",path+"/agents",owner,json=body)
    assert do_agent(backend,model)
    final=data(http,"GET",path+"/agents/"+job["job_id"],owner)
    current=data(http,"GET",path,owner)
    assert final["state"] in {"completed","needs_input","budget_exhausted"},(goal,final["state"],final["stop_reason"])
    assert final["shopping"] is not None,(goal,final["state"])
    decision=final["shopping"]
    result_path=path+"/results/"+final["current_result_id"]
    result=data(http,"GET",result_path,owner);audit=data(http,"GET",result_path+"/audit",owner)
    checked_shopping(dict(final,jd_quotes=[]),result,audit)
    # All evidence can be fetched by the current owner, and only current alternative refs are accepted.
    refs={(r["evidence_id"],r["version"]) for row in decision["rows"] for fact in row["facts"] for r in fact["evidence_refs"]}
    for eid,v in refs:
        value=data(http,"GET",f"{path}/evidence/{eid}?version={v}",owner)
        assert value["evidence_id"]==eid and value["version"]==v
    for d in [result, audit]:
        assert d["task_revision"]==current["revision"] and d["run_id"]==current["active_run"]["run_id"]
    assert len(model.calls[start:])==final["usage"]["model_calls"]
    assert all(final["usage"][k]<=final["limits"][k] for k in ("model_calls","tool_calls","source_reads"))
    return current,final,dict(case_goal=goal,mode="qwen" if assisted else "rules",job_state=final["state"],
        status=decision["status"],intent=decision["intent"],outcome=decision["summary"],
        facts=[dict(field=f["field"],display=f["display"],refs=f["evidence_refs"]) for row in decision["rows"] for f in row["facts"]],
        gaps=decision["gaps"],explanation_source=decision["explanation_source"],
        explanation_refs=decision["explanation_evidence_refs"],continuation=final["continuation"],
        events=[dict(tool=e["tool"],status=e["status"]) for e in final["events"]],usage=final["usage"],
        task_id=final["task_id"],result_id=final["current_result_id"],model_calls=model.calls[start:],seconds=round(time.monotonic()-clock,3))


def http_pairs(model,spec,record,work,android_fixtures=None):
    snapshots=Snapshots(ROOT/"output/roadmap-023-resume")
    orig=Settings.load();db=make_url(orig.database_url).set(database="digital_selection_test")
    namespace="qa024_"+uuid4().hex
    settings=Settings(db.render_as_string(hide_password=False),orig.redis_url,work/"service-store",namespace,
                      dispatch_seconds=1,retry_seconds=0)
    api,analysis,agent=[Backend(settings,SourceCollector(snapshots)) for _ in range(3)]
    assert api.repo.engine.url.database=="digital_selection_test";api.repo.initialize()
    stop=threading.Event();problems=[]
    def serve():
        try:
            while not stop.is_set():
                if not do_analysis(analysis):stop.wait(.10)
        except Exception as exc:problems.append(type(exc).__name__)
    thread=threading.Thread(target=serve,daemon=True);thread.start()
    record["http_pairs"]=[];record["http_controls"]={}
    try:
        with loopback(api) as http:
            for scene in spec["scenes"]:
                if "category" not in scene:continue
                category=scene["category"];urls=[snapshots.official[MODELS[category]]]
                if category in snapshots.media:urls.append(snapshots.media[category])
                pair=dict(case_id=scene["id"],category=category)
                for assisted in (False,True):
                    owner="guest_"+uuid4().hex
                    task=finish_task(http,analysis,owner,urls)
                    _,job,out=one_job(http,agent,model,task,owner,scene["goal"],assisted=assisted)
                    if android_fixtures and assisted and scene["id"]=="camera-explain-two-facts":
                        path=f"/tasks/{task['task_id']}"
                        for name,route in [('job',path+'/agents/'+job['job_id']),('result',path+'/results/'+job['current_result_id'])]:
                            raw=http.get(route,headers={"X-Client-Session":owner});raw.raise_for_status()
                            (android_fixtures/f"actual-professional-agent-{name}.json").write_bytes(raw.content)
                    out["target_match"]=match(scene,out["intent"]);pair[out["mode"]]=out
                    foreign=http.get(f"/tasks/{task['task_id']}/agents/{job['job_id']}",headers={"X-Client-Session":"guest_"+uuid4().hex})
                    assert foreign.status_code==404
                r,q=pair["rules"],pair["qwen"]
                pair["hard_conditions_unchanged"]=all(r["intent"][k]==q["intent"][k] for k in LIMITS)
                assert pair["hard_conditions_unchanged"]
                record["http_pairs"].append(pair)
                print("http",category,r["status"],q["status"],len(q["model_calls"]),flush=True)
            # Persistent server-bound multi-turn case; ambiguous mixed change must retain last committed budget.
            owner="guest_"+uuid4().hex
            task=finish_task(http,analysis,owner,[snapshots.official[MODELS["phone"]]])
            task,first,_=one_job(http,agent,model,task,owner,"预算2000元，至少256GB存储，优先续航",assisted=False)
            task,ambiguous,opaque=one_job(http,agent,model,task,owner,"预算增加500元，预算不限",
                                        assisted=False,parent=first["job_id"])
            assert opaque["status"]=="clarify" and opaque["intent"]["budget"]=="2000.00" and opaque["continuation"]["clarification_pending"]
            task,confirmed,corrected=one_job(http,agent,model,task,owner,"预算改为2500元，其他不变",
                                          assisted=False,parent=ambiguous["job_id"])
            assert corrected["intent"]["budget"]=="2500.00" and corrected["intent"]["min_storage_gb"]==256
            record["http_controls"]["atomic_clarification"]=[opaque,corrected]
            # Fresh owner, official watch specifications but no recorded article. No model may invent lab time.
            owner="guest_"+uuid4().hex;snapshots.blocked.add(normalize_url(snapshots.media["watch"]))
            task=finish_task(http,analysis,owner,[snapshots.official[MODELS["watch"]],snapshots.media["watch"]])
            _,_,absent=one_job(http,agent,model,task,owner,"优先充电速度",assisted=True)
            assert absent["status"]!="recommend"
            # A manufacturer charge specification, if available, may only be labeled as a reference.
            assert not any(f["field"]=="charging" and "独立实测" in f["display"] for f in absent["facts"])
            record["http_controls"]["source_unavailable"]=absent
            print("http controls complete",flush=True)
        assert not problems,problems
    finally:
        stop.set();thread.join(6)
        for k in api.redis.scan_iter(namespace+":*"):api.redis.delete(k)
        for b in (api,analysis,agent):b.close()


def main():
    p=argparse.ArgumentParser();p.add_argument("output",type=Path);p.add_argument("--mode",choices=["all","semantic","http"],default="all")
    p.add_argument("--android-fixtures",type=Path,help="Optional test resource directory for public source camera result and agent envelopes.")
    args=p.parse_args();out=args.output.resolve()
    if out.exists():raise SystemExit("Choose a new output file.")
    out.parent.mkdir(parents=True,exist_ok=True)
    model=MeasuredModel(AgentModel())
    if model.location!="local_pc" or not model.status()["ready"]:raise SystemExit("Installed local Qwen must be ready; no fallback model.")
    spec=load(Path(__file__).with_name("agent_depth_cases_024.json"))
    record={"started_at":datetime.now(timezone.utc).isoformat(),"scope":spec["scope"],"model":model.status(),"finished":False}
    try:
        if args.mode in {"all","semantic"}:semantic(model,spec,record)
        if args.mode in {"all","http"}:http_pairs(model,spec,record,out.parent,args.android_fixtures)
        record["finished"]=True
    finally:
        out.write_text(json.dumps(record,ensure_ascii=False,indent=2),encoding="utf8")
    print(record.get("semantic_summary",{}))


if __name__=="__main__":main()
