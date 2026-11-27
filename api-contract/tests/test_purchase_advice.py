from types import SimpleNamespace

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
