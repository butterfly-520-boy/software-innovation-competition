"""Live public-board probe using a fresh test cache. Does not create shopping tasks or access accounts."""
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from uuid import uuid4

from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from dynamic_backend.config import Settings
from dynamic_backend.identification import identify
from dynamic_backend.service import Backend
from dynamic_backend.storefront import jd_catalog, jd_ranked_identities


def main():
    settings = Settings.load()
    out = ROOT.parent / "output/coverage-023"
    namespace = "test_" + uuid4().hex
    db = make_url(settings.database_url).set(database="digital_selection_test")
    opts = Settings(db.render_as_string(hide_password=False), settings.redis_url, out/"catalog-cache", namespace)
    backend = Backend(opts)
    try:
        shelf = jd_catalog(backend, force=True)
        rows = []
        for section in shelf["categories"]:
            print(section["id"], len(section["products"]), section["source_url"], flush=True)
            for item in section["products"]:
                identity = identify(item["title"], item.get("brand"), section["id"])
                rows.append(dict(sku=item["sku"], title=item["title"], category=section["id"],
                                 model=identity.model_key, state=identity.status))
        phones = [r for r in rows if r["category"]=="phone"]
        exact = jd_ranked_identities(backend, {r["sku"] for r in phones})
        verified = [r for r in phones if r["sku"] in exact and exact[r["sku"]].title == r["title"]]
        report = dict(timestamp=datetime.now(timezone.utc).isoformat(), shelf=shelf,
                      scope="Only public titles and published lab measurements. No personalized or live price claim.",
                      matched_skus=[r["sku"] for r in verified], rows=rows, tests=[])
        for row in verified:
            match = identify(row["title"], exact[row["sku"]].brand, "phone")
            if match.status != "identified":
                continue
            records, attempts = backend.socpk.discover(match)
            report["tests"].append(dict(sku=row["sku"], model_key=match.model_key,
                lookups=[a.status for a in attempts], records=[
                    dict(url=source.url, id=source.external_id, observed=source.collected_at,
                         readings=[dict(metric=fact.key, value=fact.value) for fact in source.facts
                                   if fact.value["kind"]=="number"])
                    for source in records]))
        print("cards",len(rows),"phones",len(phones),"exact JD titles",len(verified),
              "phones with SOCPK readings",sum(bool(x["records"]) for x in report["tests"]))
        (out/"catalog-join.json").write_text(json.dumps(report,ensure_ascii=False,indent=2), encoding="utf8")
    finally:
        try:
            for key in backend.redis.scan_iter(namespace+":*"):
                backend.redis.delete(key)
        finally:
            backend.close()


if __name__ == "__main__":
    main()
