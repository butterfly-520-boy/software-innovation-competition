"""Published SOCPK mobile board-power curves, matched to confirmed chipset labels."""
from collections import defaultdict
from dataclasses import replace
import json
import math
import re
import unicodedata

from .chart_codec import decode_chart
from .discovery import Discovery
from .price_data import condition
from .public_data import bundle_artifacts
from .socpk_data import ROOT
from .source_types import Fact, ParsedSource, SourceFailure

CURVES = {
    "mobile-soc-spec26": "SPEC CPU 2026 单核",
    "mobile-soc-efficiency-gb7": "Geekbench 多核",
    "mobile-soc-efficiency-snl": "3DMark Steel Nomad Light GPU",
}
OFFICIAL_CHIP_FIELD = "chipset_name"
METRIC_PREFIX = "soc_efficiency_"


def chip_key(label):
    text = unicodedata.normalize("NFKC", label or "").strip().lower()
    text = re.sub(r"[™®©]", "", text)
    # Keep all model suffixes and qualifiers; only normalize brand language and whitespace.
    text = re.sub(r"^(?:apple|苹果|qualcomm|高通|mediatek|联发科)\s*", "", text)
    text = text.replace("骁龙", "snapdragon").replace("天玑", "dimensity")
    return "".join(text.split())


def chart_variants(slug, meta):
    suite = meta.get("suite")
    if slug == "mobile-soc-spec26":
        core = meta.get("coreGroup")
        if suite not in ("INT", "FP") or core not in ("super", "medium"):
            return None
        kind = "性能核组" if core == "super" else "次级核心组"
        workload = "整数" if suite == "INT" else "浮点"
        return f"spec26_{suite.lower()}_{core}", f"SPEC CPU 2026 · {workload} · {kind}"
    if slug == "mobile-soc-efficiency-gb7":
        if suite not in ("GB6", "GB7"):
            return None
        return suite.lower(), f"Geekbench {suite[-1]} · 多核"
    return "snl", "3DMark Steel Nomad Light · GPU"


def decode_points(encoded):
    values = decode_chart(encoded)
    if not isinstance(values, list) or not 2 <= len(values) <= 1000:
        return None
    if any(not isinstance(point, list) or len(point) != 2 for point in values):
        return None
    if any(not isinstance(v, (int, float)) or not math.isfinite(v) or v <= 0 for point in values for v in point):
        return None
    points = [dict(x=round(power, 6), y=round(score, 6)) for power, score in values]
    if any(a["x"] >= b["x"] for a, b in zip(points, points[1:])):
        return None
    return points


class SOCPKChipEfficiency:
    def __init__(self, fetch):
        self.fetch = fetch

    def discover(self, targets, force=False):
        """Return source records per target index; chip identity was established upstream."""
        if not targets:
            return [], []
        records, attempts = [], []
        for slug in CURVES:
            url = f"{ROOT}/chart/{slug}"
            matched = defaultdict(list)
            try:
                meta_art = self.fetch(f"{ROOT}/api/pages/{slug}", force=force)
                meta = json.loads(meta_art.raw)
                config = meta.get("config", {})
                if (meta.get("slug") != slug or config.get("xUnit") != "W" or config.get("yUnit") != "分"
                    or not isinstance(meta.get("series"), list) or not meta.get("dataVersion")):
                    raise ValueError("Unexpected power efficiency chart")
                for row in meta["series"][:2000]:
                    if not isinstance(row, dict) or not isinstance(row.get("meta"), dict):
                        continue
                    names = {chip_key(row[k]) for k in ("name", "name_en") if isinstance(row.get(k), str)}
                    for ix, (_, chip) in targets.items():
                        if chip_key(chip) in names:
                            matched[ix].append(row)
                if not matched:
                    continue
                data_art = self.fetch(f"{ROOT}/api/pages/{slug}/data", force=force)
                data = json.loads(data_art.raw)
                if data.get("v") != 1 or data.get("dataVersion") != meta["dataVersion"]:
                    raise ValueError("Chart revision mismatch")
                payload = {row["id"]: row["p"] for row in data["series"]}
                if len(payload) != len(data["series"]):
                    raise ValueError("Duplicate series IDs")
                snapshot = bundle_artifacts([meta_art, data_art])
                for ix, rows in matched.items():
                    identity, chip = targets[ix]
                    variants = defaultdict(list)
                    for row in rows:
                        group = chart_variants(slug, row["meta"])
                        if group is not None:
                            variants[group].append(row)
                    facts = []
                    for (metric, label), same_group in variants.items():
                        if len(same_group) != 1 or same_group[0]["id"] not in payload:
                            continue
                        row, = same_group
                        try:
                            points = decode_points(payload[row["id"]])
                        except (TypeError, ValueError):
                            continue
                        if points is None:
                            continue
                        facts.append(Fact(METRIC_PREFIX + metric, label,
                            dict(kind="series", x_unit="W", y_unit="分", points=points),
                            f"{chip} · {label} · series {row['id']}",
                            [condition("publisher", "测评媒体", "极客湾 SOCPK"),
                             condition("test_protocol", "测试项目", label),
                             condition("measurement_scope", "范围", "芯片测试样机的主板功耗"),
                             condition("chipset", "搭载芯片", chip),
                             condition("dataset_version", "数据版本", meta["dataVersion"]),
                             condition("series_id", "数据系列", row["id"]),
                             condition("sample_format", "数据形式", "发布者拟合曲线" if row["meta"].get("fitted") else "发布者列出的采样点"),
                             condition("core", "核心", row["meta"].get("coreName") or "来源未披露"),
                             condition("benchmark_description", "来源口径", meta.get("subtitle_zh") or "见资料原页")]))
                    if not facts:
                        continue
                    parsed = ParsedSource(url, "socpk", "media", "parsed",
                        "按官网确认的芯片名称关联极客湾测试。实测为来源样机的主板功耗与跑分。",
                        title=identity.model + " · " + chip + " · " + CURVES[slug], brand=identity.brand, category="phone",
                        model_hint=identity.model, external_id=slug + ":" + identity.model_key + ":" + chip_key(chip),
                        identity_status="source_extracted", facts=facts, raw=snapshot,
                        collected_at=min(meta_art.collected_at, data_art.collected_at), origin="media_discovery")
                    parsed.identity = replace(identity, scope="model", attributes={})
                    parsed.for_records = [ix]
                    records.append((ix, parsed))
                    attempts.append((ix, Discovery("found", "已匹配官方芯片型号和独立测试项目。",
                        identity.model_key, url, candidates=[url], provider="geekerwan_chip_efficiency",
                        steps=[meta_art.step(), data_art.step()])))
            except (KeyError, ValueError, TypeError, SourceFailure, OSError):
                for ix, (identity, _) in targets.items():
                    attempts.append((ix, Discovery("unavailable", "芯片表暂不可解析，未填入估计数据。",
                        identity.model_key, url, provider="geekerwan_chip_efficiency")))
        return records, attempts
