"""Negative controls for source provenance and exact model/configuration boundaries.

Controlled fixtures. The source-replay verifier covers original public documents separately.
"""
from copy import deepcopy
import pytest
from dynamic_backend.identification import identify
from dynamic_backend.comparison import build_comparison
from dynamic_backend.contracts import EvidenceAudit
from dynamic_backend.independent_labs import LAB_FIELDS
from dynamic_backend.sources import Fact
from test_evidence_audit import evidence

OFFICIAL = "camera_still_effective_pixels"


def account(rows, profiles, associations=()):
    task = dict(task_id="task_layers", run_id="run_layers", revision=1, constraints_json={})
    alts = [dict(alternative_id="alt_camera", label="购买对象", items=[dict(product_id="target_cam", quantity=1)])]
    facts = {r["evidence_id"]:Fact(r["metric_id"],r["metric_id"],r["value"],"对照样本") for r in rows}
    audit = {}
    result = build_comparison(task, alts, [(r,r["metric_id"]) for r in rows], [], profiles, associations, facts, audit)
    return result, EvidenceAudit.model_validate(audit).model_dump(mode="json")


def official(eid="spec_one", value=26.0, kind="manufacturer_spec", metric=OFFICIAL, unit="MP"):
    return dict(evidence(eid,"target_cam",value,unit,kind), metric_id=metric)


def ab(rows, profiles, associations=()):
    result, audit = account(rows,profiles,associations)
    block = next(b for b in result["blocks"] if b["block_id"]=="professional_evidence_coverage")
    return {row["capability_id"]:row["cells"][0] for row in block["rows"]}, result, audit


def test_official_display_is_not_independent_measurement_or_score():
    cells, result, audit = ab([official()], {"target_cam":identify("Sony ILCE-6700")})
    cell = cells["official_metrics"]
    assert cell["value"]["value"] == "1 项有依据"
    assert cell["basis"]["input_refs"] == [{"evidence_id":"spec_one","version":1}]
    assert cells["sample_metrics"]["value"]["kind"] == "missing"
    assert "不是独立测试" in "".join(audit["groups"][0]["reasons"])
    assert audit["groups"][0]["status"] == "reference_only"


@pytest.mark.parametrize("kind,metric,unit", [
    ("media_report",OFFICIAL,"MP"),("retailer_listing",OFFICIAL,"MP"),
    ("manufacturer_spec","headphone_driver_diameter","mm"),("manufacturer_spec",OFFICIAL,"ppi"),
])
def test_direct_link_has_same_source_category_and_unit_guards_as_reference(kind,metric,unit):
    cells,result,audit = ab([official(kind=kind,metric=metric,unit=unit)], {"target_cam":identify("Sony ILCE-6700")})
    assert all(row["value"]["kind"]=="missing" for row in cells.values())
    assert not result["evidence_refs"] and not audit["groups"]


def test_conflicting_values_are_visible_as_conflicts_but_not_available_coverage():
    rows=[official(),official("spec_two",11.)]
    cells,result,audit=ab(rows, {"target_cam":identify("Sony ILCE-6700")})
    assert cells["official_metrics"]["value"]["kind"]=="missing"
    assert audit["groups"][0]["status"]=="conflict"
    assert len(audit["groups"][0]["records"])==2


def test_repeated_evidence_is_one_metric_not_two_measurements():
    cells,_,_=ab([official(),official("second_doc")],{"target_cam":identify("Sony ILCE-6700")})
    assert cells["official_metrics"]["value"]["value"]=="1 项有依据"
    assert len(cells["official_metrics"]["basis"]["input_refs"])==2


def test_disjoint_camera_and_review_products_do_not_leak_by_evidence_id():
    raw=dict(official(), product_id="another_cam")
    association=dict(target_product_id="target_cam",source_product_id="another_cam",
                     decision="model_reference",document_id="different_doc")
    cells,_,_=ab([raw],{"target_cam":identify("Sony ILCE-6700")},[association])
    assert cells["official_metrics"]["value"]["kind"]=="missing"


@pytest.mark.parametrize("alter",["wrong_model","wrong_source","other_size","other_region","missing_protocol","wrong_publisher","redirected_site","valid"])
def test_new_lab_paths_require_matching_independent_sample_and_known_variant(alter):
    metric=next(k for k,v in LAB_FIELDS.items() if "watch" in v[2]); unit=LAB_FIELDS[metric][1]
    profile=identify("Apple Watch Series 10")
    profile.attributes.update(case_size_mm="42",sales_region="china")
    terms=dict(publisher="Wrong" if alter=="wrong_publisher" else "ChargerLAB",test_protocol="受控协议A",test_configuration="国行42mm",
               tested_model=profile.model,tested_model_key=profile.model_key,measurement_scope="whole_device",
               tested_case_mm="42",tested_sales_region="china")
    if alter=="wrong_model":terms["tested_model_key"]="apple:applewatchseries9"
    if alter=="other_size":terms["tested_case_mm"]="46"
    if alter=="other_region":terms["tested_sales_region"]="us"
    if alter=="missing_protocol":terms.pop("test_protocol")
    rec=dict(evidence("watch_fact","target_cam",60.,unit,"retailer_listing" if alter=="wrong_source" else "media_report",terms.items()),metric_id=metric)
    rec["source"]["url"]="https://www.example.com/tests" if alter=="redirected_site" else "https://www.chargerlab.com/charging-review-of-watch/"
    cells,result,audit=ab([rec],{"target_cam":profile})
    if alter=="valid":
        assert cells["sample_metrics"]["value"]["kind"]=="text"
        assert audit["groups"][0]["status"]=="reference_only"
        assert "国行42mm" in next(b["conditions_note"] for b in result["blocks"] if b.get("metric_id")==metric)
    else:
        assert cells["sample_metrics"]["value"]["kind"]=="missing"
        assert not result["evidence_refs"]
