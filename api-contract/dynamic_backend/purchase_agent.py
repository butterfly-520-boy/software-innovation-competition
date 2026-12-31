"""Bounded purchase workflow. The model selects priorities and read plans, never values."""
import json
import time

from .agent_model import ModelFailure
from .contracts import ShoppingDecision, ShoppingIntent
from .discovery import INDEXES
from .purchase_decision import LABEL, decide_purchase
from .purchase_intent import parse_intent, has_semantic_hints, has_specific_hints, enrich_intent
from .common import BackendError
from .jd_observations import rebind
from .purchase_followup import continue_intent
from .agent_evidence import (current_offer, identity_for, supports_media, prior_urls, viable_routes,
                             OFFICIAL_FIELDS, explanation_options, select_explanation, explanation_text, only_manufacturer_references)

LOOKUP = {"media": "discover_media_tests", "official": "discover_official_sources"}
ACTION = {"media": "查询媒体实测", "official": "查找厂商规格", "price": "刷新公开报价"}


def _same_snapshot(result, audit, prices, task):
    run = task["active_run"]["run_id"]
    tag = task["task_id"], task["revision"], run
    return (task["result_is_current"] and result["result_id"] == task["latest_result_id"] == audit["result_id"]
            and all((x["task_id"], x["task_revision"], x["run_id"]) == tag for x in (result, audit, prices)))


def _fingerprint(result):
    return sorted(tuple(sorted((p["product_id"], p.get("variant_id") or "", p["quantity"])
                               for p in a["items"])) for a in result["alternatives"])


def _routes(result, decision, products, task, quotes, known_media=lambda identity: False):
    """Only evidence that can be obtained without a new SKU choice is actionable."""
    alternatives = {a["alternative_id"]: a for a in result["alternatives"]}
    slots = {a["alternative_id"]: i for i, a in enumerate(result["alternatives"], 1)}
    seen = set()
    routes = []
    for gap in decision["gaps"]:
        aid, field, action = gap["alternative_id"], gap["field"], gap["action"]
        items = alternatives[aid]["items"]
        if len(items) != 1 or items[0]["quantity"] != 1 or action not in ACTION:
            continue
        pid = items[0]["product_id"]
        product = products[pid]
        family = (product["brand"], product["category_id"])
        identity = identity_for(product)
        row = next(r for r in decision["rows"] if r["alternative_id"] == aid)
        if row["state"] == "excluded":
            continue
        if action == "price":
            if (row.get("jd_quote") or {}).get("status") in ("usable", "conditional"):
                continue  # public refresh cannot settle personal eligibility
            fresh = any(q["product_id"] == pid and current_offer(q) for q in quotes)
            identities = {(r.get("platform_key"),r.get("external_id")) for r in product.get("identities", [])}
            pages = [d for d in task["source_documents"] if d["source_kind"] == "retailer" and d["source_url"]
                     and (identity.model_key and (d.get("normalized_identity") or {}).get("model_key") == identity.model_key
                          or d.get("external_id") and (d.get("platform_key"),d.get("external_id")) in identities
                          or any(q["product_id"] == pid for q in quotes) and len(result["alternatives"])==1)]
            if fresh or not (pages or family in {("Apple","phone"), ("DJI","camera")}):
                continue
            key = ("refresh",)
        else:
            facts=[f for f in row["facts"] if f["field"] == field]
            if facts and not (action=="media" and only_manufacturer_references(result,aid,facts)):
                continue  # known measured reference/incomplete conditions need human input, not the same request
            if action == "official" and (identity.status != "identified" or family not in INDEXES
                                         or identity.category not in OFFICIAL_FIELDS.get(field,set())):
                continue
            if action == "media" and not supports_media(identity,field):
                if not known_media(identity) or not supports_media(identity,field,has_history=True):
                    continue
            key = (action, pid)
        if key in seen:
            continue
        seen.add(key)
        routes.append(dict(id=f"r{len(routes)+1}", action=action, field=field, pid=pid, slot=slots[aid]))
    return routes


def select_route(model, routes, intent, timeout):
    """Only opaque, per-step identifiers can come back from the model."""
    params = dict(type="object", properties={"route":dict(type="string",enum=[r["id"] for r in routes])},
                  required=["route"], additionalProperties=False)
    tool = dict(type="function", function=dict(name="choose_evidence", parameters=params,
                description="只选择一个最可能影响结论的补查步骤。"))
    # The planning model never receives page descriptions, prices, private documents or raw identifiers.
    mandatory = [name for name, key in [("price","budget"), ("carry","max_weight_g"),
                 ("storage","min_storage_gb"), ("ram","min_ram_gb")] if intent[key] is not None]
    payload = {"硬条件":mandatory, "偏好顺序":intent["priorities"],
               "可选步骤":[{"编号":r["id"], "候选序号":r["slot"], "缺项":r["field"], "工具":ACTION[r["action"]]}
                         for r in routes]}
    messages = [dict(role="system",content="先核对决定资格的硬条件，再按偏好顺序选择补查步骤。只返回编号。"),
                dict(role="user", content=json.dumps(payload, ensure_ascii=False))]
    name, args, _, _, usage = model.decide(messages, [tool], timeout)
    if name != "choose_evidence" or not isinstance(args, dict) or set(args) != {"route"}:
        raise ModelFailure("无效的补查动作")
    route = next((r for r in routes if r["id"] == args["route"]), None)
    if not route:
        raise ModelFailure("补查步骤不属于本轮")
    return route, usage


