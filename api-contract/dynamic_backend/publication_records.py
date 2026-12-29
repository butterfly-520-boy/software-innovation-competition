"""Write a single analysis batch's documents, product bindings and evidence.

Every write uses the caller's fenced transaction. Document positions remain
stable even when a source cannot be bound to a product.
"""
from collections import defaultdict
from datetime import datetime
import json

from sqlalchemy import insert, select

import models as m
from . import schema as s
from .common import digest, issue, uid, utcnow
from .identification import CAPACITY_FIELDS, Identity, listing_identity, match_identity
from .source_types import Fact
from .sources import PARSER_VERSION


def _selected_variants(task):
    pinned = defaultdict(set)
    selected = [item for alt in task["alternatives"] for item in alt["items"]]
    selected.extend(src["payload"] for src in task["inputs"] if src["kind"] == "product_ref")
    for item in selected:
        if item.get("variant_id"):
            pinned[item["product_id"]].add(item["variant_id"])
    return pinned


def _text_condition(key, label, value):
    return dict(key=key, label=label, value=dict(kind="text", value=value))


def _facts_by_metric(source, identity):
    groups = defaultdict(list)
    for fact in source.facts:
        groups[fact.key].append(fact)
    if identity.status == "identified" or CAPACITY_FIELDS.keys() & identity.attributes.keys():
        asset = source.source_kind == "asset"
        conditions = [_text_condition("ocr_model_version", "OCR模型", source.ocr_model_version)] if asset else []
        title = Fact(
            "listing_title", "来源商品标题", dict(kind="text", value=source.title),
            ("截图核对商品名：" if asset else "页面标题：") + source.title, conditions,
        )
        groups[title.key].append(title)
    return groups


def _evidence_row(doc, source, fact, product_id, variant_id):
    conditions = list(fact.conditions)
    if not any(entry["key"] == "configuration_scope" for entry in conditions):
        conditions.append(_text_condition(
            "configuration_scope", "配置范围", "按此页面实际展示记录；具体容量、地区和优惠条件未自动确认，不能作为完整套装结论。",
        ))
    conditions.append(_text_condition("snapshot_sha256", "原文快照SHA256", doc["snapshot_sha256"]))
    asset = source.source_kind == "asset"
    if asset:
        kind = "user_provided"
        locator = getattr(source, "asset_locators", {}).get(fact.key) or source.asset_locator
    else:
        locator = dict(kind="web", section=fact.excerpt[:300])
        if source.source_kind == "retailer" or fact.key == "purchase_cost":
            kind = "retailer_listing"
        elif source.source_kind == "manufacturer":
            kind = "manufacturer_spec"
        else:
            kind = "media_report"
    return dict(
        evidence_id=uid("evidence"), version=1, document_id=doc["document_id"],
        product_id=product_id, variant_id=variant_id, metric_key=fact.key,
        value_json=fact.value, conditions_json=conditions, locator_json=locator,
        evidence_type=kind, review_status="reviewed" if asset else "unverified",
        extractor_version=PARSER_VERSION,
    )


class PublicationRecords:
    """Per-run bindings only. Global product IDs are never a source of private evidence."""

    def __init__(self, repo, connection, task, issues):
        self.repo = repo
        self.connection = connection
        self.task = task
        self.problems = list(issues)
        self.pinned = _selected_variants(task)
        self.documents = []
        self.products = {}
        self.record_products = {}
        self.profiles = {}
        self.variants = {}
        self.evidence = []
        self.fact_lookup = {}

    def persist(self, records):
        for index, (input_index, source) in enumerate(records):
            identity = getattr(source, "identity", None) or listing_identity(source)
            doc = self._document(input_index, source, identity)
            self.connection.execute(insert(s.document).values(**doc))
            self.documents.append(doc)
            if source.status != "parsed":
                self.problems.append(issue("source_" + source.status, source.message, source.status == "unavailable"))
            if not source.title or source.status not in ("parsed", "metadata_only"):
                continue
            pid = self._bind_product(source, identity)
            if pid is None:
                continue
            self.record_products[index] = pid
            self.connection.execute(insert(s.product_source).values(product_id=pid, document_id=doc["document_id"]))
            self._persist_facts(doc, source, pid)

    def _document(self, index, source, identity):
        collected = datetime.fromisoformat(source.collected_at).replace(tzinfo=None) if source.collected_at else utcnow()
        metadata = dict(
            message=source.message, title=source.title, input_index=index, external_id=source.external_id,
            origin=source.origin, normalized_identity=identity.wire(), price_quotes=source.price_quotes,
            video_metadata=source.video_metadata,
        )
        storage = getattr(source, "storage_key", None)
        if source.source_kind == "asset":
            metadata.update(asset_id=source.asset_id, ocr_revision=source.ocr_revision)
            asset_id = self.task["inputs"][index]["payload"]["asset_id"]
            storage = self.repo.asset_for(self.task["guest_session_hash"], asset_id)["storage_key"]
        return dict(
            document_id=uid("document"), task_id=self.task["task_id"], run_id=self.task["run_id"],
            source_kind=source.source_kind, source_url=source.url or None,
            source_url_hash=digest(source.url) if source.url else None,
            platform_key=source.platform, collected_at=collected, snapshot_sha256=getattr(source, "sha256", None),
            storage_key=storage, fetch_status=source.status, parser_version=PARSER_VERSION, metadata_json=metadata,
        )

    def _bind_product(self, source, identity):
        pid = getattr(source, "confirmed_target_id", None) if source.source_kind == "asset" else None
        if pid:
            self.repo._product_visible(self.connection, self.task["guest_session_hash"], pid)
            raw = self.connection.execute(
                select(s.profile.c.normalized_json).where(s.profile.c.product_id == pid)
            ).scalar()
            current = Identity(**raw) if raw else identity
            if (identity.status == current.status == "identified"
                    and match_identity(current, identity)[0] in ("rejected", "ambiguous")):
                self.problems.append(issue("variant_mismatch", "截图中的配置与本轮商品不一致，已保留原图，未采用该报价。"))
                return None
            identity = current
            self.variants.setdefault(pid, None)
        else:
            pid = self.repo.save_product(self.connection, source)
            self.variants[pid] = self.repo.save_profile(self.connection, pid, identity)
        # A refreshed URL may now describe a different SKU. Do not bind its offer by product ID alone.
        if pid in self.pinned and self.pinned[pid] != {self.variants[pid]}:
            self.problems.append(issue("variant_mismatch", "来源未能核实选中的商品配置，请重新选择容量、销售版本或套装。"))
            return None
        self.products.setdefault(pid, source)
        self.profiles[pid] = identity
        return pid

    def _persist_facts(self, doc, source, pid):
        for facts in _facts_by_metric(source, self.profiles[pid]).values():
            if len({json.dumps(f.value, sort_keys=True) for f in facts}) > 1:
                self.problems.append(issue("ambiguous_metric", "同一来源含多种配置数值，未自动选取其中一项。"))
                continue
            fact = facts[0]
            row = _evidence_row(doc, source, fact, pid, self.variants[pid])
            self.connection.execute(insert(s.evidence).values(**row))
            fields = ("source_url", "source_kind", "platform_key", "collected_at", "metadata_json", "snapshot_sha256")
            wire = self.repo.evidence_wire({**row, **{key: doc[key] for key in fields}})
            m.Evidence.model_validate(wire)
            self.evidence.append((wire, fact.label))
            self.fact_lookup[wire["evidence_id"]] = fact
