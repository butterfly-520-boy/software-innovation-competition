"""Fictional records only. No shopping site, review media or trained model is used."""

from copy import deepcopy
from decimal import Decimal

STAMP = "2026-11-10T09:00:00+08:00"
SCENARIOS = (
    "single_product", "same_category", "cross_category", "needs_confirmation",
    "partial_source_failure", "stale_result", "failed_run",
)
CATEGORIES = {
    "phone": "手机", "tablet": "平板", "laptop": "笔记本", "camera": "相机",
    "headphones": "耳机", "smartwatch": "智能手表",
}
CATALOG = [
    ("phone_a", "phone", "演示手机A", "4999.00", 210.0),
    ("phone_b", "phone", "演示手机B", "5499.00", 225.0),
    ("tablet_a", "tablet", "演示平板A", "2999.00", 480.0),
    ("laptop_a", "laptop", "演示笔记本A", "6999.00", 1400.0),
    ("camera_a", "camera", "演示相机A套装", "5999.00", 680.0),
    ("headphones_a", "headphones", "演示耳机A", "999.00", 250.0),
    ("smartwatch_a", "smartwatch", "演示手表A", "1499.00", 45.0),
]


def products():
    return {
        pid: {
            "product_id": pid, "category_id": cat, "brand": "MOCK", "model": name,
            "aliases": [pid, name],
            "variants": [{"variant_id": f"variant_{pid}", "product_id": pid,
                          "label": "模拟配置（相机含示例镜头）", "attributes": []}],
            "available_metric_ids": ["purchase_cost", "carry_weight"] + (["power_curve"] if cat == "phone" else []),
        }
        for pid, cat, name, price, weight in CATALOG
    }


def evidence_catalog():
    records = {}
    for pid, cat, name, price, weight in CATALOG:
        values = {
            "purchase_cost": {"kind": "money", "amount": price, "currency": "CNY"},
            "carry_weight": {"kind": "number", "value": weight, "unit": "g"},
        }
        if cat == "phone":
            values["power_curve"] = {
                "kind": "series", "x_unit": "s", "y_unit": "W",
                "points": [{"x": 0.0, "y": 4.0}, {"x": 60.0, "y": 4.5 if pid == "phone_a" else 5.2},
                           {"x": 120.0, "y": None}, {"x": 180.0, "y": 4.6}],
            }
        for metric, value in values.items():
            eid = f"evidence_{pid}_{metric}"
            records[eid] = {
                "evidence_id": eid, "version": 1, "product_id": pid,
                "variant_id": f"variant_{pid}", "metric_id": metric, "value": value,
                "conditions": [
                    {"key": "test_protocol", "label": "测试口径",
                     "value": {"kind": "text", "value": "仅用于契约演示的虚构口径"}},
                ],
                "evidence_type": "user_provided", "extraction_status": "reviewed",
                "source": {"kind": "web", "source_id": "mock_lab", "title": "模拟证据，非真实测评",
                           "url": f"https://reviews.example.invalid/{pid}/{metric}",
                           "published_at": STAMP, "collected_at": STAMP,
                           "locator": {"kind": "web", "section": metric}},
            }
    return records


def alternative(pid):
    return {"alternative_id": f"alternative_{pid}", "label": products()[pid]["model"],
            "items": [{"product_id": pid, "variant_id": f"variant_{pid}", "quantity": 1}]}


def request_body(scenario="single_product"):
    ids = ["phone_a", "phone_b"] if scenario == "same_category" else ["phone_a", "camera_a"] if scenario == "cross_category" else ["phone_a"]
    return {
        "inputs": [{"kind": "query", "entry": "search", "payload": {"text": "模拟选购分析"}}],
        "alternatives": [] if scenario == "needs_confirmation" else [alternative(pid) for pid in ids],
        "constraints": {"budget": {"amount": "6000.00", "currency": "CNY", "basis": "total_purchase"},
                        "use_cases": ["旅行影像"], "priorities": [], "owned_items": []},
    }


def capabilities():
    base = ["purchase_cost", "carry_weight"]
    return {
        "categories": [{"category_id": key, "label": label,
                        "metric_ids": base + (["power_curve"] if key == "phone" else []),
                        "supported_block_types": ["summary", "metric_comparison", "capability_matrix", "evidence_issues"] + (["series_chart"] if key == "phone" else [])}
                       for key, label in CATEGORIES.items()],
        "metrics": [
            {"metric_id": "purchase_cost", "label": "方案购买成本", "unit": "CNY",
             "category_ids": list(CATEGORIES), "required_condition_keys": ["test_protocol"]},
            {"metric_id": "carry_weight", "label": "方案携带重量", "unit": "g",
             "category_ids": list(CATEGORIES), "required_condition_keys": ["test_protocol"]},
            {"metric_id": "power_curve", "label": "模拟功耗序列", "unit": "W",
             "category_ids": ["phone"], "required_condition_keys": ["test_protocol"]},
        ],
        "sources": [{"source_id": "mock_lab", "label": "虚构演示资料库", "status": "mock_only"}],
        "input_kinds": ["query", "product_ref", "link", "asset_ref", "text"],
        "upload_max_bytes": 10485760, "upload_mime_types": ["image/png", "image/jpeg", "image/webp"],
        "search_limit_max": 50, "idempotency_ttl_seconds": 86400,
    }


