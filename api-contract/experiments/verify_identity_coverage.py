"""Compare title parsing on exactly the same stored JD/SOCPK records.

Before editing, run --baseline once. Re-run with no flags after the changes.
--fetch obtains public metadata only; no credentials, private pages or price claims.
"""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from hashlib import sha256
from http.client import HTTPException
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from dynamic_backend.identification import identify, VERSION
from dynamic_backend.source_transport import PublicTransport, SourceFailure
from dynamic_backend.storefront import display_brand, RankingCards, JD_CHANNELS
from dynamic_backend.socpk_data import DATASETS, ROOT as SOCPK_ROOT

OUT = ROOT.parent / "output/coverage-023"
ARCHIVE = ROOT.parent / "output/storefront/catalog.json"


def save(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def fetch():
    def get(entry):
        category, url = entry
        item = dict(id=category, source_url=url)
        try:
            raw, final = PublicTransport()(url)
            item.update(collected_at=datetime.now(timezone.utc).isoformat(), final_url=final,
                        sha256=sha256(raw).hexdigest())
            if category in DATASETS:
                obj = json.loads(raw)
                if obj["slug"] != category:
                    raise ValueError("slug mismatch")
                item["products"] = [dict(sku=str(row["id"]), group=row.get("group"), title=row["name"])
                                    for row in obj["series"] if isinstance(row.get("name"), str)]
            else:
                parser = RankingCards()
                parser.feed(raw.decode("utf-8"))
                item["products"] = [r for r in parser.records.values() if r.get("title")]
            item["status"] = "ok" if item["products"] else "no_rows"
        except (OSError, HTTPException, SourceFailure, ValueError, KeyError, TypeError) as exc:
            item.update(status=getattr(exc, "status", type(exc).__name__), products=[])
        print(category, item["status"], len(item["products"]), flush=True)
        return item

    entries = [(code, f"https://www.jd.com/phb/{channel}.html") for code, _, channel in JD_CHANNELS]
    entries.extend((slug, f"{SOCPK_ROOT}/api/pages/{slug}") for slug in DATASETS)
    with ThreadPoolExecutor(max_workers=4) as pool:
        return dict(categories=list(pool.map(get, entries)))


def audit(path):
    raw = path.read_bytes()
    rows = []
    for group in json.loads(raw)["categories"]:
        cat = group["id"]
        for item in group["products"]:
            title = item["title"]
            if cat in DATASETS:
                record = identify(title, brand=item["group"], source_kind="media")
                expected = "phone"
            else:
                record = identify(title, brand=display_brand(title), category=cat)
                expected = {"computer":"laptop", "audio":"headphones"}.get(cat, cat)
            rows.append(dict(id=f"{cat}:{item['sku']}", category=cat,
                             title_sha256=sha256(title.encode()).hexdigest(),
                             brand=record.brand, model=record.model, model_key=record.model_key,
                             identified=record.status=="identified" and record.category==expected,
                             parsed_category=record.category, attributes=record.attributes))
    return dict(version=VERSION, sha256=sha256(raw).hexdigest(), rows=rows)


def counts(rows):
    return dict(total=len(rows), brands=sum(bool(r["brand"]) for r in rows),
                identified=sum(r["identified"] for r in rows),
                capacity_pair=sum(r["identified"] and {"ram_gb", "storage_gb"} <= r["attributes"].keys()
                                  for r in rows),
                by_category=dict(Counter(r["category"] for r in rows if r["identified"])))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch", action="store_true")
    parser.add_argument("--baseline", action="store_true")
    parser.add_argument("--folder", type=Path, default=OUT)
    args = parser.parse_args()
    folder = args.folder
    folder.mkdir(parents=True, exist_ok=True)
    current = folder / "public-catalog.json"
    baseline = folder / "identity-before.json"
    if args.fetch:
        if current.exists() or baseline.exists():
            raise SystemExit("Use another --folder for a new observation")
        save(current, fetch())
        if not args.baseline:
            return
    files = {"historical_jd":ARCHIVE}
    if current.exists():
        files["public_fetch"] = current
    observed = {key:audit(p) for key,p in files.items() if p.is_file()}
    if not observed:
        raise SystemExit("No input catalogues available")
    if args.baseline:
        if baseline.exists():
            raise SystemExit("Baseline already exists")
        save(baseline, observed)
        print("baseline", {k:counts(v["rows"]) for k,v in observed.items()})
        return
    previous = json.loads(baseline.read_bytes())
    report = {"scope":"Recognition coverage only. No accuracy, current price or independent label claim."}
    for name, new in observed.items():
        old = previous[name]
        if new["sha256"] != old["sha256"]:
            raise SystemExit("Source changed: " + name)
        before, after = counts(old["rows"]), counts(new["rows"])
        report[name] = dict(sha256=new["sha256"],before_version=old["version"],after_version=new["version"],
                            before=before, after=after, rows=new["rows"])
        print(name, before, "->", after)
    save(folder / "identity.json", report)


if __name__ == "__main__":
    main()
