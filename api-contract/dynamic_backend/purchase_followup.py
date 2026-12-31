"""Bounded continuation of an already validated shopping intent.

Prior jobs are read by the server, never supplied as client-authored intent.
Only explicit new numbers replace hard constraints, including relative budgets.
A follow-up never copies price observations or old evidence.
"""
import re
from copy import deepcopy
from decimal import Decimal

from .purchase_intent import _normalize, _money, _SPLIT, parse_intent, has_semantic_hints

LIMITS = {
    "budget": "预算",
    "min_storage_gb": "最低存储",
    "min_ram_gb": "最低运存",
    "max_weight_g": "重量上限",
}
_DELTA_WORD = r"增加|加大|提高|上调|加|减少|降低|下调|减"
_DELTA = re.compile(rf"(?:如果|要是|那么|那)?(?:我)?(?:把)?(?:现有|当前|原有)?(?:预算)?(?:再)?(?:想|可以)?(?:再)?(?:({_DELTA_WORD}))"
                    r"(?:预算)?(\d+(?:\.\d+)?)(元|块钱?|人民币)?(?:的)?(?:预算)?(?:呢|可以吗|怎么样|如何|好吗)?$")
_CLEAR = {
    "budget": r"(?:取消|不设|不限|不再限制|没有)(?:人民币)?预算(?:上限)?|预算不限",
    "min_storage_gb": r"(?:不再限制|不限|取消)(?:最低)?(?:存储|机身存储|容量)(?:要求)?",
    "min_ram_gb": r"(?:不再限制|不限|取消)(?:最低)?(?:运存|运行内存)(?:要求)?",
    "max_weight_g": r"(?:不再限制|不限|取消)(?:最大)?(?:重量|重量上限)(?:要求)?",
}


def _money_update(previous, clause, questions):
    hit = _DELTA.fullmatch(clause)
    if not hit:
        return None
    if previous is None:
        questions.append("上一轮没有预算上限，请直接给出新的人民币预算。")
        return None
    direction = -1 if hit[1] in {"减少", "降低", "下调", "减"} else 1
    value = Decimal(previous) + direction * Decimal(hit[2])
    result = _money(value)
    if result is None or value <= 0:
        questions.append("修改后的预算必须是正数，请重新确认。")
    return result if value > 0 else None


def continue_intent(previous, goal):
    text = _normalize(goal)
    intent = deepcopy(previous)
    fresh_text, deltas, cleared = [], [], set()
    local_questions = []
    changed = set()
    for clause in _SPLIT.split(text):
        if clause in {"其他不变", "其它不变", "其余不变"}:
            continue
        if not clause:
            continue
        if _DELTA.fullmatch(clause):
            update = _money_update(intent["budget"], clause, local_questions)
            if update is not None:
                deltas.append(update)
            continue
        matched = [key for key, pattern in _CLEAR.items() if re.fullmatch(pattern, clause)]
        if matched:
            cleared.update(matched)
            continue
        absolute = re.fullmatch(r"(?:把|将)?预算(?:上限)?(?:改为|改成|调整到|提高到|增加到|上调至|降到|降低至|调整为|设为|改到)(\d+(?:\.\d+)?)(元|块钱?|人民币)?", clause)
        fresh_text.append("预算" + absolute[1] + "元" if absolute else clause)
    fresh = parse_intent("，".join(fresh_text))
    if len(deltas) > 1 or (deltas and (fresh["budget"] is not None or "budget" in cleared)):
        local_questions.append("本轮有多个预算修改，请确认唯一的预算上限。")
        deltas.clear()
        fresh["budget"] = None
        cleared.discard("budget")
    if deltas:
        fresh["budget"] = deltas[0]
    for field in LIMITS:
        if field in cleared and fresh[field] is not None:
            local_questions.append("同一条件既取消又指定新值，请确认" + LIMITS[field] + "。")
            continue
        if field in cleared or fresh[field] is not None:
            candidate = fresh[field]
            if candidate != intent[field]:
                changed.add(field)
            intent[field] = candidate
    new_excluded = set(fresh["excluded"])
    new_priorities = fresh["priorities"]
    if re.search(r"只(?:看|关注|关心|考虑|比较|在意)", text) and new_priorities:
        included = new_priorities
    elif new_priorities and re.search(r"优先|首要|第一|最看重|更看重|其次", text):
        included = list(dict.fromkeys(new_priorities + previous["priorities"]))
    else:
        included = list(dict.fromkeys(previous["priorities"] + new_priorities))
    intent["excluded"] = list(dict.fromkeys([f for f in previous["excluded"] if f not in new_priorities] + fresh["excluded"]))
    intent["priorities"] = [f for f in included if f not in intent["excluded"] and f not in new_excluded]
    did_change = bool(any(fresh[k] is not None for k in LIMITS) or cleared or new_priorities or new_excluded or deltas)
    intent["interpretation"] = "rules"  # This turn may be enriched separately.
    previous_questions = []
    supported = bool(re.search(r"按(?:照)?(?:已|现有|目前)?支持(?:的)?(?:指标|条件)|先按现有指标",text))
    for q in previous["clarifications"]:
        if did_change and q.startswith("尚不能确定本轮"):
            continue
        if supported and q.startswith("暂不能按"):
            continue
        if any(LIMITS[k] in q or (k=="min_ram_gb" and "运行内存" in q)
               for k in (changed | cleared | {i for i in LIMITS if fresh[i] is not None})):
            continue
        previous_questions.append(q)
    if not (did_change or local_questions or fresh["clarifications"] or supported or
            re.search(r"沿用(?:当前|原有|之前)?需求|重新核查|重算|再核对", text) or
            has_semantic_hints(intent, goal)):
        local_questions.append("尚不能确定本轮想修改哪一项。请说明新的预算、优先指标，或选择按原需求重新核查。")
    intent["clarifications"] = list(dict.fromkeys(previous_questions + fresh["clarifications"] + local_questions))
    notes = []
    for key,label in LIMITS.items():
        if previous[key] != intent[key]:
            old = previous[key] if previous[key] is not None else "不限"
            new = intent[key] if intent[key] is not None else "不限"
            notes.append(f"{label} {old} → {new}")
    if previous["excluded"] != intent["excluded"]:
        notes.append("忽略的指标已调整")
    if previous["priorities"] != intent["priorities"]:
        notes.append("偏好顺序已调整")
    return intent, "沿用上一轮未修改的条件；" + ("、".join(notes) if notes else "硬条件保持不变") + "。"