def make_result(task, run_id, result_id, records, scenario):
    """Build deterministic display data from a frozen mock evidence snapshot."""
    alternatives = deepcopy(task["alternatives"])
    all_refs = {}

    def ref(record):
        obj = {"evidence_id": record["evidence_id"], "version": record["version"]}
        all_refs[(obj["evidence_id"], obj["version"])] = obj
        return obj

    def total(alt, metric):
        items = alt["items"]
        # Demonstrates explicit incremental-spend accounting, not price prediction.
        if metric == "purchase_cost" and (task["constraints"].get("budget") or {}).get("basis") == "incremental_spend":
            owned = {(i["product_id"], i.get("variant_id")) for i in task["constraints"]["owned_items"]}
            payable = [i for i in items if (i["product_id"], i.get("variant_id")) not in owned]
        else:
            payable = items
        relevant = [records[f"evidence_{i['product_id']}_{metric}"] for i in payable]
        # Even a zero incremental cost retains the owned-item evidence basis.
        basis_records = relevant or [records[f"evidence_{i['product_id']}_{metric}"] for i in items]
        if metric == "purchase_cost":
            amount = sum((Decimal(r["value"]["amount"]) * item["quantity"] for r, item in zip(relevant, payable)), Decimal(0))
            value = {"kind": "money", "amount": f"{amount:.2f}", "currency": "CNY"}
        else:
            amount = sum(r["value"]["value"] * item["quantity"] for r, item in zip(relevant, payable))
            value = {"kind": "number", "value": float(amount), "unit": "g"}
        return {"alternative_id": alt["alternative_id"], "value": value,
                "value_type": "calculated", "basis": {"kind": "calculation", "method_id": f"sum_{metric}",
                "method_version": "mock_1", "input_refs": [ref(r) for r in basis_records]}}

    blocks = []
    for metric, label, unit in [("purchase_cost", "模拟方案成本", "CNY"), ("carry_weight", "模拟携带重量", "g")]:
        blocks.append({"block_id": f"block_{metric}", "type": "metric_comparison", "title": label,
                       "metric_id": metric, "unit": unit, "comparability": "comparable",
                       "conditions_note": "仅相同虚构口径用于渲染；不代表真实跨媒体数据可比。",
                       "data": [total(alt, metric) for alt in alternatives]})
    series = []
    matrix = []
    for alt in alternatives:
        if len(alt["items"]) == 1 and alt["items"][0]["product_id"].startswith("phone_"):
            pid = alt["items"][0]["product_id"]
            r = records[f"evidence_{pid}_power_curve"]
            series.append({"alternative_id": alt["alternative_id"], "points": deepcopy(r["value"]["points"]),
                           "value_type": "user_provided", "basis": {"kind": "evidence", "refs": [ref(r)]}})
        matrix.append({"alternative_id": alt["alternative_id"],
                       "value": {"kind": "missing", "reason": "unavailable", "explanation": "未模拟该方案的同条件画质测量"},
                       "value_type": "media_report", "basis": {"kind": "unavailable", "explanation": "不能据无数据判定画质胜负"}})
    if series:
        blocks.append({"block_id": "block_power", "type": "series_chart", "title": "虚构功耗序列（含缺失点）",
                       "metric_id": "power_curve", "x_axis": {"label": "时间", "unit": "s"},
                       "y_axis": {"label": "功耗", "unit": "W"}, "comparability": "comparable",
                       "conditions_note": "虚构同条件序列；y=null显示断点，不能画为0。", "series": series})
    blocks.append({"block_id": "block_matrix", "type": "capability_matrix", "title": "证据覆盖",
                   "rows": [{"capability_id": "same_condition_image_quality", "label": "同条件画质", "cells": matrix}]})
    budget = task["constraints"].get("budget")
    budget_text = f"当前预算为{budget['amount']} {budget['currency']}。" if budget else "未设置预算。"
    refs = list(all_refs.values())
    blocks.insert(0, {"block_id": "block_summary", "type": "summary", "title": "模拟结果说明",
                      "claims": [{"text": f"本结果只用于接口联调，不是购买建议。{budget_text}",
                                  "evidence_refs": refs, "scope": "模拟任务与虚构方案"}]})
    if scenario == "partial_source_failure":
        blocks.append({"block_id": "block_issues", "type": "evidence_issues", "title": "模拟来源失败",
                       "issues": [{"code": "source_unavailable", "message": "一个模拟来源不可达，保留已有证据。",
                                   "source_id": "mock_lab", "evidence_refs": [], "retryable": True}]})
    return {"result_id": result_id, "task_id": task["task_id"], "task_revision": task["revision"],
            "run_id": run_id, "schema_version": 1, "quality": "partial", "alternatives": alternatives,
            "blocks": blocks, "evidence_refs": refs, "model_version": "mock_no_model",
            "rules_version": "mock_1", "created_at": STAMP}
