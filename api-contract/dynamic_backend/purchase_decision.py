"""Evidence-bound purchase filtering and ordinal trade-offs. Never invoke a model here."""
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

from .evidence_audit import UNKNOWN
from .identification import capacity_attributes
from .price_data import fresh_at, validity
from .purchase_advice import PRIORITIES
from .jd_observations import check_observation, validate_bindings
from .professional_metrics import SUITES, chip_readings
from .category_specs import FIELDS as MANUFACTURER
from .independent_labs import LAB_FIELDS

LABEL = dict(carry="重量", storage="机身存储", ram="运行内存", battery="续航", charging="充满用时", price="公开标价",
             cpu_efficiency="CPU 能效", gpu_efficiency="GPU 能效",
             display_refresh="屏幕最高刷新率", display_sdr="SDR 最大亮度", display_density="标称像素密度",
             camera_readout="4K 25p 滚动读出", camera_burst="Hi+ 最高连拍", memory_bandwidth="统一内存标称带宽")
UNIT = dict(carry="g", storage="GB", ram="GB", battery="分钟", charging="分钟", price="元",
            cpu_efficiency="分", gpu_efficiency="分", display_refresh="Hz", display_sdr="nit",
            display_density="ppi", camera_readout="ms", camera_burst="fps", memory_bandwidth="GB/s")
LOWER = {"price", "carry", "charging", "camera_readout"}
TECHNICAL = {
    "display_refresh": {"display_refresh_ceiling"}, "display_sdr": {"display_sdr_max"},
    "display_density": {"display_pixel_density"}, "camera_readout": {"cined_rolling_shutter_4k25"},
    "camera_burst": {"camera_drive_hi_plus_max"}, "memory_bandwidth": {"unified_memory_bandwidth"},
}
# Explicit reference conditions only. No equivalence between rated capacity, energy and runtime.
RUNTIME_REFERENCE = {"notebook_wifi_runtime_max", "notebook_stream_runtime_max", "tablet_wifi_web_video_max",
    "phone_local_video_max", "phone_stream_video_max", "watch_normal_runtime", "watch_low_power_runtime",
    "headphone_nc_on_playback", "headphone_nc_off_playback"}
LAB_RUNTIME = {"notebookcheck_wifi_runtime", "notebookcheck_wifi_runtime_unstated", "notebookcheck_wifi_runtime_max"}
REFERENCE_LABELS = {
    "battery_runtime_anc_on": "降噪开启续航", "battery_runtime_anc_off": "降噪关闭续航",
    "battery_runtime_socpk_5": "极客湾整机续航", "charging_duration_full": "充满用时",
}
# Waiting for a specific SKU cannot be resolved by looking up its generic model specs.
NEXT = {
    "carry": ("official", "核对所选版本的官方重量"),
    "storage": ("ask", "请确认所选版本的机身存储"),
    "ram": ("ask", "请确认所选版本的物理运行内存"),
    "price": ("price", "核对同配置的近期人民币整件标价"),
    "battery": ("media", "补查同一测试条件的续航记录"),
    "charging": ("media", "补查相同协议和充电功率的充满用时"),
    "cpu_efficiency": ("official", "核对厂商公布的 CPU 型号和对应的极客湾采样记录"),
    "gpu_efficiency": ("official", "核对厂商公布的芯片型号和对应的极客湾 GPU 采样记录"),
    "display_refresh": ("official", "核对内置屏幕的标称最高刷新率"),
    "display_sdr": ("official", "核对内置屏幕 SDR 最大亮度，不混用 HDR 峰值"),
    "display_density": ("official", "核对内置屏幕官方像素密度"),
    "camera_readout": ("media", "补查相同 4K25p 读出模式的实测，不能代用高帧率或不明帧率"),
    "camera_burst": ("official", "核对相同拍摄模式下的 Hi+ 最高连拍速度"),
    "memory_bandwidth": ("official", "核对芯片与统一内存标称带宽"),
}


@dataclass(frozen=True)
class Reading:
    amount: Decimal
    refs: list
    context: tuple | None  # None means never rank across alternatives.
    suffix: str = ""
    threshold_ok: bool = True
    reference_display: str = ""

    def display(self, field):
        return self.reference_display or f"{self.amount.normalize():f} {UNIT[field]}{self.suffix}"


