"""Derive shopping facts from already published evidence. No external reads or interpolation."""
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from .evidence_audit import UNKNOWN
from .socpk_efficiency import OFFICIAL_CHIP_FIELD, METRIC_PREFIX, chip_key

# A fixed priority within each metric avoids selecting the chart that favours one product.
SUITES = {
    "cpu_efficiency": ("gb6", "gb7", "spec26_int_super", "spec26_fp_super",
                       "spec26_int_medium", "spec26_fp_medium"),
    "gpu_efficiency": ("snl",),
}
SAMPLED = "发布者列出的采样点"
FITTED = "发布者拟合曲线"
REFERENCE_WATTS = Decimal(5)


def _ref(ref):
    return ref["evidence_id"], ref["version"]


def _official_chips(result, declared):
    by_id = defaultdict(list)
    for block in result["blocks"]:
        if block["type"] != "capability_matrix":
            continue
        for row in block["rows"]:
            if row["capability_id"] != OFFICIAL_CHIP_FIELD:
                continue
            for cell in row["cells"]:
                refs = cell["basis"].get("refs", [])
                if (cell["value_type"] == "manufacturer_spec" and cell["value"]["kind"] == "text"
                        and refs and all(_ref(ref) in declared for ref in refs)):
                    by_id[cell["alternative_id"]].append((cell["value"]["value"], refs))
    return {aid: rows[0] for aid, rows in by_id.items() if len(rows) == 1}


@dataclass
class Curve:
    label: str
    refs: list
    points: dict


def _points(value):
    if value.get("kind") != "series" or (value.get("x_unit"), value.get("y_unit")) != ("W", "分"):
        return {}
    points = {}
    last = Decimal(0)
    try:
        for point in value["points"]:
            watts = Decimal(str(point["x"]))
            if not watts.is_finite() or watts <= last:
                return {}
            last = watts
            if point["y"] is None:
                continue
            score = Decimal(str(point["y"]))
            if not score.is_finite() or score <= 0:
                return {}
            points[watts] = score
    except (InvalidOperation,ValueError,TypeError,KeyError):
        return {}
    return points


def _curves(result, groups, declared, field):
    chips = _official_chips(result, declared)
    published_records = defaultdict(list)
    for block in result["blocks"]:
        if block["type"] != "series_chart":
            continue
        for series in block["series"]:
            if series["value_type"] != "media_report":
                continue
            for ref in series["basis"].get("refs", []):
                published_records[(series["alternative_id"],block["metric_id"],_ref(ref))].append(series["points"])
    published = {
        key:values[0] for key,values in published_records.items()
        if all(value==values[0] for value in values)
    }
    # Two same-chip alternatives must reuse a consistent source curve rather than
    # becoming conflicting 'whole device' performance conclusions.
    data = defaultdict(lambda: defaultdict(list))
    for group in groups:
        metric = group["metric_id"]
        if not metric.startswith(METRIC_PREFIX) or group["status"] == "conflict":
            continue
        suite = metric.removeprefix(METRIC_PREFIX)
        if suite not in SUITES[field]:
            continue
        terms = group["conditions"]
        protocol = terms.get("test_protocol", "")
        version = terms.get("dataset_version", "")
        sampling = terms.get("sample_format")
        if (terms.get("publisher") != "极客湾 SOCPK" or terms.get("measurement_scope") != "芯片测试样机的主板功耗"
                or protocol.strip().lower() in UNKNOWN or version.strip().lower() in UNKNOWN
                or sampling not in (SAMPLED, FITTED)):
            continue
        key = (SUITES[field].index(suite), protocol, version, sampling)
        for record in group["records"]:
            aid, ref, value = record["alternative_id"], record["evidence_ref"], record["value"]
            if aid not in chips or _ref(ref) not in declared or record["source_kind"] != "web":
                continue
            chip, refs = chips[aid]
            if not chip_key(chip) or chip_key(chip) != chip_key(terms.get("chipset")):
                continue
            if published.get((aid, metric, _ref(ref))) != value.get("points"):
                continue
            points = _points(value)
            if points:
                data[key][aid].append(Curve(chip, [*refs, ref], points))
    consistent = {}
    for key, alternatives in data.items():
        unique = {a:rows[0] for a,rows in alternatives.items() if len(rows)==1}
        by_chip=defaultdict(list)
        for aid,curve in unique.items():
            by_chip[chip_key(curve.label)].append((aid,curve))
        inconsistent={aid for examples in by_chip.values()
                      if any(curve.points!=examples[0][1].points for _,curve in examples)
                      for aid,_ in examples}
        consistent[key]={aid:curve for aid,curve in unique.items() if aid not in inconsistent}
    return consistent

def _nearest(powers):
    # Select an existing source point, breaking ties towards lower board power.
    return min(powers, key=lambda w: (abs(w - REFERENCE_WATTS), w))


def chip_readings(result, audit, declared, field, ids):
    """Return a common measured power point or visibly unrankable per-device samples."""
    curves = _curves(result, audit["groups"], declared, field)
    common = None
    for key in sorted(curves):
        if len(ids) < 2 or key[-1] != SAMPLED or not ids.issubset(curves[key]):
            continue
        powers = set.intersection(*(set(curves[key][aid].points) for aid in ids))
        if powers:
            common = key, _nearest(powers)
            break
    readings = {}
    for aid in ids:
        available = [key for key in sorted(curves) if aid in curves[key]]
        if not available:
            continue
        if common:
            key, power = common
        else:
            key = available[0]
            power = _nearest(curves[key][aid].points)
        curve = curves[key][aid]
        score = curve.points[power]
        suffix = (f" · {power.normalize():f} W · {curve.label[:45]} · {key[1][:60]} · "
                  f"{'同功耗采样' if common else key[-1] + '，仅供参考'}")
        readings[aid] = dict(amount=score, refs=curve.refs, context=common, suffix=suffix,
                             threshold_ok=common is not None)
    return readings
