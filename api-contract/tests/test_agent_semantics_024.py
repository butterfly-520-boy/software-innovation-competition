"""Fixed authored regression matrix: condition semantics, not market-model accuracy."""
import json
from copy import deepcopy
from pathlib import Path
from unittest.mock import Mock
import pytest
from dynamic_backend.purchase_intent import parse_intent,enrich_intent
from dynamic_backend.purchase_followup import continue_intent
from dynamic_backend.contracts import ShoppingIntent
from dynamic_backend.agent_model import ModelFailure

FIXTURE=json.loads((Path(__file__).parent/"fixtures/agent-semantic-024.json").read_text("utf8"))
FIELDS=("budget","min_storage_gb","min_ram_gb","max_weight_g","priorities","excluded")

def check_case(row,initial=parse_intent,continuation=continue_intent):
    before=initial(FIXTURE["prior"])
    previous=deepcopy(before)
    value=continuation(before,row["goal"])[0] if row["mode"]=="continue" else initial(row["goal"])
    expected={**(previous if row["mode"]=="continue" else {}),**row["expected"]}
    if row["mode"]=="continue":
        if before!=previous:return False,value
        if row.get("rollback") and any(value.get(k)!=previous.get(k) for k in FIELDS):return False,value
    passing=bool(value.get("clarifications"))==row["clarify"] and all(value.get(k)==expected[k] for k in FIELDS if k in expected)
    return passing,value

@pytest.mark.parametrize("row",FIXTURE["cases"],ids=lambda row:row["name"])
def test_semantic_matrix(row):
    ok,value=check_case(row)
    ShoppingIntent.model_validate(value)
    assert ok,value

def test_ambiguous_proposed_budget_is_never_inherited_by_a_later_turn():
    first=parse_intent(FIXTURE["prior"])
    proposed,_=continue_intent(first,"预算增加500元，再减少100元，存储改成1TB")
    assert proposed["budget"]=="5000.00" and proposed["min_storage_gb"]==512
    assert proposed["clarifications"]
    answered,_=continue_intent(proposed,"预算改为5300元")
    assert answered["budget"]=="5300.00" and answered["min_storage_gb"]==512
    assert not answered["clarifications"]

def test_ambiguous_field_and_explicit_followup_do_not_silently_drop_other_constraints():
    first=parse_intent("预算5000元，重量不超过220克，运存16GB，存储256GB或512GB，优先轻便")
    assert first["min_storage_gb"] is None and first["clarifications"]
    second,_=continue_intent(first,"存储改成512GB")
    assert second["min_storage_gb"]==512 and second["min_ram_gb"]==16 and second["max_weight_g"]==220
    assert second["budget"]=="5000.00" and second["priorities"]==["carry"] and not second["clarifications"]

def test_one_new_professional_preference_can_be_reordered_without_mutating_prior_turn():
    first=parse_intent("预算5000元，优先续航，其次Hi+最高连拍")
    before=deepcopy(first); result,_=continue_intent(first,"只看4K25p滚动快门，不考虑Hi+最高连拍")
    assert first==before and result["budget"]=="5000.00"
    assert result["priorities"]==["camera_readout"] and "camera_burst" in result["excluded"]

def test_model_assistance_keeps_all_verified_fields_and_cannot_infer_missing_budget():
    goal="预算4500元，存储至少512GB，外出经常找不到插座"
    old=parse_intent(goal)
    valid=Mock(decide=Mock(return_value=("infer_preferences",{"priorities":["battery"]},{},None,{"input_tokens":100})))
    result,_=enrich_intent(old,goal,valid,3)
    assert result=={**old,"priorities":["battery"],"interpretation":"model_assisted"}
    invalid=Mock(decide=Mock(return_value=("infer_preferences",{"priorities":["battery"],"budget":1},{},None,{})))
    with pytest.raises(ModelFailure):enrich_intent(old,goal,invalid,3)