def _number(raw):
    try:
        value = Decimal(str(raw))
        if value.is_finite() and 0 < value <= Decimal("999999999999.99"):
            return value
    except InvalidOperation:
        pass
    return None


def _key(ref):
    return ref["evidence_id"], ref["version"]


def _capacity(result, aid, field, declared):
    candidates = []
    for block in result["blocks"]:
        if block["type"] != "capability_matrix":
            continue
        for row in block["rows"]:
            if row["capability_id"] != field + "_gb":
                continue
            for cell in row["cells"]:
                if cell["alternative_id"] != aid:
                    continue
                value, basis = cell["value"], cell["basis"]
                refs = basis.get("refs", basis.get("input_refs", []))
                amount = _number(value.get("value"))
                if (not refs or not all(_key(r) in declared for r in refs)
                        or basis.get("kind") == "unavailable" or cell.get("value_type") == "model_estimate"
                        or amount is None or amount != int(amount)
                        or value.get("kind") not in ("text", "number") or value.get("unit", "GB") != "GB"):
                    continue
                reference = basis.get("method_id") == "ifixit_model_ram" or cell.get("value_type") == "media_report"
                candidates.append(Reading(amount, refs, None, " · 机型参考", False) if reference
                                  else Reading(amount, refs, ("sku", field)))
    return candidates[0] if len(candidates) == 1 else None


def _measurement(groups, aid, field, declared):
    if field == "carry":
        keys, unit = {"carry_weight"}, "g"
    elif field in TECHNICAL:
        keys, unit = TECHNICAL[field], UNIT[field]
    elif field == "battery":
        keys, unit = PRIORITIES["battery"][0] | LAB_RUNTIME | RUNTIME_REFERENCE, "min"
    else:
        keys, unit = PRIORITIES["charging"][0] | {"chargerlab_charge_full"}, "min"
    measured, declared_specs = [], []
    for group in groups:
        metric = group["metric_id"]
        if metric not in keys:
            continue
        records = [r for r in group["records"] if r["alternative_id"] == aid]
        if not records:
            continue
        if group["status"] == "conflict" or aid in group.get("conflicting_alternative_ids", []):
            return None
        values = set()
        for row in records:
            val = row["value"]
            if (val["kind"] != "number" or val["unit"] != unit or _key(row["evidence_ref"]) not in declared):
                return None
            values.add(_number(val["value"]))
        if len(values) != 1 or None in values:
            return None
        amount = values.pop()
        refs = [r["evidence_ref"] for r in records]
        # New publisher groups retain a particular sample, configuration, and protocol.
        # Manufacturer maxima are separate from independent physical measurements.
        # No lab map or official value is rankable unless its dedicated audit policy
        # actually establishes a common scope. 0.23 new groups intentionally do not.
        reference = metric in LAB_FIELDS or metric in MANUFACTURER
        comparable = (not reference and group["status"] == "comparable" and not group.get("missing_conditions")
                      and not group.get("missing_alternative_ids"))
        details = group.get("conditions", {})
        if reference:
            label = (LAB_FIELDS[metric][0] if metric in LAB_FIELDS else MANUFACTURER[metric][0])
            scope = "样机参考" if metric in LAB_FIELDS else "厂商标称参考，非独立实测"
            if metric == "chargerlab_charge_full":
                scope += "，" + str(details.get("tested_case_mm", "尺寸未披露")) + " mm，原装线"
            custom = f"{label} {amount.normalize():f} {UNIT[field]} · {scope}"
            item = Reading(amount, refs, None, threshold_ok=False, reference_display=custom)
            (declared_specs if metric in MANUFACTURER and field == "battery" else measured).append((metric,item))
            continue
        if field == "carry":
            suffix = "" if comparable else " · 单项记录"
        else:
            attributes = [details.get("test_protocol"), details.get("system_version")]
            if field == "charging" and details.get("charger_power_w"):
                attributes.append(str(details["charger_power_w"]) + " W")
            suffix = " · " + " · ".join(["实测" if comparable else "样机参考"] + [str(x)[:36] for x in attributes if x])
        measured.append((metric, Reading(amount, refs, (group["group_id"],) if comparable else None, suffix,
                               threshold_ok=comparable or field == "carry")))
    readings = measured or declared_specs
    if len(readings) == 1:
        return readings[0][1]
    if not readings or field == "carry":
        return None
    # Distinct protocols/capacities cannot be collapsed into a 'best' runtime.
    # Keep each distinct reading as a labelled reference, with no threshold/rank value.
    refs = {}
    parts = []
    for metric,item in sorted(readings, key=lambda row:(row[0],row[1].amount)):
        for ref in item.refs:
            refs[_key(ref)] = ref
        display = item.reference_display or f"{REFERENCE_LABELS.get(metric, '来源中的单项记录')} {item.amount.normalize():f} {UNIT[field]}{item.suffix}"
        if display not in parts:
            parts.append(display)
    text = "；".join(parts)
    if len(text)>262:
        text = text[:262]+"…（其余记录见证据）"
    return Reading(readings[0][1].amount, list(refs.values()), None, threshold_ok=False,
                   reference_display=text+"；不同口径，仅参考")


