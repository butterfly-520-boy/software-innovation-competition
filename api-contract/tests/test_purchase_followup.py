"""Continuation scenarios are scripted, not live model evaluation."""
from copy import deepcopy
import pytest
from dynamic_backend.purchase_followup import continue_intent
from dynamic_backend.purchase_intent import parse_intent
from dynamic_backend.contracts import ShoppingIntent

@pytest.fixture
def prior():
    return parse_intent("预算2000元，至少256GB存储，优先续航")

@pytest.mark.parametrize("goal,expected",[
    ("再加500元","2500.00"),("预算再加500","2500.00"),("预算改为3000元","3000.00"),
    ("把预算提高到3100元","3100.00"),("现有预算再加100元","2100.00"),
    ("预算减少300元","1700.00"),("预算加五百元，其他不变","2500.00"),
    ("取消预算上限",None),("预算2000元","2000.00")])
def test_budget_continuation_keeps_other_conditions(prior,goal,expected):
    saved=deepcopy(prior)
    nxt,why=continue_intent(prior,goal)
    ShoppingIntent.model_validate(nxt)
    assert nxt["budget"] == expected and not nxt["clarifications"]
    assert nxt["min_storage_gb"] == 256 and nxt["priorities"] == ["battery"]
    assert prior == saved and "上一轮" in why

@pytest.mark.parametrize("goal",["预算再加500元，再减200元","预算减三千元","取消预算，预算3000元",
                                  "再加100美元","再加500","减200","再加1k","给我优惠点","预算改成3000元左右"])
def test_uncertain_changes_do_not_replace_budget(prior,goal):
    nxt,_=continue_intent(prior,goal)
    assert nxt["clarifications"] and nxt["budget"]==prior["budget"]

def test_explicit_followup_resolves_prior_unknown(prior):
    unclear,_=continue_intent(prior,"这个呢")
    resolved,_=continue_intent(unclear,"预算改为3000元")
    assert not resolved["clarifications"] and resolved["budget"]=="3000.00"

def test_no_budget_for_delta():
    nxt,_=continue_intent(parse_intent("优先续航"),"再加500元")
    assert nxt["budget"] is None and nxt["clarifications"]

def test_explicit_preferences_replace_or_exclude(prior):
    nxt,_=continue_intent(prior,"只看轻便，不看续航")
    assert nxt["priorities"]==["carry"] and nxt["excluded"]==["battery"]
    nxt,_=continue_intent(nxt,"优先续航")
    assert nxt["priorities"][0]=="battery" and not nxt["excluded"]

@pytest.mark.parametrize("goal,wants",[
    ("玩原神","gpu_efficiency"),("剪视频","cpu_efficiency"),
    ("不玩原神",None),("我不剪视频",None),("不打游戏",None)])
def test_scene_hints_are_bounded_and_respect_negation(goal,wants):
    from dynamic_backend.purchase_intent import _hints
    hints=_hints(parse_intent(goal),goal)
    assert (wants in hints) if wants else not hints
