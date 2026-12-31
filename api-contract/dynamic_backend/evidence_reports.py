"""Read-only projections of a task's active run, separate from writes and run leases."""
from collections import defaultdict
from datetime import timezone

from sqlalchemy import select

from . import schema as s
from .common import stamp, utcnow
from .media_data import MEDIA_SCALARS
from .independent_labs import LAB_FIELDS
from .price_data import fresh_at, validity


def evidence_wire(row):
    metadata = row["metadata_json"]
    source = dict(locator=row["locator_json"], collected_at=stamp(row["collected_at"]))
    if row["source_kind"] == "asset":
        source.update(kind="asset", asset_id=metadata["asset_id"])
    else:
        source.update(
            kind="web", source_id=row["document_id"],
            title=(metadata.get("title") or "公开来源")[:300], url=row["source_url"],
        )
    return dict(
        evidence_id=row["evidence_id"], version=row["version"],
        product_id=row["product_id"], variant_id=row["variant_id"],
        metric_id=row["metric_key"], value=row["value_json"],
        conditions=row["conditions_json"], evidence_type=row["evidence_type"],
        extraction_status=row["review_status"], source=source,
    )


def _snapshot(c, task):
    """Use the run, revision and result together, even during a same-revision refresh."""
    return c.execute(select(s.result.c.result_json).where(
        s.result.c.run_id == task["active_run_id"],
        s.result.c.task_revision == task["revision"],
        s.result.c.result_id == task["latest_result_id"],
    )).scalar() or {}


def _targets(result):
    return {item["product_id"] for alt in result.get("alternatives", []) for item in alt["items"]}


def _associations(c, run_id):
    return c.execute(select(s.association).where(
        s.association.c.run_id == run_id,
        s.association.c.decision.in_(("model_reference", "exact_variant")),
    )).mappings().all()


def _media_links(c, run_id):
    links = defaultdict(set)
    for row in _associations(c, run_id):
        links[row["document_id"], row["source_product_id"]].add(row["target_product_id"])
    return links


def _report(task, notices, **data):
    return dict(task_id=task["task_id"], run_id=task["active_run_id"],
                task_revision=task["revision"], notices=notices, **data)


def _price_refs(c, run_id):
    refs = defaultdict(list)
    rows = c.execute(
        select(s.evidence.c.document_id, s.evidence.c.evidence_id, s.evidence.c.version)
        .join(s.document).where(s.document.c.run_id == run_id, s.evidence.c.metric_key == "purchase_cost")
    ).mappings()
    for row in rows:
        refs[row["document_id"]].append(dict(evidence_id=row["evidence_id"], version=row["version"]))
    return refs


def _quote(doc, original, target, refs, now):
    selection = validity(original, now)
    collected = doc["collected_at"].replace(tzinfo=timezone.utc)
    if doc["source_kind"] == "asset":
        freshness = "image_capture_time_unknown"
    else:
        freshness = "fresh_snapshot" if fresh_at(collected, now) else "stale_snapshot"
    return dict(
        original, selection=selection, product_id=target, document_id=doc["document_id"],
        source_url=doc["source_url"], collected_at=stamp(collected),
        snapshot_sha256=doc["snapshot_sha256"], freshness=freshness,
        evidence_refs=list(refs) if selection in ("single_offer", "screenshot_confirmed") else [],
    )


def price_report(c, task):
    run_id = task["active_run_id"]
    active = _targets(_snapshot(c, task))
    refs = _price_refs(c, run_id)
    linked = defaultdict(list)
    for row in _associations(c, run_id):
        linked[row["document_id"]].append(row["target_product_id"])
    docs = c.execute(
        select(s.document, s.product_source.c.product_id).join(s.product_source)
        .where(s.document.c.run_id == run_id)
    ).mappings()
    now = utcnow().replace(tzinfo=timezone.utc)
    quotes = []
    for doc in docs:
        doc_id = doc["document_id"]
        for original in doc["metadata_json"].get("price_quotes", []):
            targets = linked[doc_id] if original["quote_kind"] == "official_store" else []
            for target in dict.fromkeys(targets or [doc["product_id"]]):
                if target in active:
                    quotes.append(_quote(doc, original, target, refs[doc_id], now))
    quotes.sort(key=lambda q: (
        q["selection"] not in ("single_offer", "screenshot_confirmed"), q["currency"] != "CNY",
        q["quote_kind"] == "official_store", q["freshness"] == "stale_snapshot",
    ))
    return _report(task, [
        "公开网页标价并非个性化到手价；不自动换汇、计算补贴或推断最低价。",
        "超过5分钟的报价快照标为陈旧，可刷新任务；刷新失败不会拿历史报价冒充新报价。",
    ], quotes=quotes)


