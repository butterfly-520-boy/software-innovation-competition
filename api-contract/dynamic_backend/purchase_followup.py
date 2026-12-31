"""Server-owned, bounded continuation. New ambiguous changes are not committed.

Only explicitly requested changes can mutate a hard cap or preference. Relative budget
changes are calculated from the previous *confirmed* CNY cap, never a product price.
A follow-up never carries prior source references, price observations or candidate IDs.
"""
import re
from copy import deepcopy
from decimal import Decimal

from .purchase_intent import _normalize, _money, _SPLIT, _LABEL, _FOREIGN, parse_intent, has_semantic_hints

LIMITS = {
    "budget": "预算",
    "min_storage_gb": "最低存储",
    "min_ram_gb": "最低运存",
    "max_weight_g": "重量上限",
}
_FIELD_NAMES = {
    "budget":r"(?:人民币)?(?:总)?预算(?:上限)?",
    "min_storage_gb":r"(?:最低)?(?:机身存储|存储|储存|硬盘|机身容量|机身空间|容量)(?:最低)?",
    "min_ram_gb":r"(?:最低)?(?:运存|运行内存|ram)(?:最低)?",
    "max_weight_g":r"(?:最大)?(?:机身)?重量(?:上限)?",
}
_DELTA_WORD = r"增加|加大|提高|上调|加|减少|降低|下调|减"
_DELTA = re.compile(rf"(?:如果|要是|那么|那)?(?:我)?(?:把)?(?:现有|当前|原来|原有|之前|上一轮的)?(?:预算(?:上限)?)?(?:再)?(?:想|可以)?(?:再)?({_DELTA_WORD})(?:预算)?"
                    r"(\d+(?:\.\d+)?)(万|千|k)?(元|块钱?|人民币)?(?:的)?(?:预算)?(?:呢|可以吗|怎么样|如何|好吗)?$")
_CLEAR = {
    key:rf"(?:(?:不再|不必|无需|取消|去掉|解除|没有|不设|不限|放弃)(?:限制|要求)?{pat}(?:限制|要求)?|{pat}(?:取消|不限|没有限制|不设上限|不再限制|不要限制|不用限制|无需限制|不再要求|放开限制))"
    for key,pat in _FIELD_NAMES.items()
}
_ABSOLUTE = r"改为|改成|调整到|调整为|提高到|提高至|增加到|上调至|降到|降至|降低到|降低至|设为|改到|改至|调到|调至|修改到|修改为|放宽到|放宽至|收紧到|收紧至"
_REUSE = r"其他不变|其它不变|其余不变|上述条件都不变|上面的都不变|原条件不变|全部不变|按(?:照)?(?:刚才|之前|原来|原有|当前|上一轮)(?:的)?(?:需求|条件|标准)|沿用(?:当前|原有|之前|上轮)?需求|重新核查|重新比较|重算|再核对"
_UNITS = {
    "budget":r"\d+(?:\.\d+)?(?:万|千|k)?(?:元|块钱?|人民币)?",
    "min_storage_gb":r"\d+(?:\.\d+)?(?:tb|gb|t|g)",
    "min_ram_gb":r"\d+(?:\.\d+)?(?:tb|gb|t|g)",
    "max_weight_g":r"\d+(?:\.\d+)?(?:千克|公斤|kg|克|g)",
}
_CANONICAL = {"budget":"预算","min_storage_gb":"存储至少","min_ram_gb":"运存至少","max_weight_g":"重量不超过"}


def _money_update(previous, hit, questions):
    if previous is None:
        questions.append("上一轮没有预算上限，请直接给出新的人民币预算。")
        return None
    direction = -1 if hit[1] in {"减少", "降低", "下调", "减"} else 1
    value = Decimal(previous) + direction * Decimal(hit[2])*{"万":10000,"千":1000,"k":1000,None:1}[hit[3]]
    result = _money(value)
    if result is None:
        questions.append("修改后的预算必须是正数且在支持范围内，请重新确认。")
    return result


def _absolute_clause(clause):
    for key,pattern in _FIELD_NAMES.items():
        units=_UNITS[key]
        match=re.fullmatch(rf"(?:把|将|调整)?(?:之前(?:的)?|原(?:来|有)(?:的)?|上一轮(?:的)?)?{pattern}(?:可以|现在|就)?(?:{_ABSOLUTE}|到|为)({units})(?:呢|好吗|可以吗)?",clause)
        if match:
            return _CANONICAL[key]+match[1]
        match=re.fullmatch(rf"(?:{_ABSOLUTE}){pattern}(?:到|为|至|成)?({units})",clause)
        if match:
            return _CANONICAL[key]+match[1]
    return None


def _uncommitted(previous,questions):
    kept=deepcopy(previous)
    kept["clarifications"]=list(dict.fromkeys(previous["clarifications"]+questions))
    kept["interpretation"]="rules"
    return kept,"本轮条件尚有歧义，未提交任何新条件；保留上一轮已确认需求。"


