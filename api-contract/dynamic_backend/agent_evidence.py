"""Server-owned evidence capabilities and bounded, non-generative explanation choices."""
import json
from datetime import datetime, timezone

from .agent_model import ModelFailure
from .independent_lab_discovery import IndependentLabDiscovery
from .public_review_reuse import prior_review_urls
from .price_data import fresh_at, validity
from .category_specs import FIELDS as MANUFACTURER
from .identification import identify, Identity
import re

LAB_DIRECTORY_FAMILIES = {("Apple", "tablet"), ("Apple", "laptop"), ("Sony", "camera")}
MEDIA_FIELDS = {
    "phone": {"battery", "charging", "cpu_efficiency", "gpu_efficiency"},
    "headphones": {"battery"},
    "laptop": {"battery"},
    "tablet": {"battery"},
    "watch": {"charging"},
    "camera": {"camera_readout"},
}
OFFICIAL_FIELDS = {
    "carry": {"phone", "laptop", "tablet", "headphones", "watch", "camera"},
    "display_refresh": {"tablet", "phone"},
    "display_sdr": {"tablet"},
    "display_density": {"phone", "tablet", "laptop", "watch"},
    "camera_burst": {"camera"},
    "memory_bandwidth": {"laptop", "tablet"},
    "cpu_efficiency": {"phone"}, "gpu_efficiency": {"phone"},
}


def identity_for(product):
    profile=product.get("normalized_identity")
    if isinstance(profile,dict):
        # ProductCatalog wire profile has already been checked against persisted source identity.
        return Identity(**profile)
    title=product.get("model")
    if product.get("brand")=="Apple" and isinstance(title,str):
        # The project canonical iPad display name already encodes both the size and chip.
        title=re.sub(r"^(iPad (?:Air|Pro) \d{1,2}(?:\.\d+)?) (M\d+(?: (?:Pro|Max|Ultra))?)$",r"\1 英寸 \2",title)
    return identify(title, brand=product.get("brand"), category=product.get("category_id"))


def prior_urls(backend, owner, task_id, identity):
    if identity.status != "identified" or identity.category not in {"watch", "laptop", "tablet", "camera"}:
        return []
    # Only this guest's previously verified public article pointers. The refresh
    # pipeline will fetch the page again; no old evidence/values are reused.
    return prior_review_urls(backend.repo.engine, owner, task_id, identity.model_key)


def supports_media(identity, field, has_history=False):
    if identity.status != "identified" or field not in MEDIA_FIELDS.get(identity.category, set()):
        return False
    return (identity.category in {"phone", "headphones"}
            or (identity.brand, identity.category) in LAB_DIRECTORY_FAMILIES or has_history)


def discover_media(backend, owner, task_id, identity):
    """Read only documented providers. Return article URLs, not claims that a gap is solved."""
    if identity.status != "identified":
        return [], "型号尚未唯一确认，不能查找其他设备的测评。"
    if identity.category == "phone":
        sources, _ = backend.socpk.discover(identity)
        return [source.url for source in sources], f"公开整机测试表匹配到 {len(sources)} 个候选来源；正文与条件须重新核验。"
    if identity.category == "headphones":
        result = backend.media_discovery.discover(identity)
        return result.candidates, result.message
    if (identity.brand, identity.category) in LAB_DIRECTORY_FAMILIES:
        result = IndependentLabDiscovery(backend.fetch_index).discover(identity)
        if result.candidates:
            return result.candidates, result.message
        # A directory miss does not mean the source was measured, and a prior
        # article is never numeric evidence until it is fetched again.
        links = prior_urls(backend, owner, task_id, identity)
        if links:
            return links, "公开目录未找到可用文章；找到本游客曾核验的公开原文链接，须由本轮刷新重新取数。"
        return [], result.message
    links = prior_urls(backend, owner, task_id, identity)
    if links:
        return links, "找到本游客曾核验的同型号公开文章链接；本轮需重新读取正文，并核对销售配置。"
    return [], "该类当前没有可用的公开自动发现或已核验原文线索，请提供精确同型号测评链接。"


