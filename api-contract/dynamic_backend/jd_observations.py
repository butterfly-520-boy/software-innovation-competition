"""Only a user-confirmed observation belongs to a shopping job, never to the public catalogue."""
from datetime import datetime

from .common import BackendError
from .identification import capacity_attributes
from .price_data import fresh_at

STANDARD = {"页面标价", "页面显示价"}


def _binding(alt):
    items = alt["items"]
    if len(items) != 1 or items[0]["quantity"] != 1:
        return None
    return items[0]["product_id"], items[0].get("variant_id")


def validate_bindings(result, observations):
    bindings = {alt["alternative_id"]: _binding(alt) for alt in result["alternatives"]}
    for item in observations:
        if bindings.get(item["alternative_id"]) != (item["product_id"], item["variant_id"]):
            raise BackendError(422, "JD_QUOTE_MISMATCH", "京东读数不属于这份结果的商品和配置，请重新选择。")


def rebind(result, observations):
    """After a refresh, a generated alternative ID may change; never match by row or title."""
    by_identity = {}
    for alt in result["alternatives"]:
        by_identity.setdefault(_binding(alt), []).append(alt["alternative_id"])
    fresh = []
    for item in observations:
        ids = by_identity.get((item["product_id"],item["variant_id"]), [])
        if len(ids) == 1:
            fresh.append({**item, "alternative_id": ids[0]})
    return fresh


def check_observation(alt, item, values, now):
    def checked(status, note):
        return dict(item, status=status, note=note)

    if (item["alternative_id"] != alt["alternative_id"] or
            _binding(alt) != (item["product_id"], item["variant_id"]) or item["confirmed"] is not True):
        raise ValueError("Mismatched device observation")
    if not fresh_at(datetime.fromisoformat(item["observed_at"]), now):
        return checked("expired", "读数已超过五分钟或设备时钟有偏差，未用来筛选。")
    named = capacity_attributes(alt["label"])
    for field in ("storage", "ram"):
        key = field + "_gb"
        actual = item[key]
        capacity = values[field]
        if named.get(field + "_status") == "ambiguous":
            return checked("unverified", "候选包含多个配置，请先选定一个版本。")
        expected = {int(named[key])} if key in named else set()
        if capacity and capacity.threshold_ok:
            expected.add(int(capacity.amount))
        if expected and expected != {actual}:
            return checked("unverified", "本机读数与候选的容量或运存不一致，未用来筛选。")
    if item["kind"] not in STANDARD:
        return checked("conditional", "该金额涉及个人优惠条件，资格和结算金额未知，不能据此判断是否超预算。")
    return checked("usable", "仅按你确认的京东页面标价核对预算，商品版本和结算条件仍需确认。")
