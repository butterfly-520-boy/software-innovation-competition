"""Professional evidence is disclosed by layer, never turned into a coverage or product score."""
from urllib.parse import urlsplit
from .category_specs import FIELDS as OFFICIAL
from .independent_labs import PUBLISHERS
from .media_data import MEDIA_FIELDS
from .socpk_efficiency import METRIC_PREFIX

LAYERS = (
    ("official_metrics", "厂商专业规格", "无可溯源的厂商专业规格"),
    ("sample_metrics", "同型号样机实测", "未取得匹配的独立样机测试"),
    ("chip_metrics", "同芯片样机参考", "没有可核对的同芯片样机曲线"),
)
CATEGORIES = {"phone", "tablet", "laptop", "headphones", "camera", "watch"}


def professional_scope(profile, record, lab_fields):
    """Validate direct links and associated references the same way, failing closed."""
    key = record["metric_id"]
    if key not in OFFICIAL and key not in lab_fields:
        return True, ""
    field = (OFFICIAL if key in OFFICIAL else lab_fields)[key]
    if (not profile or profile.status != "identified" or profile.category not in field[2] or
            record["value"].get("kind") != "number" or record["value"].get("unit") != field[1]):
        return False, "专业指标的单位、商品类别或型号未核实，未用于该购买对象。"
    if key in OFFICIAL:
        if record["evidence_type"] != "manufacturer_spec":
            return False, "该指标只接受厂商规格；没有把商家或媒体说明转成官方参数。"
        return True, ""
    terms = {term["key"]: str(term["value"].get("value", "")).strip() for term in record["conditions"]}
    expected = PUBLISHERS.get(key.split("_",1)[0])
    origin = urlsplit(record.get("source",{}).get("url") or "")
    unknown = {"", "未披露", "未核实", "来源未披露", "unknown", "not specified", "n/a"}
    if (record["evidence_type"] != "media_report" or not expected
            or (origin.scheme,origin.netloc,terms.get("publisher")) != ("https",expected[0],expected[1])
            or terms.get("tested_model_key") != profile.model_key
            or terms.get("measurement_scope") != "whole_device"
            or any(terms.get(k,"").casefold() in unknown for k in ("test_protocol","tested_model"))):
        return False, "独立测试的发布者、方法或样机型号不匹配，未关联该结果。"
    for target, source in (("storage_gb","tested_storage_gb"), ("ram_gb","tested_ram_gb"),
                           ("case_size_mm","tested_case_mm"), ("sales_region","tested_sales_region")):
        actual, tested = profile.attributes.get(target), terms.get(source)
        if actual and tested and str(actual).casefold() != tested.casefold():
            return False, "已知目标配置与测试样机不同，不沿用该样机的测量结果。"
    return True, ""


def coverage_block(alternatives, profiles, blocks, evidence, lab_fields):
    """Count distinct displayed metrics only; neither a downloaded article nor a conflicting value counts."""
    if not alternatives or not any(profiles.get(x["product_id"]) and profiles[x["product_id"]].category in CATEGORIES
             for alt in alternatives for x in alt["items"]):
        return None
    tracked = {}
    for block in blocks:
        metric = block.get("metric_id", "")
        if metric in OFFICIAL:
            layer, expected = "official_metrics", "manufacturer_spec"
        elif metric.startswith(METRIC_PREFIX):
            layer, expected = "chip_metrics", "media_report"
        elif metric in MEDIA_FIELDS or metric in lab_fields:
            layer, expected = "sample_metrics", "media_report"
        else:
            continue
        for value in block.get("data", block.get("series", [])):
            if "points" not in value and value.get("value", {}).get("kind") != "number":
                continue
            basis = value.get("basis", {})
            refs = basis.get("refs", basis.get("input_refs", []))
            refs = [r for r in refs if (e := evidence.get(r["evidence_id"])) and
                    e["version"] == r["version"] and e["evidence_type"] == expected and e["metric_id"] == metric]
            if refs:
                metrics = tracked.setdefault((value["alternative_id"],layer),{})
                metrics.setdefault(metric, set()).update((r["evidence_id"],r["version"]) for r in refs)
    rows = []
    for layer, label, gap in LAYERS:
        if layer == "chip_metrics" and not any(k[1]==layer for k in tracked):
            continue
        cells = []
        for alt in alternatives:
            aid = alt["alternative_id"]
            metrics = tracked.get((aid,layer), {})
            if metrics:
                refs = sorted(set().union(*metrics.values()))
                cells.append(dict(alternative_id=aid,value=dict(kind="text",value=f"{len(metrics)} 项有依据"),
                    value_type="calculated",basis=dict(kind="calculation", method_id="count_distinct_shown_metrics",
                    method_version="1.0", input_refs=[dict(evidence_id=eid,version=v) for eid,v in refs])))
            else:
                cells.append(dict(alternative_id=aid,value=dict(kind="missing",reason="unavailable",explanation=gap),
                    value_type="calculated",basis=dict(kind="unavailable",explanation=gap)))
        rows.append(dict(capability_id=layer,label=label,cells=cells))
    return dict(block_id="professional_evidence_coverage",type="capability_matrix",title="专业指标 · 证据覆盖",rows=rows)
