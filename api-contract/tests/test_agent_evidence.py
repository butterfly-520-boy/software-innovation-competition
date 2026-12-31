"""Controlled, read-only fixtures for the 0.24 agent planning and grounded explanation."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
import json

import pytest

from dynamic_backend.agent_evidence import (discover_media, current_offer, explanation_options, explanation_text,
    select_explanation, viable_routes, supports_media)
from dynamic_backend.agent_model import ModelFailure
from dynamic_backend.discovery import Discovery
from dynamic_backend.identification import identify
from dynamic_backend.purchase_agent import _routes, select_route
from dynamic_backend.purchase_decision import decide_purchase
from dynamic_backend.contracts import ShoppingDecision
from dynamic_backend.source_pipeline import SourcePipeline
from dynamic_backend.repository import AGENT_SOURCE_PRIORITY
from dynamic_backend.independent_labs import LAB_FIELDS
from dynamic_backend.comparison import build_comparison
from dynamic_backend.source_types import Fact
from test_evidence_audit import evidence, run
from test_purchase_decision import choose, spec, weight, ONE, TWO
from test_professional_metrics import chip, curve, decision as chip_decision

def intent(*fields, **overrides):
    return dict(priorities=list(fields),excluded=[],clarifications=[],interpretation="rules",
        budget=None,min_ram_gb=None,min_storage_gb=None,max_weight_g=None) | overrides


def scope(names, records):
    ids = [ONE,TWO][:len(names)]
    alts = [dict(alternative_id="alt_"+pid,label=name,items=[dict(product_id=pid,quantity=1)]) for pid,name in zip(ids,names)]
    profiles = {p:identify(n) for p,n in zip(ids,names)}
    task=dict(task_id="task_control", run_id="run_control", revision=1,constraints_json={})
    audit={}
    result=build_comparison(task,alts,[(e,"受控证据") for e in records],[],profiles,[],
                            {e["evidence_id"]:Fact(e["metric_id"],"受控证据",e["value"],"synthetic") for e in records},audit)
    return result,audit


def lab(key,pid,model,amount,**change):
    ident=identify(model)
    publisher=key.split("_")[0]
    pubs={"notebookcheck":("Notebookcheck","www.notebookcheck.net"),
          "chargerlab":("ChargerLAB","www.chargerlab.com"),"cined":("CineD","www.cined.com")}
    terms=dict(publisher=pubs[publisher][0],tested_model=ident.model,tested_model_key=ident.model_key,
               measurement_scope="whole_device",test_protocol="controlled protocol",test_configuration="controlled sample")|change
    e=evidence("ev_"+key+"_"+pid,pid,amount,LAB_FIELDS[key][1],"media_report",terms.items())
    e.update(metric_id=key)
    e["source"]["url"]="https://"+pubs[publisher][1]+"/controlled-article/"
    return e


def official(key,pid,value,unit):
    return dict(evidence("ev_"+key+"_"+pid,pid,value,unit),metric_id=key)


@pytest.mark.parametrize("field,model,metric,value,unit",[
    ("display_refresh","iPhone 16 Pro","display_refresh_ceiling",120,"Hz"),
    ("display_sdr","iPad Pro 13 英寸 M4","display_sdr_max",1000,"nit"),
    ("display_density","Apple Watch Series 10","display_pixel_density",326,"ppi"),
    ("camera_burst","Sony a6700","camera_drive_hi_plus_max",11,"fps"),
    ("memory_bandwidth","MacBook Air 13 M4","unified_memory_bandwidth",120,"GB/s"),
])
def test_new_official_fields_display_with_reference_scope(field,model,metric,value,unit):
    report=choose(scope([model],[official(metric,ONE,value,unit)]),[field])
    assert report["status"]=="insufficient" and report["gaps"]
    fact,=report["rows"][0]["facts"]
    assert "厂商标称参考" in fact["display"] and str(value) in fact["display"]
    assert fact["evidence_refs"][0]["evidence_id"]=="ev_"+metric+"_"+ONE


def test_brightness_peak_is_not_sdr_nor_a_game_frame_rate():
    pair=scope(["iPad Pro 13 英寸 M4"],[official("display_hdr_peak",ONE,1600,"nit")])
    report=choose(pair,["display_sdr","display_refresh"])
    assert not report["rows"][0]["facts"] and report["status"]=="insufficient"


def test_camera_readout_only_exact_mode_with_public_sample():
    model="Sony a6700"
    rows=[lab("cined_rolling_shutter_4k25",ONE,model,15.9),lab("cined_rolling_shutter_4k120",ONE,model,8.1)]
    report=choose(scope([model],rows),["camera_readout"])
    assert report["status"]=="insufficient"
    fact,=report["rows"][0]["facts"]
    assert "15.9 ms" in fact["display"] and "8.1" not in fact["display"]
    assert len(fact["evidence_refs"])==1
    empty=choose(scope([model],rows[1:]),["camera_readout"])
    assert not empty["rows"][0]["facts"]


def test_notebook_brightness_conditions_visible_without_cherry_pick_or_fake_rank():
    model="MacBook Air 13 M4";other="MacBook Air 15 M4"
    rows=[lab("notebookcheck_wifi_runtime",ONE,model,973),
          lab("notebookcheck_wifi_runtime_max",ONE,model,425),
          lab("notebookcheck_wifi_runtime_unstated",TWO,other,988)]
    answer=choose(scope([model,other],rows),["battery"])
    assert answer["status"]=="insufficient" and len(answer["gaps"])==2
    first,=answer["rows"][0]["facts"]
    assert all(text in first["display"] for text in ("973","425","最高亮度","150 cd/m²","不同口径"))
    assert len(first["evidence_refs"])==2
    assert "亮度未披露" in answer["rows"][1]["facts"][0]["display"]


def test_cross_category_rated_runtime_cannot_be_compared_to_lab_minutes():
    rows=[official("watch_normal_runtime",ONE,18,"h"),
          lab("notebookcheck_wifi_runtime",TWO,"MacBook Air 13 M4",973)]
    report=choose(scope(["Apple Watch Series 10","MacBook Air 13 M4"],rows),["battery"])
    assert report["status"]=="insufficient"
    assert "1080 分钟" in report["rows"][0]["facts"][0]["display"] and "厂商标称参考" in report["rows"][0]["facts"][0]["display"]
    assert "样机参考" in report["rows"][1]["facts"][0]["display"]


def test_watch_wrong_size_never_inherits_charging_and_partial_is_not_full():
    target="Apple Watch Series 10 46mm"
    rows=[lab("chargerlab_charge_full",ONE,"Apple Watch Series 10 42mm",96,tested_case_mm="42"),
          lab("chargerlab_charge_50",ONE,target,38,tested_case_mm="46")]
    report=choose(scope([target],rows),["charging"])
    assert not report["rows"][0]["facts"] and report["status"]=="insufficient"


def test_identical_chip_curve_not_two_device_performance_results():
    rows=[chip(ONE,"Chip A"),chip(TWO,"Chip A"),curve(ONE,"Chip A",[(4,2600),(5,2900)]),curve(TWO,"Chip A",[(4,2600),(5,2900)])]
    answer=chip_decision(run(rows),"CPU能效")
    assert answer["status"]=="tradeoff"
    rows[-1]=curve(TWO,"Chip A",[(4,2600),(5,2800)])
    answer=chip_decision(run(rows),"CPU能效")
    assert answer["status"]=="insufficient" and all(not r["facts"] for r in answer["rows"])


def test_expired_cached_quote_label_is_not_a_valid_refresh_barrier():
    now=datetime(2026,12,31,tzinfo=timezone.utc)
    valid={"freshness":"fresh_snapshot","selection":"single_offer","collected_at":now.isoformat()}
    assert current_offer(valid,now)
    assert not current_offer(dict(valid,collected_at=(now-timedelta(minutes=6)).isoformat()),now)
    assert not current_offer(dict(valid,valid_until="2026-12-30"),now)


def routes_for(model,field,action,**kwargs):
    pid="product_a"
    ident=identify(model)
    result={"alternatives":[{"alternative_id":"alt_a","items":[{"product_id":pid,"quantity":1}]}]}
    decision={"gaps":[{"alternative_id":"alt_a","field":field,"action":action}],
              "rows":[{"alternative_id":"alt_a","state":"pending","facts":[]}]}
    product={pid:{"brand":ident.brand,"category_id":ident.category,"model":ident.model}}
    return _routes(result,decision,product,{"source_documents":[]},[],**kwargs)


@pytest.mark.parametrize("model,field,action",[
    ("MacBook Air 13 M4","battery","media"),("iPad Pro 13 英寸 M4","battery","media"),
    ("Sony a6700","camera_readout","media"),("Sony a6700","camera_burst","official"),
    ("iPad Pro 13 英寸 M4","display_sdr","official"),("Sony WH-1000XM5","battery","media")])
def test_supported_public_sources_are_actionable_without_seed_model_urls(model,field,action):
    route,=routes_for(model,field,action)
    assert route["id"]=="r1" and route["action"]==action


def test_watch_needs_its_own_guest_public_review_history_and_partial_or_wrong_field_not_actionable():
    assert not routes_for("Apple Watch Series 10","charging","media")
    assert routes_for("Apple Watch Series 10","charging","media",known_media=lambda _:True)
    assert not routes_for("Apple Watch Series 10","battery","media",known_media=lambda _:True)
    assert not routes_for("Sony a6700","display_sdr","official")
    assert not routes_for("Sony WH-1000XM5","charging","media")


def test_unsupported_and_rejected_model_routes_do_not_run():
    hard={"id":"r1","field":"price","slot":1,"action":"price"}
    soft={"id":"r2","field":"battery","slot":2,"action":"media"}
    allowed=viable_routes([soft,hard],intent("battery",budget="2000.00"))
    assert allowed==[hard]
    model=SimpleNamespace(decide=lambda *_:("choose_evidence",{"route":"r2"},None,None,{}))
    with pytest.raises(ModelFailure):
        select_route(model,allowed,intent("battery",budget="2000.00"),2)


def test_provider_lookup_failure_does_not_invent_article_or_copy_history(monkeypatch):
    monkeypatch.setattr("dynamic_backend.agent_evidence.prior_review_urls",lambda *_:[])
    monkeypatch.setattr("dynamic_backend.agent_evidence.IndependentLabDiscovery",lambda _:SimpleNamespace(
        discover=lambda i:Discovery("unavailable","来源要求验证",i.model_key)))
    b=SimpleNamespace(fetch_index=lambda _:None,repo=SimpleNamespace(engine=object()))
    links,text=discover_media(b,"guest","task",identify("Sony a6700"))
    assert links==[] and "验证" in text


def test_prior_article_lookup_scoped_to_owner_and_exact_model(monkeypatch):
    calls=[]
    def prior(engine,owner,task,key):
        calls.append((owner,task,key));return ["https://www.chargerlab.com/known-public-review/"]
    monkeypatch.setattr("dynamic_backend.agent_evidence.prior_review_urls",prior)
    b=SimpleNamespace(repo=SimpleNamespace(engine=object()))
    links,text=discover_media(b,"guest_A","task_A",identify("Apple Watch Series 10"))
    assert calls==[("guest_A","task_A","apple:applewatchseries10")] and len(links)==1 and "重新读取" in text


def test_only_current_version_facts_can_be_model_chosen_explanation():
    result,audit=run([weight(ONE,189),weight(TWO,210),spec(ONE,256),spec(TWO,512)])
    req=intent("carry","storage")
    answer=decide_purchase(result,audit,[],req)
    opts=explanation_options(answer,req,result)
    assert [opt["field"] for opt in opts]==["carry","storage"]
    def model(messages,tools,timeout):
        payload=json.loads(messages[-1]["content"])
        assert "189" not in str(payload) and ONE not in str(payload)
        return "choose_explanation",{"reason":"e1"},None,None,{"input_tokens":1}
    choice,_=select_explanation(SimpleNamespace(decide=model),opts,answer,2)
    assert choice["field"]=="carry" and "189 g" in explanation_text(choice,"重量")
    assert all(ref in result["evidence_refs"] for ref in choice["refs"])
    corrupt=dict(result,evidence_refs=[r for r in result["evidence_refs"] if "weight" not in r["evidence_id"]])
    assert [opt["field"] for opt in explanation_options(answer,req,corrupt)]==["storage"]


@pytest.mark.parametrize("action", [
    ("choose_explanation",{"reason":"invented"}),
    ("choose_explanation",{"reason":"e1","price":"1分钱"}),
    ("recommend",{"reason":"e1"}),
])
def test_explanations_cannot_create_freeform_claims(action):
    opt={"id":"e1","field":"carry","samples":[{"slot":1,"state":"eligible"}],"pending":0}
    model=SimpleNamespace(decide=lambda *_:(*action,None,None,{}))
    with pytest.raises(ModelFailure):
        select_explanation(model,[opt],{"status":"recommend"},1)


@pytest.mark.parametrize("kind,method", [("media","_phone_tests"),("official","_official_specs"),("price","_store_prices")])
def test_source_priority_never_reorders_records_or_leaks_into_another_run(kind,method):
    names=["iPhone 15","iPhone 16","iPhone 17 Pro"]
    sources=[(i,SimpleNamespace(identity=identify(n),source_kind="retailer")) for i,n in enumerate(names)]
    key=sources[-1][1].identity.model_key
    task={"run_id":"new_run","reason":"refresh","constraints_json":{AGENT_SOURCE_PRIORITY:
        {"run_id":"new_run","model_key":key,"kind":kind}}}
    pipeline=SourcePipeline(None,task)
    rows=pipeline.preferred_targets(tuple(sources),kind)
    assert [i for i,_ in rows]==[2,0,1] and [s[0] for s in sources]==[0,1,2]
    assert rows[0][1] is sources[2]
    task["run_id"]="other_run"
    assert [i for i,_ in pipeline.preferred_targets(tuple(sources),kind)]==[0,1,2]


def test_actual_phone_provider_limit_prioritizes_third_without_rebinding_positions(monkeypatch):
    monkeypatch.setattr("dynamic_backend.source_pipeline.supplemental_reviews",lambda *_a,**_k:[])
    seen=[]
    def discover(identity,force=False):
        seen.append(identity.model_key)
        page=SimpleNamespace(url="https://public.example/"+identity.model_key,for_records=[],origin="")
        return [page],[]
    targets=[(i,SimpleNamespace(identity=identify(name),source_kind="retailer")) for i,name in
             enumerate(["iPhone 15","iPhone 16","iPhone 17 Pro"])]
    target_key=targets[2][1].identity.model_key
    task={"run_id":"new","reason":"refresh","constraints_json":{AGENT_SOURCE_PRIORITY:
            {"run_id":"new","kind":"media","model_key":target_key}}}
    pipeline=SourcePipeline(SimpleNamespace(socpk=SimpleNamespace(discover=discover),collect=None),task)
    pipeline.records.extend(targets)
    pipeline._phone_tests(tuple(targets))
    assert seen==[target_key,targets[0][1].identity.model_key]
    assert [idx for idx,page in pipeline.records[3:]]==[2,0]
    assert [page.for_records for idx,page in pipeline.records[3:]]==[[2],[0]]


def test_manufacturer_runtime_does_not_suppress_missing_independent_test_lookup():
    model="MacBook Air 13 M4"
    result,audit=scope([model],[official("notebook_wifi_runtime_max",ONE,18,"h")])
    req=intent("battery")
    answer=decide_purchase(result,audit,[],req)
    assert "厂商标称参考" in answer["rows"][0]["facts"][0]["display"]
    products={ONE:{"brand":"Apple","category_id":"laptop","model":model}}
    route,=_routes(result,answer,products,{"source_documents":[]},[])
    assert route["action"]=="media"
    result,audit=scope([model],[lab("notebookcheck_wifi_runtime",ONE,model,973)])
    answer=decide_purchase(result,audit,[],req)
    assert not _routes(result,answer,products,{"source_documents":[]},[])


@pytest.mark.parametrize("goal", [
    "预算3000元，经常找不到插座", "预算3000元，平时编译大型软件",
    "预算3000元，内屏文字颗粒感明显",
])
def test_specific_goal_model_outage_does_not_become_budget_only_recommendation(goal):
    from dynamic_backend.purchase_agent import interpret_scene
    from dynamic_backend.purchase_intent import parse_intent, has_specific_hints
    req=parse_intent(goal)
    assert has_specific_hints(req,goal)
    req=interpret_scene(req,goal,lambda:None)
    assert req["budget"]=="3000.00" and req["clarifications"]
    result,audit=run([weight(ONE,189),weight(TWO,210)])
    answer=decide_purchase(result,audit,[],req)
    assert answer["status"]=="clarify" and all(row["state"]=="pending" for row in answer["rows"])


def test_general_background_model_outage_preserves_explicit_budget_without_guessing_scene():
    from dynamic_backend.purchase_agent import interpret_scene
    from dynamic_backend.purchase_intent import parse_intent
    goal="预算3000元，经常出差"
    req=interpret_scene(parse_intent(goal),goal,lambda:None)
    assert req["budget"]=="3000.00" and not req["priorities"] and not req["clarifications"]


def test_specific_hint_already_requested_does_not_force_extra_clarification_or_model_call():
    from dynamic_backend.purchase_agent import interpret_scene
    from dynamic_backend.purchase_intent import parse_intent
    goal="优先续航，经常找不到插座"
    req=interpret_scene(parse_intent(goal),goal,lambda:pytest.fail("already explicit"))
    assert req["priorities"]==["battery"] and not req["clarifications"]


def test_valid_bounded_interpretation_does_not_trigger_outage_guard():
    from dynamic_backend.purchase_agent import interpret_scene
    from dynamic_backend.purchase_intent import parse_intent
    goal="预算3000元，经常找不到插座"
    old=parse_intent(goal)
    req=interpret_scene(old,goal,lambda:{**old,"priorities":["battery"],"interpretation":"model_assisted"})
    assert req["priorities"]==["battery"] and not req["clarifications"]