def _published_measurement_targets(result):
    # A document may match the model of several SKUs, but its sample configuration
    # may only apply to one. Use the actual result cell, not all model-level links.
    targets = {}
    for alt in result.get("alternatives", []):
        if len(alt["items"]) == 1 and alt["items"][0]["quantity"] == 1:
            targets[alt["alternative_id"]] = alt["items"][0]["product_id"]
    visible = defaultdict(set)
    for block in result.get("blocks", []):
        if block["type"] != "metric_comparison":
            continue
        for cell in block["data"]:
            aid = cell["alternative_id"]
            if aid not in targets or cell["value"]["kind"] != "number":
                continue
            b = cell["basis"]
            for ref in b.get("refs", b.get("input_refs", [])):
                visible[(ref["evidence_id"],ref["version"])].add(targets[aid])
    return visible


def review_report(c, task):
    run_id = task["active_run_id"]
    result = _snapshot(c, task)
    allowed = {(r["evidence_id"], r["version"]) for r in result.get("evidence_refs", [])}
    visible = _published_measurement_targets(result)
    rows = c.execute(
        select(s.evidence, s.document.c.source_url, s.document.c.source_kind, s.document.c.platform_key,
               s.document.c.collected_at, s.document.c.metadata_json, s.document.c.snapshot_sha256)
        .join(s.document).where(s.document.c.run_id == run_id, s.evidence.c.metric_key.in_(MEDIA_SCALARS | set(LAB_FIELDS)),
                                s.evidence.c.evidence_type == "media_report")
    ).mappings()
    measurements = []
    for row in rows:
        if (row["evidence_id"], row["version"]) not in allowed:
            continue
        targets = visible.get((row['evidence_id'], row['version']))
        if targets:
            measurements.append(dict(target_product_ids=sorted(targets), evidence=evidence_wire(row)))
    return _report(task, [
        "只提供通过型号关联的媒体正文或公开实验表记录，视频时长、产品规格库和广告不作为实验室结果。",
        "测试项目、系统、样机和编码按来源披露；条件未完整核实时不进行跨来源排名或平均。充电曲线在通用结果指标中返回。",
    ], measurements=measurements)


def video_report(c, task):
    run_id = task["active_run_id"]
    primary = _targets(_snapshot(c, task))
    links = _media_links(c, run_id)
    # Load all bindings in one query. Retain unbound recordings with an empty target list.
    bindings = defaultdict(set)
    for doc_id, pid in c.execute(select(s.product_source.c.document_id, s.product_source.c.product_id)
                                 .join(s.document).where(s.document.c.run_id == run_id)):
        bindings[doc_id].add(pid)
    videos = []
    docs = c.execute(select(s.document).where(s.document.c.run_id == run_id)).mappings()
    for doc in docs:
        metadata = doc["metadata_json"].get("video_metadata")
        if not metadata:
            continue
        doc_id = doc["document_id"]
        targets = set()
        for pid in bindings[doc_id] or {None}:
            targets.update({pid} | links[doc_id, pid])
        videos.append(dict(
            document_id=doc_id, target_product_ids=sorted(targets & primary),
            source_url=doc["source_url"], collected_at=stamp(doc["collected_at"]),
            snapshot_sha256=doc["snapshot_sha256"], video=metadata,
        ))
    return _report(task, [
        "账号ID匹配不等于平台认证；作者身份与视频型号分别核对。",
        "目前只读取公开视频元数据；公开视频不保证匿名接口提供字幕，未将片长或分辨率作为商品测评。",
    ], videos=videos)
