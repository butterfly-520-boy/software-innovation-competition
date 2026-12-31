"""Controlled Chinese goals and a scripted preference tool, independent of the live provider."""
from copy import deepcopy
import json
from unittest.mock import Mock

import pytest

from dynamic_backend.agent_model import ModelFailure
from dynamic_backend.contracts import ShoppingIntent
from dynamic_backend.purchase_intent import enrich_intent, has_semantic_hints, parse_intent


def parsed(text, budget=None):
    result = parse_intent(text, budget)
    ShoppingIntent.model_validate(result)
    assert result["interpretation"] == "rules"
    return result


@pytest.mark.parametrize("text,priorities", [
    ("经常出差，优先续航，其次轻便", ["battery", "carry"]),
    ("每天通勤，优先轻便，其次充电速度", ["carry", "charging"]),
    ("至少要 256GB 存储，优先价格低，其次续航", ["price", "battery"]),
    ("价格与轻便都看，最重要的是续航", ["battery", "price", "carry"]),
    ("快充次要，续航第一", ["battery", "charging"]),
])
def test_preferences_keep_explicit_order(text, priorities):
    result = parsed(text)
    assert result["priorities"] == priorities
    assert not result["clarifications"]
    if "256" in text:
        assert result["min_storage_gb"] == 256


@pytest.mark.parametrize("text,expected", [
    ("预算六千五", "6500.00"), ("价格控制在五千二百元以内", "5200.00"),
    ("最多花 6.5k", "6500.00"), ("预算 ６，５９９．９０ 元", "6599.90"),
    ("不超过0.8万元", "8000.00"), ("预算￥5999", "5999.00"),
    ("预算6000，256GB起", "6000.00"), ("预算 6,000，256GB 起", "6000.00"),
])
def test_budget_is_exact_and_does_not_imply_lowest_price(text, expected):
    result = parsed(text)
    assert result["budget"] == expected
    assert not result["priorities"] and not result["clarifications"]
    if "256" in text:
        assert result["min_storage_gb"] == 256


@pytest.mark.parametrize("text,storage,ram,weight", [
    ("至少 12GB + 512 GB，重量不超过 200g", 512, 12, 200),
    ("预算六千，16+1T，机身重量控制在0.2公斤", 1024, 16, 200),
    ("机身存储不少于 256G，运行内存至少十六个G，重量不要超过180克", 256, 16, 180),
    ("至少 1TB，运存 12G，轻于二百克", 1024, 12, 199),
    ("12GB RAM + 256GB存储，重量上限 210 克", 256, 12, 210),
    ("16GB运存，存储至少512GB，机身不大于200克", 512, 16, 200),
])
def test_thresholds_are_separate_from_soft_priorities(text, storage, ram, weight):
    result = parsed(text)
    assert (result["min_storage_gb"], result["min_ram_gb"], result["max_weight_g"]) == (storage, ram, weight)
    assert not result["priorities"] and not result["clarifications"]


@pytest.mark.parametrize("text,ignored", [
    ("不考虑价格和快充，优先续航", ["price", "charging"]),
    ("价格、快充都无所谓，我只在乎续航", ["price", "charging"]),
    ("不在乎重量但很看重续航", ["carry"]),
    ("不想频繁充电，快充不重要", ["charging"]),
    ("不考虑拍照，我只要续航", []),
])
def test_negative_preferences_remain_excluded(text, ignored):
    result = parsed(text)
    assert result["excluded"] == ignored
    assert result["priorities"] == ["battery"]
    assert not result["clarifications"]


@pytest.mark.parametrize("text", [
    "预算五六千", "预算 5000 到 6000 元", "预算 5000 左右", "预算 800 美元",
    "预算6000，预算七千", "预算5000.123元", "预算1000000000000元",
    "预算6000，续航至少10小时", "重量不超过200克，重量上限180克",
    "不考虑快充，快充最重要", "更重视拍照和续航", "只要256GB", "不要128G",
])
def test_unsupported_ambiguous_or_inconsistent_requirements_ask_first(text):
    assert parsed(text)["clarifications"]


def test_task_budget_is_not_silently_overridden():
    assert parsed("优先轻便", "5200")["budget"] == "5200.00"
    assert parsed("预算5200元，优先轻便", "5200.00")["budget"] == "5200.00"
    conflict = parsed("预算5000元，优先轻便", "5200")
    assert conflict["budget"] is None and conflict["clarifications"]


@pytest.mark.parametrize("text", ["预算1万2，续航好", "预算6千5，优先快充", "预算四到五千，优先价格"])
def test_unclear_budget_must_never_be_truncated_to_one_digit(text):
    result = parsed(text)
    assert result["budget"] is None and result["clarifications"]


def test_do_not_expand_only_preference_using_context():
    goal = "只看续航，常出差，快充不是刚需"
    result = parsed(goal)
    assert result["priorities"] == ["battery"] and result["excluded"] == ["charging"]
    assert not has_semantic_hints(result,goal)


def test_config_pair_label_does_not_create_an_extra_preference():
    result = parsed("内存12+256，优先续航，希望轻一点")
    assert (result["min_ram_gb"],result["min_storage_gb"]) == (12,256)
    assert result["priorities"] == ["battery","carry"]


def test_numeric_minimum_for_a_day_needs_confirmation():
    assert parsed("续航至少一天，优先价格")["clarifications"]


def test_weight_ceiling_in_grams_does_not_replace_storage():
    result = parsed("至少要256GB存储，12GB运行内存以上，200g以下，越轻越好")
    assert (result["min_storage_gb"], result["min_ram_gb"], result["max_weight_g"]) == (256,12,200)
    assert not result["clarifications"]


