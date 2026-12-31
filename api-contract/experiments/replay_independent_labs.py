"""Replay hash-verified, locally archived public review pages through the production collector.

Usage: python replay_independent_labs.py INPUT_MANIFEST.json OUTPUT.json
The acquisition manifest is evidence, not a runtime product catalogue. No network or database
is used during replay. Run again on new pages rather than treating the sample as a coverage rate.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from dynamic_backend.identification import listing_identity
from dynamic_backend.sources import SourceCollector


def replay(manifest):
    rows=[]
    data=json.loads(manifest.read_text(encoding="utf-8"))
    for source in data["sources"]:
        if "error" in source:
            rows.append({"input":source["url"],"status":"fetch_failed","error":source["error"]})
            continue
        file=(manifest.parent/source["file"]).resolve()
        if file.parent!=manifest.parent.resolve():
            raise ValueError("Snapshot must be a sibling of its acquisition manifest")
        raw=file.read_bytes()
        if hashlib.sha256(raw).hexdigest()!=source["sha256"]:
            raise ValueError(f"Digest mismatch: {file.name}")
        if len(raw)!=source["bytes"]:
            raise ValueError("Unexpected snapshot length")
        def saved_transport(requested):
            if requested != source["url"]:
                raise ValueError("Unexpected requested URL")
            return raw,source["final_url"]
        parsed=SourceCollector(saved_transport).collect(source["url"])
        identity=listing_identity(parsed)
        rows.append({"input":source["url"],"snapshot_sha256":source["sha256"],"status":parsed.status,"identity":identity.wire(),
                     "facts":[{"metric":fact.key,"label":fact.label,"value":fact.value,"locator":fact.excerpt,
                               "conditions":{c["key"]:c["value"]["value"] for c in fact.conditions}}
                              for fact in parsed.facts]})
    return {"replayed_at":datetime.now(timezone.utc).isoformat(),"acquired_at":data["checked_at"],
            "scope":"Production URL policy + parsing on archived public pages. This is not live availability or automatic URL discovery.",
            "results":rows}


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("manifest",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    report=replay(args.manifest)
    args.output.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    print([(row["status"],row.get("identity",{}).get("model_key"),len(row.get("facts",[]))) for row in report["results"]])
