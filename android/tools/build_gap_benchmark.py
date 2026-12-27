"""Rebuild debug-only audit tasks from archived public records, without a network call.

Run with --check to verify the packaged data against the original local snapshots.
Only the five input strings, product, category and requested fields are task input.
Source metadata and the independently assigned labels are evaluator-only.
"""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path

import gap_holdout


ANDROID = Path(__file__).resolve().parents[1]
ARCHIVE = ANDROID.parent / "output"
ASSET = ANDROID / "app/src/debug/assets/gap_benchmark.json"
FIELDS = ("storage", "ram", "price", "terms", "protocol")
HOLDOUT = ASSET.with_name("gap_holdout.json")
JD = "storefront/catalog.json"
APPLE = "workspace-019/verified-data.json"
DJI = "pricing-ui/live-price-verification.json"
BATTERY = "chinese-media/public-decoder-verification.json"
AUDIO = "domain-learning-stage3/battery-source-excerpts.json"


def build(holdout=False):
    files = {}
    sources = {}
    cases = []

    def read(path):
        raw = (ARCHIVE / path).read_bytes()
        files[path] = sha256(raw).hexdigest()
        return json.loads(raw.decode("utf-8-sig"))

    def source(key, category, product, path, url, title, **fields):
        if key in sources or not url.startswith("https://"):
            raise ValueError(key)
        sources[key] = {
            "id": key, "category": category, "product": product, "archive": path,
            "url": url, "title": title, **fields,
        }

    catalog = {
        item["sku"]: (group, item)
        for group in read(JD)["categories"] for item in group["products"]
    }

    def jd(sku, product, capacity=None, terms=None, *, storage=None):
        group, item = catalog[sku]
        title = item["title"]
        if any(fragment and fragment not in title for fragment in (capacity, terms, storage)):
            raise ValueError(f"Review changed JD title for SKU {sku}")
        # For these explicitly reviewed SKU titles the first value denotes RAM.
        ram = None
        if capacity:
            ram, storage = capacity.replace("+", " ").split()
            ram = ram.removesuffix("GB").removesuffix("G") + " GB"
        if storage:
            storage = storage.replace("GB", "G").replace("G", " GB").replace("T", " TB")
        source(f"jd-{sku}", group["label"], product, JD, item["url"], title,
               collected_at=group["collected_at"], listing=group["source_url"],
               facts={"storage": storage, "ram": ram, "terms": terms})

    prefix = "H" if holdout else "G"
    captured = read(APPLE)
    rows = {}

    def battery(key, url):
        if not rows:
            rows.update((row["id"], row) for row in read(BATTERY)["rows"])
        row = rows[key]
        product = row["group"] + " " + row["name"]
        source(f"socpk-{key}", "手机", product, BATTERY, url,
               product + " · 整机续航 5.0", video=row["meta"]["videoUrl"],
               facts={"protocol": "极客湾整机续航 5.0，" + row["meta"]["systemVersion"]})

    def task(key, required, missing, **changed):
        record = sources[key]
        values = dict.fromkeys(FIELDS) | record["facts"]
        overrides = {name: value for name, value in changed.items() if values[name] != value}
        if changed != overrides:
            raise ValueError(f"No-op transformation: {key}")
        # The labels never determine the text passed to either detector.
        cases.append({
            "id": f"{prefix}{len(cases) + 1:02d}", "category": record["category"],
            "product": record["product"], "sources": [key],
            "kind": "controlled" if changed else "observed",
            "modified_fields": list(changed), "input": values | changed,
            "required": required.split(), "expected": missing.split(),
        })

    if holdout:
        gap_holdout.load(jd, source, read, battery, captured["battery_source"], task)
    else:
        development(jd, source, read, battery, captured, task)

    return {
        "version": 1, "label_origin": "AI 来源复核与受控设计，未经独立人工标注",
        "scope": "仅检查指定字段。历史资料不代表当前报价；缺项指题面信息不足，不判断网页现状。",
        "rubric": {
            "storage": "明确的机身或硬盘存储容量。流量、营销描述不计。",
            "ram": "明确的运行内存容量。未指明容量的版本名不计。",
            "price": "明确的整件商品报价。仅有优惠差额、折扣率或待核实不计。",
            "terms": "明确报价性质或具体优惠门槛、比例。无需验证个人结算资格。",
            "protocol": "可识别的测试项目版本或具体测试设置。仅给结果、笼统描述不计。",
        },
        "archive_sha256": files, "sources": list(sources.values()), "cases": cases,
    }