def test_do_not_turn_phone_names_mobile_data_and_cloud_storage_into_limits():
    result = parsed("比较 iPhone 17 Pro 和 16 Pro，5G手机，送200G流量和1TB云空间，优先轻便")
    assert all(result[k] is None for k in ("budget","min_storage_gb","min_ram_gb","max_weight_g"))
    assert result["priorities"] == ["carry"]


def tool(arguments, name="infer_preferences"):
    return Mock(decide=Mock(return_value=(name, arguments, {}, None, {"input_tokens": 23})))


def test_power_bank_hint_is_not_a_fast_charging_preference():
    goal = "预算六千，256GB 起，常出差想少带充电宝"
    intent = parsed(goal)
    assert intent["budget"] == "6000.00" and intent["min_storage_gb"] == 256
    assert intent["priorities"] == []
    assert has_semantic_hints(intent, goal)
    before = deepcopy(intent)
    model = tool({"priorities": ["battery"]})
    result, usage = enrich_intent(intent, goal, model, 10)
    assert usage == {"input_tokens": 23}
    assert result == {**before, "priorities": ["battery"], "interpretation": "model_assisted"}
    assert intent == before
    messages, definitions, timeout = model.decide.call_args.args
    assert timeout == 10 and len(definitions) == 1
    assert set(json.loads(messages[1]["content"])["可选"]) == {"battery"}


def test_assisted_preferences_follow_user_priorities_and_respect_negation():
    goal = "优先快充，不考虑重量，出差经常找不到插座"
    intent = parsed(goal)
    model = tool({"priorities": ["battery"]})
    result, _ = enrich_intent(intent, goal, model, 8)
    assert result["priorities"] == ["charging", "battery"]
    assert result["excluded"] == ["carry"]
    assert set(model.decide.call_args.args[1][0]["function"]["parameters"]
               ["properties"]["priorities"]["items"]["enum"]) == {"battery"}


@pytest.mark.parametrize("name,args", [
    ("other", {"priorities":["battery"]}),
    ("infer_preferences", {"priorities":["price"]}),
    ("infer_preferences", {"priorities":["carry"]}),
    ("infer_preferences", {"priorities":["battery","battery"]}),
    ("infer_preferences", {"priorities":["battery"], "budget":"0.01"}),
    ("infer_preferences", {"priorities":["battery"], "url":"https://example.invalid"}),
    ("infer_preferences", {"priorities":[None]}),
    ("infer_preferences", {"priorities":"battery"}),
    ("infer_preferences", {}),
])
def test_model_cannot_add_unrequested_constraints_or_unauthorized_actions(name, args):
    goal = "出差找不到插座，不看重量"
    with pytest.raises(ModelFailure):
        enrich_intent(parsed(goal), goal, tool(args, name), 5)


def test_no_hints_no_model_call_and_timeout_prevents_inference():
    model = Mock()
    goal = "预算六千，至少256GB，优先轻便"
    intent = parsed(goal)
    assert not has_semantic_hints(intent, goal)
    assert enrich_intent(intent, goal, model, 10) == (intent, {})
    with pytest.raises(ModelFailure):
        enrich_intent(parsed("经常出差"), "经常出差", model, 0)
    model.decide.assert_not_called()


@pytest.mark.parametrize("goal,preferred", [
    ("出差时不方便带充电宝", "battery"),
    ("每天通勤，背包重", "carry"),
])
def test_a_specific_need_beats_incidental_scene(goal,preferred):
    base=parsed(goal)
    # A generic location is excluded in advance. Even if the model emits a
    # well-formed list containing it, the result is rejected, not silently rewritten.
    with pytest.raises(ModelFailure):
        enrich_intent(base,goal,tool({"priorities":["carry","battery"]}),10)
    value,_=enrich_intent(base,goal,tool({"priorities":[preferred]}),10)
    assert value["priorities"]==[preferred]


def test_commute_does_not_add_unrequested_metrics_to_an_explicit_comparison():
    goal = "每天通勤，优先轻便，其次充电速度"
    assert not has_semantic_hints(parsed(goal),goal)
    goal = "每天通勤，优先轻便，路上找不到插座"
    assert has_semantic_hints(parsed(goal),goal)

def test_specific_hint_helper_distinguishes_incidental_context_and_negation():
    from dynamic_backend.purchase_intent import has_specific_hints
    for goal in ("耳机出差一整天找不到插座","要编译代码","编译大型软件","编译本地工程","软件编译","内屏文字颗粒感"):
        assert has_specific_hints(parsed(goal),goal)
    for goal in ("常出差","上课","不玩原神","学习编译原理","优先续航，常出差"):
        assert not has_specific_hints(parsed(goal),goal)


def test_model_abstention_on_concrete_need_does_not_become_an_unrelated_recommendation():
    goal="耳机出差一整天找不到插座"
    base=parsed(goal)
    value,_=enrich_intent(base,goal,tool({"priorities":[]}),10)
    assert not value["priorities"] and value["clarifications"]
    assert not base["clarifications"]

@pytest.mark.parametrize("goal,key",[
    ("重量不超过220","max_weight_g"),("重量上限220","max_weight_g"),
    ("运存至少16","min_ram_gb"),("存储至少256","min_storage_gb"),
    ("刷新率120Hz",None),("统一内存带宽120GB/s",None),("Hi+最高连拍11fps",None)])
def test_unitless_or_unsupported_numeric_requirements_never_become_another_field(goal,key):
    result=parsed(goal)
    assert result["budget"] is None and result["clarifications"]
    if key:assert result[key] is None
