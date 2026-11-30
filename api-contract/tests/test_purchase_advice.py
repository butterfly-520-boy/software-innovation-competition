from types import SimpleNamespace

from dynamic_backend.contracts import PurchaseAdvice
from dynamic_backend.purchase_advice import purchase_advice, reason_options


def evidence():
    a, b = {"evidence_id": "evidence_A", "version": 1}, {"evidence_id": "evidence_B", "version": 2}
    result = {"alternatives": [{"alternative_id": "alternative_a", "label": "轻款"},
                               {"alternative_id": "alternative_b", "label": "重款"}],
              "evidence_refs": [a, b]}
    audit = {"groups": [{"metric_id": "carry_weight", "title": "标称重量", "status": "comparable",
        "records": [{"alternative_id": "alternative_a", "value": {"kind": "number", "value": 170, "unit": "g"}, "evidence_ref": a},
                    {"alternative_id": "alternative_b", "value": {"kind": "number", "value": 210, "unit": "g"}, "evidence_ref": b}],
        "reasons": ["适用于同品类的官网标称重量"]}]}
    return result, audit


def test_agent_selects_only_audited_reason_and_reuses_exact_refs():
    result, audit = evidence()
    repo = SimpleNamespace(get_task=lambda *_: {"latest_result_id": "result_demo", "result_is_current": True},
                           get_result=lambda *_: result, get_audit=lambda *_: audit)
    model = SimpleNamespace(model="test-model", decide=lambda *_args, **_kwargs:
                            ("select_purchase_reason", {"reason_id": "r1"}, None, None, {}))
    answer = purchase_advice(repo, "guest", "task_demo", "result_demo", "carry", model=model)
    assert answer["status"] == "generated"
    assert answer["reason"]["title"] == "优先考虑 轻款"
    assert "170 g" in answer["reason"]["detail"]
    assert answer["reason"]["evidence_refs"] == result["evidence_refs"]
    model.decide = lambda *_args, **_kwargs: ("select_purchase_reason", {"reason_id": "missing"}, None, None, {})
    assert purchase_advice(repo, "guest", "task_demo", "result_demo", "carry", model=model)["status"] == "model_unavailable"


def test_reference_only_records_do_not_receive_overall_ranking():
    result, audit = evidence()
    audit["groups"][0]["status"] = "reference_only"
    options = reason_options(result, audit, "carry")
    assert len(options) == 2
    assert all(option["kind"] == "conditional" for option in options)
    assert reason_options(result, audit, "charging") == []


def test_agent_inspects_tradeoff_and_returns_only_audited_points():
    result, audit = evidence()
    weight = audit["groups"][0]
    other_refs = [{"evidence_id": "evidence_C", "version": 1}, {"evidence_id": "evidence_D", "version": 1}]
    audit["groups"].append({
        **weight, "metric_id": "charging_duration_full", "title": "同条件充满用时",
        "records": [{**row, "value": {"kind": "number", "value": minutes, "unit": "min"}, "evidence_ref": ref}
                    for row, minutes, ref in zip(weight["records"], [65, 40], other_refs)],
    })
    result["evidence_refs"] += other_refs
    thickness_refs = [{"evidence_id": "evidence_E", "version": 1}, {"evidence_id": "evidence_F", "version": 1}]
    audit["groups"].append({
        **weight, "metric_id": "thickness", "title": "厚度",
        "records": [{**row, "value": {"kind": "number", "value": mm, "unit": "mm"}, "evidence_ref": ref}
                    for row, mm, ref in zip(weight["records"], [7, 8], thickness_refs)],
    })
    result["evidence_refs"] += thickness_refs
    repo = SimpleNamespace(get_task=lambda *_: {"latest_result_id": "result_demo", "result_is_current": True},
                           get_result=lambda *_: result, get_audit=lambda *_: audit)
    seen = []

    def decide(messages, tools, timeout):
        seen.append(tools)
        if len(seen) == 1:
            return "inspect_purchase_dimension", {"dimension_id": "d3"}, None, None, {}
        assert "厚度" in messages[-1]["content"] and "7 mm" not in messages[-1]["content"]
        return "select_purchase_reason", {"reason_id": "r1", "rationale":
            "如果你经常随身携带，可以先看重量的取舍。[事实]。若实际售价差很多，先到店确认手感再决定是否值得多付。"}, None, None, {}

    answer = PurchaseAdvice.model_validate(purchase_advice(
        repo, "guest", "task_demo", "result_demo", "carry", model=SimpleNamespace(model="test-model", decide=decide)
    ))
    assert len(seen) == 2
    assert answer.reason.dimension_id == "d1"
    assert answer.dimensions[0].gap == "40 g"
    assert answer.inspected_dimension_id == "d3"
    assert [item.priority for item in answer.dimensions]==["carry", "carry"]
    assert "170 g" in answer.reason.narrative and "[事实]" not in answer.reason.narrative
    assert answer.tradeoff.winner_id == "alternative_b"
    assert [p.evidence_ref.evidence_id for p in answer.tradeoff.points] == ["evidence_D", "evidence_C"]