def _price(groups, aid, pid, quotes, values, declared, now):
    """A price must match an actual, versioned money datum for this precise alternative."""
    available = {}
    for q in quotes:
        if (q.get("product_id") != pid or q.get("currency") != "CNY" or q.get("freshness") != "fresh_snapshot"
                or q.get("quote_kind") not in ("public_listing", "official_store")
                or q.get("selection") != "single_offer" or not isinstance(q.get("amount"), str)):
            continue
        try:
            collected = datetime.fromisoformat(q["collected_at"])
            if not fresh_at(collected, now) or validity(q, now) != "single_offer":
                continue
        except (KeyError, ValueError, TypeError):
            continue
        if q.get("listing_sku") and q.get("offer_sku") and q["listing_sku"] != q["offer_sku"]:
            continue
        availability = (q.get("availability") or "").rsplit("/", 1)[-1].lower()
        if availability in ("outofstock", "soldout", "discontinued", "无货", "售罄"):
            continue
        amount = _number(q["amount"])
        refs = {_key(r) for r in q["evidence_refs"]}
        if not amount or not refs or not refs <= declared:
            continue
        attrs = capacity_attributes(q.get("configuration"))
        if "storage_status" in attrs or "ram_status" in attrs:
            continue
        for group in groups:
            if group["metric_id"] != "purchase_cost" or group["status"] == "conflict":
                continue
            linked = [r["evidence_ref"] for r in group["records"] if r["alternative_id"] == aid
                      and _key(r["evidence_ref"]) in refs and r["value"]["kind"] == "money"
                      and r["value"]["currency"] == "CNY" and _number(r["value"]["amount"]) == amount]
            if not linked:
                continue
            c = group["conditions"]
            if any(c.get(k) and q.get(k) and c[k] not in UNKNOWN | {q[k]}
                   for k in ("listing_sku", "seller", "market")):
                continue
            if any(len({v for v in [attrs.get(k), c.get(k),
                                     str(values[f].amount) if values[f] and values[f].threshold_ok else None] if v}) > 1
                   for f, k in (("ram", "ram_gb"), ("storage", "storage_gb"))):
                continue
            # For a public budget screen even a lone listing needs to identify its storage version.
            is_device = c.get("product_category") in ("phone", "laptop", "tablet", "computer")
            if (is_device or values["storage"]) and not (attrs.get("storage_gb") or c.get("storage_gb")):
                continue
            # The quote may support screening against a posted-price ceiling while being unsafe to rank.
            common = (q.get("seller"), q.get("market"), c.get("checkout_conditions"), c.get("price_kind"))
            comparable = (not group.get("missing_conditions") and not group.get("missing_alternative_ids")
                          and all(v and str(v).strip().lower() not in UNKNOWN
                                  and "未核实" not in str(v) for v in common))
            context = (group["group_id"], q["quote_kind"], *common, q.get("configuration")) if comparable else None
            suffix = " · " + (q.get("configuration") or "公开标价")[:65] + " · 未核实结算"
            available[q["quote_key"], group["group_id"]] = Reading(amount, linked, context, suffix)
    return next(iter(available.values())) if len(available) == 1 else None