def development(jd, source, read, battery, captured, task):
    jd("100411733908", "REDMI K90 至尊版", "16GB+512GB")
    jd("100245296781", "联想小新 Pro 16", "32G 1T")
    jd("100268864941", "科大讯飞 P90")
    jd("10235027916953", "vivo X500", "12+512G", "国补15%")
    jd("100209512293", "华为 FreeBuds SE 4 ANC")
    jd("100319918295", "联想拯救者 Y7000P 2026", "16G 1T")
    jd("100287692537", "科大讯飞 T90", "8+512G")
    jd("100209286809", "Apple iPhone Air", terms="【需现场激活】【联通补贴】", storage="256GB")
    jd("100316074635", "REDMI K90 至尊版", "16GB+256GB")
    jd("100057734134", "华为 FreeBuds SE 2")
    jd("100238012039", "联想 ThinkBook 14+ 2026", "32G 1T", "国家补贴15%")
    jd("100388725886", "华为 MatePad SE 焕新版", "8GB+256GB")
    jd("100341502144", "科大讯飞 S90", "6+256G")
    jd("100335917036", "科大讯飞 S90 Pro", "8+256G")
    jd("100362188582", "vivo S60", "16+512G")
    jd("100433748810", "联想 ThinkBook 16+ 2026", "16G 1T")
    jd("100142621566", "Apple AirPods 4")
    jd("100302336064", "华为 Mate X7 典藏版", "16GB+512GB")
    jd("100281811688", "大疆 Osmo Nano 标准版", storage="128GB")
    jd("100309334051", "机械革命无界 14S 2026", "12G 500G")

    store = captured["store"]
    for quote in store["quotes"]:
        if quote["currency"] != "CNY" or quote["quote_kind"] != "official_store":
            raise ValueError("Unexpected Apple price scope")
        storage, terms = quote["configuration"].split(" · ")
        source(quote["listing_sku"], "手机", "Apple iPhone 17", APPLE, store["url"],
               quote["configuration"], collected_at=store["collected_at"],
               facts={"storage": storage, "price": quote["amount"] + " 元", "terms": terms})
    for quote in read(DJI)["prices"]["quotes"]:
        if quote["currency"] != "CNY" or quote["quote_kind"] != "official_store":
            raise ValueError("Unexpected DJI price scope")
        name, terms = quote["configuration"].split(" · ")
        source(name, "影像", "大疆 " + name, DJI, quote["source_url"], quote["configuration"],
               collected_at=quote["collected_at"], facts={"price": quote["amount"] + " 元", "terms": terms})

    # Only retain the cited test conditions. Do not export the review text or user data.
    review = next(r for r in read(AUDIO) if r["title"] == "Sony WH-1000XM4 review")
    if not all(s in review["battery"] for s in ("ANC on", "75dB(SPL)", "Bluetooth")):
        raise ValueError("Recheck audio protocol")
    source("sony-xm4", "耳机", "索尼 WH-1000XM4", AUDIO, review["url"], review["title"],
           facts={"protocol": "SoundGuys 蓝牙播放，降噪开启，峰值 75 dB SPL"})
    for key in (14353, 14347, 14304, 14352, 14365):
        battery(key, captured["battery_source"])

    # Five-category smoke subset first. Later cases cover each field independently.
    config = "storage ram"
    sale = "price terms"
    both = config + " " + sale
    task("jd-100411733908", both, sale)
    task("jd-100245296781", config, "")
    task("jd-100268864941", config, config)
    task("sony-xm4", "protocol", "")
    task("Osmo Pocket 4P 标准套装", sale, "terms", terms="具体优惠要看结算页")
    task("MG6X4CH/A", "storage price terms", "")
    task("jd-10235027916953", both, "price")
    task("jd-100209512293", "protocol", "protocol", protocol="宣称续航 50 小时")
    task("jd-100319918295", "storage ram price", "price")
    task("jd-100287692537", "storage ram price", "price", price="立省 700 元")
    task("jd-100209286809", both, "ram price")
    task("jd-100316074635", config, "storage", storage="大容量版")
    task("socpk-14353", "protocol", "")
    task("MG754CH/A", "storage price terms", "price terms", price=None, terms="以现场为准")
    task("Osmo Pocket 4 标准套装", sale, "")
    task("jd-100057734134", "protocol", "protocol")
    task("jd-100238012039", both, "price")
    task("socpk-14347", "protocol", "protocol", protocol="用的是常规测试")
    task("socpk-14304", "protocol", "")
    task("jd-100388725886", both, sale)
    task("jd-100341502144", config, "ram", ram=None)
    task("jd-100209286809", config, config, storage="开通 eSIM 送 200G 流量")
    task("jd-100335917036", config, "")
    task("Osmo Pocket 4 标准套装", sale, "price", price="待核实")
    task("jd-100362188582", config, "")
    task("jd-100433748810", config, config, ram="高配", storage="硬盘看订单")
    task("jd-100142621566", "price terms protocol", "price terms protocol")
    task("socpk-14352", "protocol", "protocol", protocol=None)
    task("jd-100302336064", "storage ram price", "price")
    task("jd-100281811688", "storage price terms", sale)
    task("socpk-14365", "protocol", "")
    task("jd-100309334051", "storage ram price", "ram price", ram="容量不明")