def interpret_scene(intent, goal, invoke_model):
    """A concrete unresolved use-case cannot degrade into a budget-only recommendation."""
    if intent["clarifications"] or not has_semantic_hints(intent,goal):
        return intent
    needs_specific=has_specific_hints(intent,goal)
    initial=tuple(intent["priorities"])
    candidate=invoke_model()
    chosen=bool(candidate and candidate["interpretation"]=="model_assisted"
                and tuple(candidate["priorities"])!=initial)
    interpreted=candidate or intent
    if needs_specific and not chosen and not interpreted["clarifications"]:
        interpreted["clarifications"].append("具体使用场景尚未确认对应的比较指标；预算等规则只能用于条件核对，不能据此推荐满足该场景的商品。请明确最重视的指标。")
    return interpreted


def run_purchase(executor, job, owner, deadline):
    repo, store = executor.repo, executor.store
    usage, limits = job["usage"], job["limits"]
    tid = job["task_id"]
    model_ok = job["model"]["ready"]

    def checkpoint():
        return executor.checkpoint(job, owner, deadline)

    def commit():
        checkpoint()
        if not store.save(job):
            checkpoint()  # cancelled or expired while waiting for a read
            raise BackendError(409, "AGENT_STOPPED", "任务已停止")

    def announce(name, message, args=None, status="completed"):
        executor.event(job, name, args or {}, message, status)
        commit()

    def invoke(name, operation):
        nonlocal model_ok
        if usage["model_calls"] >= limits["model_calls"]:
            return None
        usage["model_calls"] += 1
        commit()
        try:
            value, tokens = operation(max(.001, deadline-time.monotonic()))
            checkpoint()
            for unit in ("input_tokens", "output_tokens"):
                usage[unit] += max(0, int(tokens.get(unit, 0)))
            return value
        except (ModelFailure, ValueError, TypeError, KeyError):
            model_ok = False
            announce(name, "模型未返回可验证的选择，保留已核实的规则结果。", status="failed")
            return None

    def snapshot():
        task = checkpoint()
        result = repo.get_result(owner, tid, job["current_result_id"])
        audit = repo.get_audit(owner, tid, job["current_result_id"])
        prices = repo.price_report(owner, tid)
        if not _same_snapshot(result, audit, prices, task):
            executor.stop(job,"superseded","候选或资料版本已变化，请重新查看当前对比。")
        return task, result, audit, prices["quotes"]

    task, result, audit, quotes = snapshot()
    budget = task["constraints"].get("budget") or {}
    use_budget = budget.get("currency") == "CNY" and budget.get("basis") != "incremental_spend"
    continuation = ""
    if job.get("previous_job_id"):
        intent, continuation = continue_intent(job["previous_intent"], job["goal"])
    else:
        intent = parse_intent(job["goal"], budget.get("amount") if use_budget else None)
    if budget and not use_budget:
        intent["clarifications"].append("任务预算涉及其他币种或增购差额，请先确认人民币总预算。")
    intent = interpret_scene(intent, job["goal"], lambda:
        invoke("infer_preferences", lambda timeout:
               enrich_intent(intent, job["goal"], executor.model, timeout)) if model_ok else None)
    intent = ShoppingIntent.model_validate(intent).model_dump(mode="json")
    text = "、".join(LABEL[f] for f in intent["priorities"]) or "只核对明确条件"
    announce("interpret_goal", ("模型辅助理解" if intent["interpretation"] == "model_assisted" else "规则解析")
             + " · " + text + (" · " + continuation if continuation else ""))
    confirmed = job.get("jd_quotes", [])
    decision = decide_purchase(result, audit, quotes, intent, jd_quotes=confirmed)
    initial = _fingerprint(result)
    before = {(g["alternative_id"],g["field"]) for g in decision["gaps"]}
    announce("compare_candidates", f"核对了 {len(decision['rows'])} 个方案，发现 {len(before)} 个影响选购的缺项。")
    products = {p["product_id"]:repo.get_product(owner,p["product_id"])
                for a in result["alternatives"] for p in a["items"]} if before else {}
    history = {}
    def known_media(identity):
        if identity.model_key not in history:
            history[identity.model_key] = bool(prior_urls(executor.backend, owner, tid, identity))
        return history[identity.model_key]
    routes = _routes(result, decision, products, task, quotes, known_media) if before else []
    follow_up = ""
    exhausted = False
    while routes and model_ok:
        if (usage["model_calls"] >= limits["model_calls"] or usage["source_reads"] >= limits["source_reads"]
                or usage["tool_calls"] >= limits["tool_calls"]):
            exhausted = True
            break
        route = invoke("choose_evidence", lambda timeout: select_route(executor.model, viable_routes(routes, intent), intent, timeout))
        if not route:
            break
        routes.remove(route)
        action, pid = route["action"], route["pid"]
        announce("choose_evidence", f"模型选择为候选 {route['slot']} {ACTION[action]}，核实{LABEL[route['field']]}。",
                 {"field": route["field"], "action": action})
        if action in LOOKUP:
            name = LOOKUP[action]
            usage["tool_calls"] += 1
            commit()
            try:
                outcome = executor.execute_tool(job, owner, name, {"product_id":pid}, deadline)
            except ModelFailure:
                announce(name, "公开来源暂时不可用，保留原有证据。", status="failed")
                continue
            announce(name, outcome["message"], {"product_id":pid})
            if not outcome.get("found"):
                continue
            if usage["tool_calls"] >= limits["tool_calls"]:
                exhausted = True
                break
        else:
            usage["source_reads"] += 1
        # Re-run the existing source pipeline once. Never append a model-selected URL as a product.
        if usage["analysis_updates"] >= 1:
            exhausted = True
            break
        usage["tool_calls"] += 1
        job["shopping"] = None
        announce("recheck", "启动一次原任务刷新，重新校验商品、配置与证据版本。")
        priority = {"priority_product_id":pid,"priority_kind":action} if identity_for(products[pid]).status=="identified" else {}
        outcome = executor.execute_tool(job, owner, "refresh_analysis", priority, deadline)
        announce("refresh_analysis", outcome["message"])
        task, result, audit, quotes = snapshot()
        decision = decide_purchase(result, audit, quotes, intent, jd_quotes=rebind(result, confirmed))
        if initial != _fingerprint(result):
            decision = decide_purchase(result, audit, quotes, {**intent, "clarifications":["刷新后候选发生变化。"]})
            intent["clarifications"].append("刷新后型号或配置发生变化，请确认候选再比较。")
            follow_up = "已停止沿用原来的排序。"
        else:
            after = {(g["alternative_id"],g["field"]) for g in decision["gaps"]}
            follow_up = f"已刷新一次。缺项从 {len(before)} 项变为 {len(after)} 项。"
            if after:
                follow_up += "剩余缺项仍可能改变结论，没有把目录命中当成实测。"
            if any(row["state"]=="excluded" for row in decision["rows"]):
                follow_up += "因硬条件排除的方案不参与余下偏好比较；缺项减少不等于其证据补齐。"
        announce("recompute", follow_up)
        break

    if decision["gaps"] and not follow_up:
        follow_up = ("已到补查额度上限，保留当前证据。" if exhausted else
                     "没有取得新增资料，请按缺项补充。" if model_ok else "模型不可用，本轮未自动更新资料。")
    if not model_ok and not follow_up:
        follow_up = "模型未就绪，本次仅按规则筛选。"
    explanation_source = "rules"
    explanation_refs = []
    options = explanation_options(decision, intent, result)
    if (len(options) >= 2 and model_ok and usage["model_calls"] < limits["model_calls"]
            and usage["tool_calls"] < limits["tool_calls"] and deadline-time.monotonic() > .5):
        option = invoke("choose_explanation", lambda timeout:
                        select_explanation(executor.model, options, decision, timeout))
        if option:
            explanation_source = "model_selected"
            explanation_refs = option["refs"]
            usage["tool_calls"] += 1
            announce("choose_explanation", "模型从本轮可追溯事实中选择解释重点；未更改推荐结果。",
                     {"field":option["field"],"reason":option["id"]})
            focus = explanation_text(option,LABEL[option["field"]])
            follow_up += (" " if follow_up else "") + focus
    if decision["status"] == "clarify":
        job["requests"] = intent["clarifications"] or [decision["summary"]]
    else:
        job["requests"] = [g["message"] for g in decision["gaps"][:6]]
    checkpoint()
    if continuation:
        follow_up = continuation + "上一轮需求已按本轮资料重新核对。 " + follow_up
    job["shopping"] = ShoppingDecision.model_validate(
        dict(**decision, intent=intent, result_id=result["result_id"], follow_up=follow_up,
             explanation_source=explanation_source, explanation_evidence_refs=explanation_refs)
    ).model_dump(mode="json")
    terminal = "budget_exhausted" if exhausted else "needs_input" if job["requests"] else "completed"
    executor.stop(job, terminal, decision["summary"][:500])