def _apply_device_reading(alt, quote, data, now):
    """A device reading carries its own job-scoped proof. Never mint a server evidence ID."""
    checked = check_observation(alt, quote, data, now)
    if checked["status"] not in ("usable", "conditional"):
        return checked
    for field in ("storage", "ram"):
        size = checked[field + "_gb"]
        if size is not None and (not data[field] or not data[field].threshold_ok):
            data[field] = Reading(Decimal(size), [], ("sku", field))
    if checked["status"] == "conditional":
        # A list price over budget cannot rule out a conditional offer.
        data["price"] = None
    else:
        data["price"] = Reading(Decimal(checked["amount"]), [], None)
    return checked


def _field_label(field, item):
    return "京东页面价" if field == "price" and not item.refs else LABEL[field]


def _screen(alt, fields, limits, values):
    reasons, facts = [], []
    for field in fields:
        item = values.get(field)
        if not item:
            continue
        display = item.display(field)
        if item.refs:
            facts.append(dict(field=field, display=display, evidence_refs=item.refs))
        if field in limits and item.threshold_ok:
            limit = limits[field]
            if (item.amount > limit if field in LOWER else item.amount < limit):
                direction = "超过上限" if field in LOWER else "低于下限"
                reasons.append(f"{_field_label(field, item)}为 {item.amount.normalize():f} {UNIT[field]}，{direction} {limit:f} {UNIT[field]}。")
    return dict(alternative_id=alt["alternative_id"], label=alt["label"], reasons=reasons,
                facts=facts, state="excluded" if reasons else "eligible")


def _name(row):
    label = row["label"]
    return label[:48] + "…" if len(label) > 48 else label


def _compare(rows, values, priorities):
    """Compare only shared axes. Prefer no fabricated weights over a synthetic total score."""
    leaders, notes = [], []
    ids = {row["alternative_id"] for row in rows}
    for field in priorities:
        readings = [values[aid].get(field) for aid in ids]
        if not all(readings) or None in (keys := {x.context for x in readings}) or len(keys) != 1:
            continue
        amounts = {aid: values[aid][field].amount for aid in ids}
        best = (min if field in LOWER else max)(amounts.values())
        winners = {aid for aid, v in amounts.items() if v == best}
        leaders.append((field, winners))
        if winners == ids:
            continue
        margin = min(abs(v - best) for v in amounts.values() if v != best)
        direction = dict(price="低", carry="轻", charging="短", battery="长", ram="大", storage="大",
                         cpu_efficiency="高", gpu_efficiency="高", display_refresh="高", display_sdr="高",
                         display_density="高", camera_readout="短", camera_burst="高", memory_bandwidth="高")[field]
        title = _winning_names(rows, winners)
        next_ids = {aid for aid, value in amounts.items() if abs(value - best) == margin}
        subject = LABEL[field] + "方面"
        if field in SUITES:
            (_, protocol, _, _), watts = readings[0].context
            subject = f"{protocol[:60]} 在样机主板功耗 {watts.normalize():f} W 下"
        elif field in ("battery", "charging"):
            subject = "同条件样机" + LABEL[field]
        notes.append(f"{subject}，{title}比{_winning_names(rows, next_ids)}{direction} {margin.normalize():f} {UNIT[field]}。")
        for row in rows:
            if row["alternative_id"] in winners:
                row["reasons"].append(f"{LABEL[field]}{'并列' if len(winners)>1 else ''}占优。")
    return leaders, notes


def _winning_names(rows, ids):
    names = [_name(r) for r in rows if r["alternative_id"] in ids]
    return "、".join(names[:2]) + ("等" if len(names) > 2 else "")


def _single_candidate(row, rows, values, fields, limits, priorities):
    """Explain the actual decision boundary using only readings already attached to row facts."""
    readings = values[row["alternative_id"]]
    support = "，".join(f"{_field_label(field, readings[field])} {readings[field].amount.normalize():f} {UNIT[field]}"
                       for field in fields if field in limits or field in priorities[:1])
    detail = f"这款的{support}。" if support else ""
    others = [r for r in rows if r["state"] == "excluded"]
    if others:
        other = others[0]
        detail += f"{_name(other)}的{other['reasons'][0]}"
    elif len(rows) == 1:
        detail += "当前只有一款候选，无法判断同价位是否有更好的选择。"
    return detail


