"""Controlled curves and lab conditions passed through the real evidence and decision pipeline."""
import pytest

from dynamic_backend.contracts import EvidenceAudit, ShoppingDecision, ShoppingIntent
from dynamic_backend.professional_metrics import SAMPLED, FITTED
from dynamic_backend.purchase_decision import decide_purchase
from dynamic_backend.purchase_intent import parse_intent
from test_evidence_audit import evidence, run


def chip(pid, name):
    return dict(evidence("chip_"+pid, pid, 1), metric_id="chipset_name", value=dict(kind="text", value=name))


def curve(pid, name, values, metric="gb6", **context):
    conditions = {
        "publisher": "极客湾 SOCPK", "measurement_scope": "芯片测试样机的主板功耗",
        "chipset": name, "test_protocol": "Geekbench 6 · 多核" if metric == "gb6" else "3DMark Steel Nomad Light · GPU",
        "dataset_version": "test", "sample_format": SAMPLED,
    } | context
    result = evidence(metric+"_"+pid, pid, 1, kind="media_report", extra=conditions.items())
    return dict(result, metric_id="soc_efficiency_"+metric, value=dict(
        kind="series", x_unit="W", y_unit="分", points=[dict(x=x,y=y) for x,y in values]))


def records(metric="gb6", points=None, **variant):
    return [
        chip("product_one","Chip A"),chip("product_two","Chip B"),
        curve("product_one","Chip A", [(4, 2600), (5, 2900), (6, 3200)],metric),
        curve("product_two","Chip B", points or [(4,2700),(5,2800),(6,3100)],metric,**variant),
    ]


def decision(pair,goal):
    result,audit = pair
    EvidenceAudit.model_validate(audit)
    intent = parse_intent(goal)
    answer = decide_purchase(result,audit,[],intent)
    ShoppingDecision.model_validate(dict(**answer,intent=intent,follow_up="",result_id=result["result_id"]))
    return answer


@pytest.mark.parametrize("text, fields",[
    ("优先 GPU 能效，其次续航",["gpu_efficiency","battery"]),
    ("优先 CPU 能效，其次充电速度",["cpu_efficiency","charging"]),
    ("CPU 和 GPU 能效",["cpu_efficiency","gpu_efficiency"]),
    ("不看处理器能效，只看续航",["battery"]),
    ("芯片能效",["cpu_efficiency","gpu_efficiency"]),
])
def test_android_presets_and_explicit_requests(text,fields):
    intent = ShoppingIntent.model_validate(parse_intent(text))
    assert intent.priorities == fields and not intent.clarifications


@pytest.mark.parametrize("metric,goal", [("gb6","CPU 能效"), ("snl","GPU 能效")])
def test_same_power_has_dual_references_and_sample_scope(metric,goal):
    answer = decision(run(records(metric)),goal)
    assert answer["status"] == "recommend" and "product_one" in answer["summary"]
    assert "5 W" in answer["tradeoff"] and "100 分" in answer["tradeoff"]
    assert "样机" in answer["tradeoff"] or "图形跑分" in answer["tradeoff"]
    for row in answer["rows"]:
        fact, = row["facts"]
        pid = row["label"]
        assert [r["evidence_id"] for r in fact["evidence_refs"]] == ["chip_"+pid, metric+"_"+pid]
        assert "同功耗" in fact["display"]


def test_no_interpolation_over_gap_and_reproducible_lower_tie_break():
    data = run(records(points=[(4,2700),(5,None),(6,3100)]))
    answer = decision(data, "CPU能效")
    assert "4 W" in answer["tradeoff"] and "product_two" in answer["summary"]
    assert all("5 W" not in r["facts"][0]["display"] for r in answer["rows"])


@pytest.mark.parametrize("variation", [
    {"points":[(4.5,2750),(5.5,3000)]},
    {"dataset_version":"other"},
    {"test_protocol":"other"},
    {"sample_format":FITTED},
    {"points":[(3,2000),(5,None),(7,4200)]},
])
def test_unaligned_data_is_reference_only(variation):
    answer = decision(run(records(**variation)), "CPU能效")
    assert answer["status"] == "insufficient"
    assert all("仅供参考" in row["facts"][0]["display"] for row in answer["rows"])
    assert "高 " not in answer["tradeoff"]


@pytest.mark.parametrize("bad",["chip", "curve", "protocol", "score", "brand", "source"])
def test_altered_reference_or_missing_official_binding_cannot_rank(bad):
    rows = records()
    if bad == "brand":
        rows[0] = chip("product_one","Chip A Pro")
    if bad == "source":
        rows[0]["evidence_type"]="retailer_listing"
    pair = run(rows)
    result,audit = pair
    if bad in ("chip", "curve"):
        refid = "chip_product_one" if bad == "chip" else "gb6_product_one"
        next(ref for ref in result["evidence_refs"] if ref["evidence_id"] == refid)["version"] += 1
    if bad == "protocol":
        for group in audit["groups"]:
            group["conditions"]["test_protocol"] = "未披露"
    if bad == "score":
        block = next(b for b in result["blocks"] if b["type"]=="series_chart")
        block["series"][0]["points"][0]["y"]=99
    answer = decision(pair,"CPU能效")
    assert answer["status"] == "insufficient"
    assert not answer["rows"][0]["facts"]
    assert answer["gaps"][0]["action"]=="official"


def lab(pid, minutes, charging=False, **updates):
    details = dict(publisher="极客湾 SOCPK", dataset_version="test", sample_status="零售机",
                   measurement_scope="whole_device", system_version="OS 1.0", ambient_temperature="23℃")
    if charging:
        details.update(test_protocol="SOCPK original-charger input-energy curve",charger_power_w="65")
    else:
        details.update(test_protocol="SOCPK battery-life 5.0", screen_brightness="200nit",workload="标准流程")
    details.update(updates)
    item = evidence("ev_"+pid,pid,minutes,"min","media_report",details.items())
    return dict(item,metric_id="charging_duration_full") if charging else item


@pytest.mark.parametrize("charging,goal,winner",[(True,"充电速度","product_one"),(False,"续航","product_two")])
def test_matching_conditions_have_a_scoped_sample_comparison(charging,goal,winner):
    answer = decision(run([lab("product_one",55,charging),lab("product_two",65,charging)]),goal)
    assert answer["status"]=="recommend" and winner in answer["summary"]
    assert "10 分钟" in answer["tradeoff"] and "样机" in answer["tradeoff"]


@pytest.mark.parametrize("charging,change", [
    (True,{"charger_power_w":"30"}), (True,{"ambient_temperature":"未披露"}),
    (False,{"screen_brightness":"300nit"}), (False,{"system_version":"OS 2.0"}),
    (False,{"sample_status":"未披露"}), (False,{"workload":"未核实"}),
])
def test_different_or_unknown_conditions_stay_visible_but_do_not_rank(charging,change):
    answer = decision(run([lab("product_one",55,charging),lab("product_two",65,charging,**change)]),
                      "充电速度" if charging else "续航")
    assert answer["status"]=="insufficient" and "10 分钟" not in answer["tradeoff"]
    assert all("样机参考" in r["facts"][0]["display"] for r in answer["rows"])
