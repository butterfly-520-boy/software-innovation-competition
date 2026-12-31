"""Confirmed device quotes at the shopping decision boundary; all input is synthetic."""
from datetime import timedelta

import pytest
from pydantic import ValidationError

from dynamic_backend.common import BackendError
from dynamic_backend.contracts import AgentStart, ShoppingDecision
from dynamic_backend.jd_observations import rebind, validate_bindings
from dynamic_backend.purchase_decision import decide_purchase
from dynamic_backend.purchase_intent import parse_intent
from test_purchase_decision import NOW, ONE, TWO, run, spec


def example(pid, **changes):
    return dict(alternative_id="alt_" + pid, product_id=pid, variant_id=None,
                amount="2000.00", kind="页面标价", observed_at=NOW.isoformat(),
                storage_gb=256, ram_gb=12, confirmed=True) | changes


def checkout(*quotes, goal="预算2000元"):
    result, audit = run([spec(ONE, 256), spec(TWO, 256)])
    request = AgentStart.model_validate(dict(result_id=result["result_id"], mode="purchase",
                                             goal=goal, jd_quotes=list(quotes)))
    intent = parse_intent(goal)
    result_data = decide_purchase(result, audit, [], intent, now=NOW,
                                  jd_quotes=request.model_dump(mode="json")["jd_quotes"])
    return ShoppingDecision.model_validate(dict(**result_data, result_id=result["result_id"],
                                                intent=intent, follow_up=""))


def test_exact_budget_uses_confirmed_observation_not_manufactured_evidence():
    verdict = checkout(example(ONE), example(TWO, amount="2000.01"))
    assert verdict.status == "recommend"
    assert [r.state for r in verdict.rows] == ["eligible", "excluded"]
    assert all(r.jd_quote.status == "usable" and not r.facts for r in verdict.rows)


@pytest.mark.parametrize("kind", ["券后价", "会员价", "新人价", "到手价", "补贴后价"])
def test_personal_offer_needs_user_not_public_price_refresh(kind):
    verdict = checkout(example(ONE, kind=kind, amount="1000.00"), example(TWO))
    assert verdict.status == "insufficient" and verdict.rows[0].state == "pending"
    assert verdict.rows[0].jd_quote.status == "conditional"
    assert "资格" in verdict.summary and "公开标价" not in verdict.summary
    gap, = verdict.gaps
    assert (gap.field, gap.action) == ("price", "ask")
    assert "资格" in gap.message


@pytest.mark.parametrize("age,status,state", [
    (300, "usable", "excluded"), (300.000001, "expired", "pending"),
    (-0.000001, "expired", "pending"),
])
def test_stale_and_future_device_prices_cannot_exclude(age, status, state):
    q = example(ONE, amount="2000.01", observed_at=(NOW - timedelta(seconds=age)).isoformat())
    row = checkout(q, example(TWO)).rows[0]
    assert (row.jd_quote.status, row.state) == (status, state)


def test_different_storage_cannot_exclude_and_old_quote_cannot_bind_another_variant():
    q = example(ONE, storage_gb=512, amount="2000.01")
    row = checkout(q, example(TWO)).rows[0]
    assert (row.jd_quote.status, row.state) == ("unverified", "pending")
    result, _ = run([spec(ONE, 256), spec(TWO, 256)])
    with pytest.raises(BackendError) as exc:
        validate_bindings(result, [dict(q, variant_id="another_variant")])
    assert exc.value.code == "JD_QUOTE_MISMATCH"
    result["alternatives"][0]["alternative_id"] = "replacement"
    assert rebind(result, [q]) == [dict(q, alternative_id="replacement")]
    result["alternatives"][0]["items"][0]["variant_id"] = "other"
    assert rebind(result, [q]) == []


@pytest.mark.parametrize("extra", [{"confirmed": False}, {"confirmed": 1}, {"confirmed": "true"}])
def test_explicit_boolean_confirmation_required(extra):
    with pytest.raises(ValidationError):
        checkout(example(ONE, **extra))


def test_legacy_job_and_duplicate_quote_contract():
    old = AgentStart.model_validate({"result_id": "result_id"})
    assert not old.jd_quotes and old.mode == "audit"
    with pytest.raises(ValidationError):
        checkout(example(ONE), example(ONE))
    with pytest.raises(ValidationError):
        AgentStart.model_validate({"result_id": "result_id", "jd_quotes": [example(ONE)]})