def test_battery_without_comparable_records_does_not_return_weight_chart():
    result, audit = evidence()
    repo = SimpleNamespace(get_task=lambda *_: {"latest_result_id": "result_demo", "result_is_current": True},
                           get_result=lambda *_: result, get_audit=lambda *_: audit)
    answer = purchase_advice(repo, "guest", "task_demo", "result_demo", "battery")
    assert answer["status"] == "insufficient"
    assert answer["dimensions"] == [] and answer["tradeoff"] is None
    assert "续航" in answer["message"]


def test_same_published_battery_protocol_displays_both_system_versions():
    result, audit = evidence()
    weight = audit["groups"][0]
    battery_refs = [{"evidence_id": "evidence_C", "version": 1}, {"evidence_id": "evidence_D", "version": 1}]
    for record, ref, minutes, system in zip(weight["records"], battery_refs, [333, 439], ["iOS 26.5", "iOS 26.5 RC"]):
        audit["groups"].append({
            "metric_id": "battery_runtime_socpk_5", "title": "极客湾整机续航", "status": "missing",
            "records": [{**record, "value": {"kind": "number", "value": minutes, "unit": "min"}, "evidence_ref": ref}],
            "reasons": ["同组还有机型缺失"], "conditions": {
                "publisher": "极客湾 SOCPK", "test_protocol": "SOCPK battery-life 5.0",
                "dataset_version": "20261125", "system_version": system,
            },
        })
    result["evidence_refs"] += battery_refs
    repo = SimpleNamespace(get_task=lambda *_: {"latest_result_id": "result_demo", "result_is_current": True},
                           get_result=lambda *_: result, get_audit=lambda *_: audit)
    answer = PurchaseAdvice.model_validate(purchase_advice(repo, "guest", "task_demo", "result_demo", "battery"))
    chart, = answer.dimensions
    assert chart.display_mode == "benchmark" and chart.winner_id is None
    assert chart.gap == "106 min" and [p.context for p in chart.points] == ["iOS 26.5 RC", "iOS 26.5"]
    assert answer.reason.kind == "conditional" and answer.reason.dimension_id == chart.id


def test_model_generated_text_with_invented_quantity_is_discarded():
    result, audit = evidence()
    repo = SimpleNamespace(get_task=lambda *_: {"latest_result_id": "result_demo", "result_is_current": True},
                           get_result=lambda *_: result, get_audit=lambda *_: audit)
    model = SimpleNamespace(model="test-model", decide=lambda *_:
        ("select_purchase_reason", {"reason_id":"r1", "rationale":
         "如果你经常随身携带，可以先看重量。[事实]。它能少花500元，下单前先决定实际预算和配置。"}, None, None, {}))
    answer = purchase_advice(repo, "guest", "task_demo", "result_demo", "carry", model=model)
    assert "500" not in (answer["reason"]["narrative"] or "")
    assert "170 g" in answer["reason"]["detail"]


def test_incomplete_conditions_never_enter_aligned_chart():
    result, audit = evidence()
    audit["groups"][0]["missing_conditions"] = ["未确认配置"]
    assert all(option["dimension_id"] is None and option["kind"] == "conditional"
               for option in reason_options(result, audit, "carry"))


def test_classifier_surfaces_recheck_without_promoting_unproven_evidence(monkeypatch):
    result, audit = evidence()
    audit["groups"][0]["status"] = "reference_only"
    repo = SimpleNamespace(engine=object(), get_task=lambda *_: {"latest_result_id": "result_demo", "result_is_current": True},
                           get_result=lambda *_: result, get_audit=lambda *_: audit)
    monkeypatch.setattr("dynamic_backend.purchase_advice.audit_triage", lambda *args: {
        "model_id": "classifier-v2", "items": [
            {"metric_id": "carry_weight", "review_priority": "verify_conditions", "model_label": "insufficient",
             "products": ["轻款", "重款"], "evidence_refs": result["evidence_refs"]},
        ],
    })
    model = SimpleNamespace(model="test-model", decide=lambda *_:
                            ("select_purchase_reason", {"reason_id": "r1"}, None, None, {}))
    answer = purchase_advice(repo, "guest", "task_demo", "result_demo", "carry", model=model)
    assert answer["reason"]["kind"] == "conditional"
    assert answer["dimensions"] == []
    assert answer["next_check"]["source"] == "classifier"
    assert answer["next_check"]["evidence_refs"] == result["evidence_refs"]

    monkeypatch.setattr("dynamic_backend.purchase_advice.audit_triage", lambda *args: {
        "model_id": "classifier-v2", "items": [
            {"metric_id": "carry_weight", "review_priority": "conditions_differ", "model_label": "comparable",
             "products": ["轻款", "重款"], "evidence_refs": result["evidence_refs"]},
        ],
    })
    disagreed = purchase_advice(repo, "guest", "task_demo", "result_demo", "carry", model=model)
    assert disagreed["next_check"]["source"] == "audit"
    assert disagreed["reason"]["kind"] == "conditional"
