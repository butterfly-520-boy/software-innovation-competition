"""Controlled evidence, actual comparison/audit pipeline and decision contract."""
from datetime import datetime, timedelta, timezone

import pytest

from dynamic_backend.contracts import ShoppingDecision
from dynamic_backend.purchase_decision import decide_purchase
from test_evidence_audit import evidence, run


NOW = datetime(2026, 12, 1, 12, tzinfo=timezone.utc)
ONE, TWO = "product_one", "product_two"


def spec(pid, size, field="storage"):
    return dict(evidence("ev_" + field + pid, pid, 1), metric_id=field + "_gb",
                value=dict(kind="text", value=str(size)))


def weight(pid, grams):
    return evidence("ev_weight_" + pid, pid, grams)


def price(pid, amount, size="256"):
    conditions = [("storage_gb", size), ("product_category", "phone"), ("seller", "shop"),
                  ("market", "CN"), ("price_kind", "公开标价"), ("checkout_conditions", "优惠资格未核实")]
    fact = dict(evidence("ev_price_" + pid, pid, 1, kind="retailer_listing", extra=conditions),
                metric_id="purchase_cost", value=dict(kind="money", amount=amount, currency="CNY"))
    quote = dict(quote_key="q_" + pid, product_id=pid, configuration=size + "GB", amount=amount, currency="CNY",
                 seller="shop", market="CN", quote_kind="public_listing", selection="single_offer",
                 collected_at=NOW.isoformat(), freshness="fresh_snapshot",
                 evidence_refs=[dict(evidence_id=fact["evidence_id"], version=1)])
    return fact, quote


def choose(pair, priorities=(), quotes=(), **limits):
    result, audit = pair
    intent = dict(priorities=list(priorities), excluded=[], interpretation="rules", clarifications=[],
                  budget=None, min_ram_gb=None, min_storage_gb=None, max_weight_g=None)
    intent.update(limits)
    answer = decide_purchase(result, audit, quotes, intent, now=NOW)
    ShoppingDecision.model_validate(dict(**answer, result_id=result["result_id"], intent=intent, follow_up=""))
    for row in answer["rows"]:
        for fact in row["facts"]:
            assert fact["evidence_refs"]
            assert all(ref in result["evidence_refs"] for ref in fact["evidence_refs"])
    return answer


def test_priority_order_reverses_tradeoff_without_fake_single_winner():
    pair = run([weight(ONE, 189), weight(TWO, 200), spec(ONE, 256), spec(TWO, 512)])
    first = choose(pair, ["carry", "storage"])
    second = choose(pair, ["storage", "carry"])
    assert first["status"] == second["status"] == "tradeoff"
    assert first["summary"].index(ONE) < first["summary"].index(TWO)
    assert second["summary"].index(ONE) > second["summary"].index(TWO)
    assert "11 g" in first["tradeoff"] and "256 GB" in first["tradeoff"]
    assert first["rows"][0]["facts"][0]["evidence_refs"][0]["evidence_id"] == "ev_weight_" + ONE


def test_unanimous_or_tied_objectives_and_no_preference_filtering():
    pair = run([weight(ONE, 189), weight(TWO, 200), spec(ONE, 512), spec(TWO, 256)])
    decision = choose(pair, ["carry", "storage"])
    assert decision["status"] == "recommend" and ONE in decision["summary"]
    assert choose(pair, min_storage_gb=256)["status"] == "tradeoff"
    assert choose(pair, max_weight_g=188)["status"] == "no_match"
    assert choose(run([weight(ONE, 190), weight(TWO, 190)]), ["carry"])["status"] == "tradeoff"


@pytest.mark.parametrize("priorities,questions", [([], []), (["carry"], ["请明确预算。"])])
def test_clarify_never_marks_candidates_eligible(priorities, questions):
    decision = choose(run([weight(ONE, 189), weight(TWO, 200)]), priorities, clarifications=questions)
    assert decision["status"] == "clarify" and not decision["gaps"]
    assert all(row["state"] == "pending" for row in decision["rows"])


def test_exclude_before_comparing_and_do_not_refresh_an_excluded_product():
    pair = run([weight(ONE, 189), weight(TWO, 200), spec(ONE, 256)])
    decision = choose(pair, ["storage"], max_weight_g=189)
    assert decision["status"] == "recommend" and not decision["gaps"]
    assert [r["state"] for r in decision["rows"]] == ["eligible", "excluded"]
    assert "200 g" in decision["rows"][1]["reasons"][0]


