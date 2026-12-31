"""Collect input, discovery and reference sources before locking the task.

Record indexes are local to this run. An enrichment may append a source and link
it to multiple targets, but must never reorder the records already in the batch.
"""
from dataclasses import dataclass, field

from .apple_store_price import discover_store_price
from .common import issue
from .discovery import Discovery
from .dji_store_price import discover_dji_store_price
from .identification import identify, listing_identity
from .iphone_memory import iphone_ram_reference
from .ocr_data import reviewed_source
from .review_library import supplemental_reviews
from .public_review_reuse import enrich_public_reviews
from .socpk_efficiency import OFFICIAL_CHIP_FIELD
from .source_types import ParsedSource
from .sources import normalize_url, text_urls
from .storefront import jd_ranked_identities
from .repository import AGENT_SOURCE_PRIORITY


PRICE_PROVIDERS = {"Apple": discover_store_price, "DJI": discover_dji_store_price}
Record = tuple[int, ParsedSource]


@dataclass
class SourceBatch:
    records: list[Record] = field(default_factory=list)
    issues: list[dict] = field(default_factory=list)
    attempts: list[tuple[int, Discovery]] = field(default_factory=list)


class SourcePipeline:
    """Per-run provider orchestration. All adapters use the backend's caches."""

    def __init__(self, backend, task):
        self.backend = backend
        self.task = task
        self.force = task.get("reason") == "refresh"
        self.batch = SourceBatch()
        self.records = self.batch.records

    def priority_model(self, *kinds):
        plan = self.task.get("constraints_json", {}).get(AGENT_SOURCE_PRIORITY)
        if (isinstance(plan,dict) and self.force and self.task.get("run_id")
                and plan.get("run_id") == self.task["run_id"] and plan.get("kind") in kinds):
            return plan.get("model_key")
        return None

    def preferred_targets(self, targets, *kinds):
        # Preserve every original record index. Only the bounded lookup order changes.
        rows = list(enumerate(targets))
        target = self.priority_model(*kinds)
        if target:
            rows.sort(key=lambda entry: entry[1][1].identity.model_key != target)
        return rows

    def collect(self) -> SourceBatch:
        self._read_inputs()
        self._resolve_queries()
        # Later references must not become independent shopping targets.
        targets = tuple(self.records)
        self._memory_references(targets)
        self._official_specs(targets)
        enrich_public_reviews(self, targets)
        self._headphone_reviews(targets)
        self._phone_tests(targets)
        self._recordings()
        self._chip_curves(targets)
        self._store_prices(targets)
        for _, source in self.records:
            if source.raw is not None:
                source.sha256, source.storage_key = self.backend._write_raw(source.raw)
        return self.batch

    def _read_inputs(self):
        inputs = self.task["inputs"]
        refs = [i["payload"]["product_id"] for i in inputs if i["kind"] == "product_ref"]
        refs.extend(i["product_id"] for a in self.task["alternatives"] for i in a["items"])
        queries = [i["payload"]["text"] for i in inputs if i["kind"] == "query"]
        derived = self.backend.repo.indexed_sources(refs, queries)
        seen = set()

        def add_url(index, url, title=None, *, explicit=False):
            if url in seen or (not explicit and len(seen) >= 20):
                return
            seen.add(url)
            source = self.backend.collect(url, title, force=self.force)
            self.records.append((index, source))

        for index, item in enumerate(inputs):
            payload = item["payload"]
            if item["kind"] == "link":
                add_url(index, normalize_url(payload["url"]), payload.get("shared_title"), explicit=True)
            elif item["kind"] == "asset_ref":
                self.records.append((index, self._read_asset(payload)))
            elif item["kind"] in ("query", "text"):
                for url in text_urls(payload["text"]):
                    add_url(index, url)
        for url in derived:
            add_url(0, url)
        unresolved = {p.external_id: index for index, p in self.records
                      if p.platform == "jd" and p.external_id and not p.title}
        for sku, source in jd_ranked_identities(self.backend, unresolved, force=self.force).items():
            self.records.append((unresolved[sku], source))
        for _, source in self.records:
            source.identity = listing_identity(source)

    def _read_asset(self, payload):
        repo = self.backend.repo
        owner = self.task["guest_session_hash"]
        asset = repo.asset_for(owner, payload["asset_id"])
        revision = payload.get("ocr_revision")
        report = repo.ocr_internal(owner, asset["asset_id"], revision)
        if report and report["state"] == "reviewed" and revision is not None:
            return reviewed_source(report, asset)
        instruction = "识别候选已准备，请核对型号和价格类型后再用于分析。" if report else "请先进行OCR识别与用户核对。"
        source = ParsedSource("", None, "asset", "awaiting_extraction", "截图已保存；" + instruction)
        source.asset_id = asset["asset_id"]
        source.ocr_revision = report["revision"] if report else None
        source.sha256 = asset["sha256"]
        return source

    def _resolve_queries(self):
        seen = {p.identity.model_key for _, p in self.records if p.identity.status == "identified"}
        attempts = 0
        for index, item in enumerate(self.task["inputs"]):
            if item["kind"] != "query":
                continue
            requested = identify(item["payload"]["text"])
            if requested.status != "identified" or requested.model_key in seen:
                continue
            if attempts >= 2:
                break
            attempts += 1
            seen.add(requested.model_key)
            discovered = self.backend.discovery.discover(requested, force=self.force)
            self.batch.attempts.append((-1, discovered))
            matched = False
            for url in discovered.candidates[:1]:
                source = self.backend.collect(url, force=self.force)
                source.origin = "query_discovery"
                source.identity = listing_identity(source)
                matched = source.identity.status == "identified" and source.identity.model_key == requested.model_key
                if not matched:
                    source.title = None
                    source.facts = []
                    source.status = "missing_data"
                    source.message = "发现页面与请求机型不一致，未采用其字段。"
                    source.identity = identify(None)
                self.records.append((index, source))
            if requested.attributes:
                self.batch.issues.append(issue("query_variant_unverified", "名称搜索返回机型参考，容量及地区等配置尚未验证为具体SKU。"))
            if not matched and requested.category == "phone":
                found, lookups = self.backend.socpk.discover(requested, force=self.force)
                first = len(self.records)
                for offset, source in enumerate(found):
                    source.origin = "media_discovery" if offset else "query_discovery"
                    if offset:
                        source.for_records = [first]
                    self.records.append((index, source))
                self.batch.attempts.extend((first if found else -1, lookup) for lookup in lookups)

    def _memory_references(self, targets):
        by_model = {}
        for position, (index, target) in enumerate(targets):
            identity = target.identity
            key = identity.model_key
            if identity.brand != "Apple" or identity.category != "phone" or not key:
                continue
            if (identity.attributes.get("ram_gb") or identity.attributes.get("ram_status")
                    or any(fact.key == "ram_gb" for fact in target.facts)):
                continue
            if key not in by_model:
                if len(by_model) >= 2:
                    continue
                reference = iphone_ram_reference(identity, self.backend.fetch_public, force=self.force)
                by_model[key] = reference
                if reference:
                    self.records.append((index, reference))
            if by_model[key]:
                by_model[key].for_records.append(position)

    def _official_specs(self, targets):
        extra = 0
        for position, (index, target) in self.preferred_targets(targets, 'official'):
            identity = target.identity
            if target.source_kind == "manufacturer" or identity.status != "identified":
                continue
            supplied = [s.url for _, s in targets if s.source_kind == "manufacturer"
                        and s.identity.model_key == identity.model_key]
            if supplied:
                attempt = Discovery("provided", "用户已提供对应型号官网资料，直接核对。",
                                    identity.model_key, candidates=supplied)
                self.batch.attempts.append((position, attempt))
                continue
            attempt = self.backend.discovery.discover(identity, force=self.force)
            self.batch.attempts.append((position, attempt))
            for url in attempt.candidates:
                existing = next((s for _, s in self.records if s.url == url), None)
                if existing:
                    if position not in existing.for_records:
                        existing.for_records.append(position)
                    continue
                if extra >= 4:
                    self.batch.issues.append(issue("discovery_limit", "本次自动补查最多4个官方页面，其余候选已记录。"))
                    break
                source = self.backend.collect(url, force=self.force)
                source.origin = "official_discovery"
                source.for_records = [position]
                source.identity = listing_identity(source)
                self.records.append((index, source))
                extra += 1

    def _headphone_reviews(self, targets):
        seen = set()
        added = 0
        for position, (index, target) in self.preferred_targets(targets, 'media'):
            identity = target.identity
            if (target.source_kind == "media" or identity.status != "identified"
                    or identity.category != "headphones" or identity.model_key in seen):
                continue
            if added >= 2:
                self.batch.issues.append(issue("media_discovery_limit", "本次最多自动补查2篇媒体测评，其余可手动补充。"))
                break
            seen.add(identity.model_key)
            if any(s.source_kind == "media" and s.identity.model_key == identity.model_key for _, s in self.records):
                continue
            attempt = self.backend.media_discovery.discover(identity, force=self.force)
            attempt.provider = "soundguys"
            self.batch.attempts.append((position, attempt))
            for url in attempt.candidates[:1]:
                source = self._media_page(url, [position])
                self.records.append((index, source))
                added += 1

    def _media_page(self, url, positions):
        source = self.backend.collect(url, force=self.force)
        source.origin = "media_discovery"
        source.for_records = list(positions)
        source.identity = identify(source.title, source.brand, source.category, source.model_hint, source.source_kind)
        return source

    def _phone_tests(self, targets):
        seen = set()
        for position, (index, target) in self.preferred_targets(targets, 'media'):
            identity = target.identity
            if (target.source_kind == "media" and not target.video_metadata
                    or identity.status != "identified" or identity.category != "phone" or identity.model_key in seen):
                continue
            if len(seen) >= 2:
                self.batch.issues.append(issue("socpk_limit", "本次最多自动补查2个整机型号，其余可分批查询。"))
                break
            seen.add(identity.model_key)
            found, lookups = self.backend.socpk.discover(identity, force=self.force)
            self.batch.attempts.extend((position, lookup) for lookup in lookups)
            for source in found:
                source.for_records = [position]
                self.records.append((index, source))
            for source in supplemental_reviews(self.backend.collect, identity, force=self.force):
                if any(s.url == source.url for _, s in self.records):
                    continue
                source.origin = "media_discovery"
                source.for_records = [position]
                self.records.append((index, source))

    def _recordings(self):
        # Only follow URLs attached by an earlier test provider.
        seen = {s.url for _, s in self.records}
        count = 0
        for _, lab in tuple(self.records):
            for url in lab.related_videos:
                if count >= 2:
                    return
                if url in seen:
                    continue
                source = self._media_page(url, lab.for_records)
                if source.video_metadata:
                    source.video_metadata["discovered_from"] = lab.url
                self.records.append((0, source))
                seen.add(source.url)
                count += 1

    def _chip_curves(self, targets):
        by_index = {}
        seen = set()
        for position, (_, target) in self.preferred_targets(targets, 'official', 'media'):
            identity = target.identity
            if (identity.category != "phone" or identity.status != "identified"
                    or target.source_kind not in ("manufacturer", "retailer") or identity.model_key in seen):
                continue
            seen.add(identity.model_key)
            sources = [p for _, p in self.records if p.source_kind == "manufacturer"
                       and p.identity.model_key == identity.model_key and p.identity.status == "identified"
                       and (p is target or "sales_region" not in identity.attributes)]
            chips = {fact.value["value"] for p in sources for fact in p.facts
                     if fact.key == OFFICIAL_CHIP_FIELD and fact.value["kind"] == "text"}
            if len(chips) == 1:
                by_index[position] = (identity, chips.pop())
            if len(by_index) >= 2:
                break
        found, attempts = self.backend.chip_efficiency.discover(by_index, force=self.force)
        self.batch.attempts.extend(attempts)
        for position, source in found:
            self.records.append((self.records[position][0], source))

    def _store_prices(self, targets):
        by_config = {}
        for position, (index, target) in self.preferred_targets(targets, 'price'):
            identity = target.identity
            fetcher = PRICE_PROVIDERS.get(identity.brand)
            if not identity.model_key or not fetcher or target.source_kind not in ("manufacturer", "retailer"):
                continue
            attrs = identity.attributes
            if attrs.get("sales_region") not in (None, "china") or "ambiguous" in attrs.values():
                continue
            if any(q["selection"] == "single_offer" and q["currency"] == "CNY" for q in target.price_quotes):
                continue
            key = (identity.model_key, attrs.get("storage_gb"), attrs.get("package"))
            if key not in by_config:
                if len(by_config) >= 4:
                    continue
                quote = fetcher(identity, self.backend.fetch_public, force=self.force)
                by_config[key] = quote
                if quote is not None:
                    self.records.append((index, quote))
            if by_config[key] is not None:
                by_config[key].for_records.append(position)