_CHECK_BEFORE_BUYING = {
    "cpu_efficiency": "同功耗跑分只反映测试样机表现，不能据此推断整机续航或持续性能。",
    "gpu_efficiency": "图形跑分不等于游戏帧率，长时间游玩还需核对实机散热与帧率记录。",
    "ram": "如果你常在多个应用间切换，建议用常用应用试一次后台切换，仅凭运存大小无法保证应用不重载。",
    "storage": "如果经常拍视频，先看旧设备已用空间，再预留拍摄和更新所需的余量。",
    "carry": "如果经常单手使用，建议带上常用保护壳试握，先确认重量差是否值得加价。",
    "battery": "出门不方便补电时，优先核对与你日常亮度和使用负载相近的续航测试。",
    "charging": "若常在出门前短时补电，还需核对常用充电器在短时间内能补多少电。",
    "price": "先确认销售版本和优惠资格，再按同配置的结算金额做决定。",
    "display_refresh": "最高刷新率不等于实际游戏帧率，须核对应用、动态刷新与供电条件。",
    "display_sdr": "SDR最大亮度不代表HDR局部峰值或户外持续亮度。",
    "display_density": "像素密度只是像素几何指标，不能推断色准、对比度和观感。",
    "camera_readout": "仅同一分辨率、帧率、传感器读出及裁切模式下有意义，不等于快门延迟或画质。",
    "camera_burst": "厂商最高连拍速度受快门、对焦、文件格式和缓存限制，不代表持续连拍表现。",
    "memory_bandwidth": "统一内存标称带宽不是应用吞吐量、主板功耗或游戏帧率。",
}