def test_reference_memory_does_not_fill_the_selected_sku():
    pair = run([spec(ONE, 12, "ram"), spec(TWO, 8, "ram")])
    matrix = next(b for b in pair[0]["blocks"] if b["type"] == "capability_matrix")
    row = next(r for r in matrix["rows"] if r["capability_id"] == "ram_gb")
    row["cells"][0]["basis"]["method_id"] = "ifixit_model_ram"
    decision = choose(pair, min_ram_gb=12)
    assert decision["status"] == "insufficient"
    assert [r["state"] for r in decision["rows"]] == ["pending", "excluded"]
    assert decision["gaps"][0]["action"] == "ask"
    assert "机型参考" in decision["rows"][0]["facts"][0]["display"]


def test_loss_of_declared_reference_or_changed_version_blocks_selection():
    pair = run([weight(ONE, 189), weight(TWO, 200)])
    pair[0]["evidence_refs"][0]["version"] += 1
    decision = choose(pair, ["carry"])
    assert decision["status"] == "insufficient"
    assert decision["gaps"][0]["action"] == "official"
    assert not decision["rows"][0]["facts"]


@pytest.mark.parametrize("field", ["task_id", "run_id", "task_revision", "result_id"])
def test_other_run_or_result_cannot_supply_facts(field):
    pair = run([weight(ONE, 189), weight(TWO, 200)])
    pair[1][field] = "stale"
    with pytest.raises(ValueError, match="当前结果"):
        choose(pair, ["carry"])


def test_quote_budget_uses_exact_decimal_and_does_not_call_a_price_difference_a_discount():
    cheap, low = price(ONE, "4499.90")
    costly, high = price(TWO, "4499.91", "512")
    pair = run([cheap, costly, spec(ONE, 256), spec(TWO, 512)])
    decision = choose(pair, quotes=[low, high], budget="4499.90")
    assert decision["status"] == "recommend"
    assert [r["state"] for r in decision["rows"]] == ["eligible", "excluded"]
    assert "4499.91" in decision["rows"][1]["reasons"][0]
    rank = choose(pair, ["price"], [low, high])
    assert rank["status"] == "insufficient" and len(rank["gaps"]) == 2
    assert "优惠" in rank["rows"][0]["reasons"][0]


@pytest.mark.parametrize("change", [
    dict(configuration="512GB"), dict(collected_at=(NOW - timedelta(seconds=301)).isoformat()),
    dict(collected_at=(NOW + timedelta(seconds=1)).isoformat()), dict(valid_until="2026-11-30"),
    dict(listing_sku="small", offer_sku="large"), dict(seller="other"),
    dict(freshness="stale_snapshot"), dict(selection="not_total_price"), dict(availability="OutOfStock"),
    dict(quote_kind="screenshot_claim"), dict(currency="USD"), dict(amount="19.90"), dict(amount=20.0),
    dict(evidence_refs=[]), dict(evidence_refs=[dict(evidence_id="ev_price_product_one", version=2)])
])
def test_incompatible_or_unverifiable_offer_cannot_eliminate_a_candidate(change):
    fact, quote = price(ONE, "4499.90")
    decision = choose(run([fact, spec(ONE, 256)]), quotes=[dict(quote, **change)], budget="3999")
    assert decision["status"] == "insufficient"
    assert decision["rows"][0]["state"] == "pending" and not decision["rows"][0]["facts"]
    assert decision["gaps"][0]["action"] == "price"


@pytest.mark.parametrize("field,metric", [("battery", "battery_runtime_socpk_5"), ("charging", "charging_duration_full")])
def test_lab_references_cannot_become_a_recommendation_even_after_filtering(field, metric):
    def lab(pid, duration, version):
        extra = [("system_version", version), ("test_protocol", "controlled protocol"), ("charger_power_w", "60")]
        return dict(evidence("lab_" + pid, pid, duration, "min", "media_report", extra), metric_id=metric)
    pair = run([weight(ONE, 190), weight(TWO, 230), lab(ONE, 300, "A"), lab(TWO, 400, "B")])
    all_items = choose(pair, [field, "carry"])
    assert all_items["status"] == "insufficient"
    assert all(g["action"] == "media" for g in all_items["gaps"])
    assert "40 g" in all_items["tradeoff"] and "100 分钟" not in all_items["tradeoff"]
    only_one = choose(pair, [field], max_weight_g=200)
    assert only_one["status"] == "insufficient"
    assert only_one["rows"][0]["state"] == "pending"
    assert "样机参考" in only_one["rows"][0]["facts"][1]["display"]
    assert len(only_one["gaps"]) == 1