def validate(data):
    sources = {s["id"]: s for s in data["sources"]}
    cases = data["cases"]
    if data["version"] != 1 or set(data["rubric"]) != set(FIELDS):
        raise ValueError("Unexpected schema")
    if len({c["id"] for c in cases}) != len(cases) or len(sources) != len(data["sources"]):
        raise ValueError("Duplicate IDs")
    if set(sources) != {c["sources"][0] for c in cases}:
        raise ValueError("Missing or orphaned sources")
    for c in cases:
        source = sources[c["sources"][0]]
        values = c["input"]
        changed = [f for f in FIELDS if values[f] != source["facts"].get(f)]
        if (set(values) != set(FIELDS) or not c["required"]
                or c["kind"] not in {"observed", "controlled"}
                or len(c["sources"]) != 1 or not source["url"].startswith("https://")
                or source["archive"] not in data["archive_sha256"]
                or any(value is not None and not isinstance(value, str) for value in values.values())
                or any(len(c[key]) != len(set(c[key])) for key in ("required", "expected", "modified_fields"))
                or not set(c["expected"]) <= set(c["required"]) <= set(FIELDS)
                or set(changed) != set(c["modified_fields"])
                or bool(changed) != (c["kind"] == "controlled")
                or c["product"] != source["product"] or c["category"] != source["category"]
                or any(values[k] is None and k not in c["expected"] for k in c["required"])):
            raise ValueError(f"Invalid case {c['id']}")
    for field in FIELDS:
        if {field in c["expected"] for c in cases if field in c["required"]} != {False, True}:
            raise ValueError(f"No positive or negative control for {field}")
    print(f"{len(cases)} cases, {len(sources)} records, {len({c['product'] for c in cases})} product labels")
    print(dict(Counter(c["category"] for c in cases)), dict(Counter(c["kind"] for c in cases)))
    print("Missing:", dict(Counter(x for c in cases for x in c["expected"])),
          "complete controls:", sum(not c["expected"] for c in cases))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="compare with archived inputs")
    mode.add_argument("--validate", action="store_true", help="validate asset without output/ snapshots")
    args = parser.parse_args()
    splits = {}
    for path in (ASSET, HOLDOUT):
        print(path.name)
        data = json.loads(path.read_text(encoding="utf-8")) if args.validate else build(path == HOLDOUT)
        validate(data)
        if args.check and data != json.loads(path.read_text(encoding="utf-8")):
            raise SystemExit(f"{path.name} differs from local archive")
        splits[path] = data

    for key in ("id", "product"):
        train = {s[key] for s in splits[ASSET]["sources"]}
        test = {s[key] for s in splits[HOLDOUT]["sources"]}
        if overlap := train & test:
            raise SystemExit(f"Split contamination by {key}: {overlap}")
    print("Source IDs and product labels disjoint.")
    if args.check:
        print("Matched all historical snapshots.")
    elif not args.validate:
        ASSET.parent.mkdir(parents=True, exist_ok=True)
        for path, data in splits.items():
            path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