def decide_purchase(result, audit, quotes, intent, now=None, *, jd_quotes=()):
    """Produce a read-only recommendation. Inputs are wire snapshots from the same run."""
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    if any(not result.get(k) or audit.get(k) != result[k] for k in ("task_id", "run_id", "task_revision", "result_id")):
        raise ValueError("核查记录不属于当前结果。")
    limits = {field: Decimal(str(intent[key])) for field, key in
              (("price", "budget"), ("storage", "min_storage_gb"), ("ram", "min_ram_gb"), ("carry", "max_weight_g"))
              if intent.get(key) is not None}
    priorities = list(dict.fromkeys(f for f in intent["priorities"] if f in LABEL and f not in intent["excluded"]))
    fields = list(dict.fromkeys([*limits, *priorities]))
    declared = {_key(ref) for ref in result["evidence_refs"]}
    validate_bindings(result, jd_quotes)
    observations = {q["alternative_id"]: q for q in jd_quotes}
    rows, values, gaps = [], {}, []
    for alt in result["alternatives"]:
        aid = alt["alternative_id"]
        data = values[aid] = {}
        checked = None
        if len(alt["items"]) == 1 and alt["items"][0]["quantity"] == 1:
            data.update({k: _capacity(result, aid, k, declared) for k in ("storage", "ram")})
            if "price" in fields:
                data["price"] = _price(audit["groups"], aid, alt["items"][0]["product_id"], quotes, data, declared, now)
            if aid in observations:
                checked = _apply_device_reading(alt, observations[aid], data, now)
            for field in ("carry", "battery", "charging", *TECHNICAL):
                if field in fields:
                    data[field] = _measurement(audit["groups"], aid, field, declared)
        rows.append(_screen(alt, fields, limits, data))
        if checked:
            rows[-1]["jd_quote"] = checked

    def report(status, summary, detail=""):
        if priorities and status in ("recommend", "tradeoff", "insufficient"):
            detail += _CHECK_BEFORE_BUYING[priorities[0]]
        return dict(status=status, summary=summary, tradeoff=detail, rows=rows, gaps=gaps)

    if not rows:
        return report("clarify", "请先添加要比较的商品。")
    if intent["clarifications"] or not fields:
        for row in rows:
            row.update(state="pending", reasons=["请先确认选购条件。"])
        return report("clarify", next(iter(intent["clarifications"]), "请说明最在意的使用场景或预算。"))
    remaining = [r for r in rows if r["state"] == "eligible"]
    if not remaining:
        return report("no_match", "现有候选均未满足硬条件。", "可放宽一项限制再比较，或选择其他配置。")
    # Establish common board power after hard filtering. An excluded product must
    # neither determine the chosen point nor create an irrelevant coverage gap.
    eligible = {r["alternative_id"]: r for r in remaining}
    for field in priorities:
        if field not in SUITES:
            continue
        for aid, reading in chip_readings(result, audit, declared, field, set(eligible)).items():
            item = values[aid][field] = Reading(**reading)
            eligible[aid]["facts"].append(dict(field=field, display=item.display(field), evidence_refs=item.refs))
    for field in fields:
        entries = [values[r["alternative_id"]].get(field) for r in remaining]
        contexts = {entry.context for entry in entries if entry and entry.context is not None}
        for row, entry in zip(remaining, entries):
            if (entry and entry.threshold_ok and
                    (field not in priorities or len(remaining) == 1 or (entry.context and len(contexts) == 1))):
                continue
            action, text = NEXT[field]
            if entry and field == "price":
                text = "报价条件或配置尚未对齐，不能把价差当优惠"
            if field == "price" and (row.get("jd_quote") or {}).get("status") == "conditional":
                action, text = "ask", "请先核实京东优惠资格与实际应付金额"
            if entry and field in ("battery", "charging", *TECHNICAL) and not entry.threshold_ok:
                text = f"{LABEL[field]}目前仅是标称或样机参考，需核对相同指标、设备配置及测试条件"
            if entry and field in SUITES:
                action = "media"
                text = f"{LABEL[field]}目前仅供参考，需同一版本、同一子项和相同功耗的原始采样点"
            row["reasons"].append(text + "。")
            row["state"] = "pending"
            gaps.append(dict(alternative_id=row["alternative_id"], field=field, action=action,
                             message=f"{_name(row)} · {text}。"))

    caveat = "仅按采集时公开标价筛选，优惠资格和结算金额需另行确认。" if "price" in fields else ""
    if any((r.get("jd_quote") or {}).get("status") in ("usable", "conditional") for r in rows):
        caveat = "京东读数来自本轮确认的页面，优惠资格待核实，不作为最低价依据。"
    leaders, notes = _compare(remaining, values, priorities)
    if gaps:
        first = gaps[0]
        subject = "优惠资格与应付金额" if (first["field"], first["action"]) == ("price", "ask") else LABEL[first["field"]]
        return report("insufficient", f"先核对{subject}，缺项可能改变选择。", "".join(notes[:2]) + caveat)
    if len(remaining) == 1:
        row = remaining[0]
        detail = _single_candidate(row, rows, values, fields, limits, priorities)
        return report("recommend", f"优先考虑 {_name(row)}。" if limits else f"可保留 {_name(row)} 作为候选。", detail + caveat)
    if not priorities:
        return report("tradeoff", "多款商品满足硬条件，请再选一个优先项。", caveat)
    # Respect the priority order, including ties on the leading axis. No hidden score
    # or conversion between grams, money, and capacity is needed to explain a reversal.
    preferred = {row["alternative_id"] for row in remaining}
    reasons = []
    for field, ids in leaders:
        narrowed = preferred & ids
        if not narrowed:
            summary = (f"优先看{'、'.join(reasons)}，可先考虑{_winning_names(remaining, preferred)}。"
                       f"若更看重{LABEL[field]}，则{_winning_names(remaining, ids)}占优。")
            return report("tradeoff", summary, "".join(notes) + caveat)
        if narrowed != preferred:
            reasons.append(LABEL[field])
        preferred = narrowed
    if len(preferred) == 1:
        chosen = _winning_names(remaining, preferred)
        return report("recommend", f"结合你的偏好，优先考虑{chosen}。", "".join(notes[:2]) + caveat)
    return report("tradeoff", "优先项上有多款并列，暂不指定首选。", "".join(notes[:2]) + caveat)