def only_manufacturer_references(result, aid, facts):
    """Official runtime claims leave independent measurements genuinely missing."""
    keys={(r["evidence_id"],r["version"]) for fact in facts for r in fact.get("evidence_refs",[])}
    if not keys:
        return False
    supported=set()
    for block in result.get("blocks",[]):
        if block.get("type")!="metric_comparison" or block.get("metric_id") not in MANUFACTURER:
            continue
        for item in block.get("data",[]):
            if item.get("alternative_id")!=aid:
                continue
            basis=item.get("basis",{})
            supported.update((r["evidence_id"],r["version"]) for r in basis.get("refs",basis.get("input_refs",[])))
    return keys.issubset(supported)


def current_offer(quote, now=None):
    """A cached freshness label is not ongoing freshness or personal eligibility."""
    now = now or datetime.now(timezone.utc)
    try:
        return (quote.get("freshness") == "fresh_snapshot" and quote.get("selection") == "single_offer"
                and fresh_at(datetime.fromisoformat(quote["collected_at"]), now)
                and validity(quote, now) == "single_offer")
    except (ValueError, KeyError, TypeError):
        return False


def hard_fields(intent):
    return {field for field, key in (("price", "budget"), ("carry", "max_weight_g"),
                 ("storage", "min_storage_gb"), ("ram", "min_ram_gb")) if intent.get(key) is not None}


def viable_routes(routes, intent):
    """If a pending hard-condition action is executable, do not let model spend that turn on preference tuning."""
    mandatory = [r for r in routes if r["field"] in hard_fields(intent)]
    return mandatory or routes


def explanation_options(decision, intent, result):
    """Every option cites the current, displayed facts; choose emphasis, not a different outcome.

    A rule summary stays intact. No numeric or qualitative claims can be emitted by a model.
    """
    declared = {(r["evidence_id"], r["version"]) for r in result["evidence_refs"]}
    options = []
    rows = decision["rows"]
    if decision["status"] == "clarify":
        return []
    fields = list(dict.fromkeys([*hard_fields_in_order(intent), *intent["priorities"]]))
    for field in fields:
        samples, refs = [], {}
        for row in rows:
            for fact in row["facts"]:
                if fact["field"] != field:
                    continue
                keys = [(r["evidence_id"], r["version"]) for r in fact["evidence_refs"]]
                if not keys or any(k not in declared for k in keys):
                    continue
                for k,r in zip(keys, fact["evidence_refs"]):
                    refs[k] = r
                samples.append({"slot": rows.index(row)+1, "state": row["state"],
                                "display": fact["display"]})
        if not samples:
            continue
        pending = sum(g["field"] == field for g in decision["gaps"])
        options.append({"id": f"e{len(options)+1}", "field": field, "samples": samples,
                        "pending": pending, "refs": list(refs.values())})
    return options


def hard_fields_in_order(intent):
    return [field for field in ("price","storage","ram","carry") if field in hard_fields(intent)]


def select_explanation(model, options, decision, timeout):
    """Return only the opaque option ID; server owns details, refs and wording."""
    tool = dict(type="function", function=dict(name="choose_explanation",
        description="只选择一个已有证据的解释重点，不修改推荐。",
        parameters=dict(type="object", properties={"reason":dict(type="string",enum=[r["id"] for r in options])},
                        required=["reason"],additionalProperties=False)))
    payload={"结论状态":decision["status"],"解释选项":[
        {"编号":r["id"],"字段":r["field"],"有证据的候选":[{"序号":s["slot"],"状态":s["state"]} for s in r["samples"]],
         "该项剩余缺口":r["pending"]} for r in options]}
    messages=[dict(role="system",content="只在证据支持的选项中选择最有助于用户理解当前结论的一项。不能改变结果，不生成商品、价格或其他文字。"),
              dict(role="user",content=json.dumps(payload,ensure_ascii=False))]
    name,args,_,_,usage=model.decide(messages,[tool],timeout)
    if name!="choose_explanation" or not isinstance(args,dict) or set(args)!={"reason"}:
        raise ModelFailure("无效的解释选择")
    option=next((r for r in options if args["reason"]==r["id"]),None)
    if option is None:
        raise ModelFailure("解释不属于本轮可引用事实")
    return option,usage


def explanation_text(option, label):
    values = "；".join(f"候选{s['slot']}（{ {'eligible':'条件通过','excluded':'已排除','pending':'待核实'}[s['state']] }）：{s['display']}"
                      for s in option["samples"])
    caveat = "该项尚有缺口，不能改变待核实结论。" if option["pending"] else "这些是已绑定本轮的具体记录，不替代总体结论。"
    return f"重点证据 · {label}：{values}。{caveat}"