def continue_intent(previous, goal):
    """Apply a validated patch or retain the entire old intent on a newly ambiguous turn."""
    if len(goal)>300:
        return _uncommitted(previous,["输入超过 300 字；请分开提交完整条件。"])
    text = _normalize(goal)
    fresh_text, deltas, cleared = [], [], set()
    questions = []
    reused=False
    for raw in _SPLIT.split(text):
        clause = re.sub(r"[。!?！？]+$","",raw)
        if not clause:
            continue
        if re.fullmatch(_REUSE,clause):
            reused=True;continue
        clause=re.sub(rf"(?:{_REUSE})$","",clause)
        if not clause:continue
        hit=_DELTA.fullmatch(clause)
        if hit:
            if "预算" not in clause and not hit[4]:
                questions.append("没有明确金额单位或预算字样，请确认要修改的条件。")
                continue
            update=_money_update(previous["budget"],hit,questions)
            if update is not None:deltas.append(update)
            continue
        clear_clause=re.sub(r"^(?:之前|以前|原来|上一轮|原有)(?:的)?","",clause)
        matched = [key for key, pattern in _CLEAR.items() if re.fullmatch(pattern, clear_clause)]
        if matched:
            cleared.update(matched)
            continue
        canonical=_absolute_clause(clause)
        if canonical:
            fresh_text.append(canonical);continue
        if re.search(r"(?:换成|改选|改买|选|不(?:再|是)想买|去掉|删除|移除|排除)(?:第[一二三四五六123456]|候选|商品|这[款个台]|那[款个台]|原型号|手机|耳机|相机|笔记本|手表|平板)",clause) or re.search(r"(?:第[一二三四五六123456](?:个|款|台|项|种)|[这那]款|上面那个)(?!都)",clause):
            questions.append("若要换商品或品类，请先编辑当前比较候选，再重新分析；不能按不明确的序号替换商品。")
            continue
        if re.search(rf"(?:调整|{_ABSOLUTE}|增加|减少|放宽|放开|收紧|加倍|一倍|一半|减半|多一点|少一点|不用那么|再便宜|再贵点|再加|再减|取消|不要限制|不再限制|不需要那么)",clause) and (
            re.search(r"|".join(_FIELD_NAMES.values())+r"|内存|上限|人民币|元|块钱|"+_FOREIGN,clause) or
            re.match(r"(?:再|加|减|多|少|不要|不用)",clause)):
            questions.append("请明确要修改的是预算、存储、运存还是重量，以及新的数值或取消该条件。")
            continue
        if re.search(r"内存(?:都)?(?:取消|不限|不再限制)|(?:取消|不再限制|不限)内存",clause) and not re.search(r"运行内存|运存",clause):
            questions.append("请明确取消运行内存还是机身存储的最低要求。")
            continue
        fresh_text.append(clause)

    fresh = parse_intent("，".join(fresh_text))
    if len(deltas)>1 or deltas and (fresh["budget"] is not None or "budget" in cleared):
        questions.append("本轮有多个预算修改，请确认唯一的预算上限。")
    if len(deltas)==1:
        fresh["budget"]=deltas[0]
    for field in LIMITS:
        if field in cleared and fresh[field] is not None:
            questions.append("同一条件既取消又指定新值，请确认"+LIMITS[field]+"。")
    # "预算不限，预算再加500" can never commit the delta or the clear.
    if questions or fresh["clarifications"]:
        return _uncommitted(previous,fresh["clarifications"]+questions)

    intent=deepcopy(previous)
    touched=set(cleared)
    for field in LIMITS:
        if field in cleared or fresh[field] is not None:
            intent[field]=fresh[field]
            touched.add(field)
    new_priorities=fresh["priorities"]
    new_excluded=set(fresh["excluded"])
    only=bool(re.search(r"只(?:看|关注|关心|考虑|比较|在意)",text))
    if only and new_priorities:
        included=new_priorities
    elif new_priorities and re.search(r"优先|首要|第一|最看重|更看重|其次|排第一",text):
        included=list(dict.fromkeys(new_priorities+previous["priorities"]))
    else:
        included=list(dict.fromkeys(previous["priorities"]+new_priorities))
    intent["excluded"]=list(dict.fromkeys([f for f in previous["excluded"] if f not in new_priorities]+fresh["excluded"]))
    intent["priorities"]=[f for f in included if f not in intent["excluded"] and f not in new_excluded]
    changed=bool(touched or new_priorities or new_excluded)
    intent["interpretation"]="rules"
    supported=bool(re.search(r"按(?:照)?(?:已|现有|目前)?支持(?:的)?(?:指标|条件)|先按现有指标",text))
    old_questions=[]
    for q in previous["clarifications"]:
        if (changed or reused or supported) and q.startswith("尚不能确定本轮"):
            continue
        if supported and q.startswith(("暂不能按","目前","请确认滚动")):
            continue
        if any(LIMITS[k] in q or (k=="min_ram_gb" and "运行内存" in q)
               or (k=="budget" and "人民币预算" in q) for k in touched):
            continue
        if changed and ("请明确要修改的是" in q or "请明确取消运行内存还是" in q):
            # One explicitly named update is an answer to this general referent question.
            continue
        if new_priorities or new_excluded:
            if any(_LABEL[k] in q and q.startswith("是否需要考虑") for k in (set(new_priorities)|new_excluded)):
                continue
        old_questions.append(q)
    if not (changed or supported or reused or has_semantic_hints(intent,goal) or
            re.search(_REUSE,text)):
        return _uncommitted(previous,["尚不能确定本轮想修改哪一项。请说明新的预算、优先指标，或选择按原需求重新核查。"])
    intent["clarifications"]=list(dict.fromkeys(old_questions))
    notes=[]
    for key,label in LIMITS.items():
        if previous[key]!=intent[key]:
            old=previous[key] if previous[key] is not None else "不限"
            new=intent[key] if intent[key] is not None else "不限"
            notes.append(f"{label} {old} → {new}")
    if previous["excluded"]!=intent["excluded"]:notes.append("忽略的指标已调整")
    if previous["priorities"]!=intent["priorities"]:notes.append("偏好顺序已调整")
    return intent,"沿用上一轮未修改的条件；"+("、".join(notes) if notes else "硬条件保持不变")+"。"
