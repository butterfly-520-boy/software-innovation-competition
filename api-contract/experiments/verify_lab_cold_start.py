"""Acquire or offline-replay cold model -> publisher catalogue -> article -> sample observations.
The caller supplies model text, never an article/product URL or model-to-URL catalogue.
Usage:
    python verify_lab_cold_start.py --out <empty-dir> --model "Sony a6700" --model ...
    python verify_lab_cold_start.py --replay <dir>
Network evidence is local-only. Report facts describe the publisher's sample; this experiment
does not test the database, API, client or every configuration of the model.
"""
import argparse
from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from dynamic_backend.identification import identify, listing_identity
from dynamic_backend.independent_lab_discovery import IndependentLabDiscovery
from dynamic_backend.sources import SourceCollector
from dynamic_backend.source_transport import PublicTransport


def run(directory, models, replay=False):
    directory = directory.resolve()
    manifest = directory/"acquisition.json"
    if replay:
        archive = json.loads(manifest.read_text(encoding="utf-8"))
        models = archive["models"]
    else:
        directory.mkdir(parents=True, exist_ok=True)
        if any(directory.iterdir()):
            raise ValueError("Select an empty output directory; existing evidence will not be overwritten")
        archive = {"acquired_at": datetime.now(timezone.utc).isoformat(), "models":models, "requests":{}}
    def transport(url):
        row = archive["requests"].get(url)
        if row is not None:
            if not re.fullmatch(r"[a-f0-9]{64}", row["sha256"]):
                raise ValueError("Invalid archived SHA")
            raw=(directory/(row["sha256"]+".html")).read_bytes()
            if len(raw) != row["bytes"] or hashlib.sha256(raw).hexdigest() != row["sha256"]:
                raise ValueError("Archive integrity mismatch")
            return raw,row["final_url"]
        if replay:
            raise ValueError("Offline replay cannot fetch a missing URL")
        raw,final=PublicTransport()(url)
        sha=hashlib.sha256(raw).hexdigest()
        (directory/(sha+".html")).write_bytes(raw)
        archive["requests"][url]={"bytes":len(raw),"sha256":sha,"final_url":final}
        return raw, final
    def index(url, force=False):
        raw,_=transport(url)
        sha=hashlib.sha256(raw).hexdigest()
        return raw,sha,sha+".html"
    # Recheck every archived file even if changes in parsing cause a different decision branch.
    if replay:
        for url in archive["requests"]:
            transport(url)
    finder=IndependentLabDiscovery(index)
    collector=SourceCollector(transport)
    rows=[]
    for model in models:
        target=identify(model)
        discovery=finder.discover(target)
        row={"query":model,"target":target.model_key,"discovery":asdict(discovery),"articles":[]}
        for url in discovery.candidates:
            parsed=collector.collect(url)
            key=listing_identity(parsed).model_key
            sample=[]
            for fact in parsed.facts:
                conditions={x["key"]:x["value"]["value"] for x in fact.conditions}
                if key == target.model_key == conditions.get("tested_model_key"):
                    sample.append({"metric":fact.key,"value":fact.value,"conditions":conditions})
            row["articles"].append({"url":url,"sha256":archive["requests"].get(url,{}).get("sha256"),
                                    "parsed_status":parsed.status,"tested_key":key,"observations":sample})
        rows.append(row)
    if not replay:
        manifest.write_text(json.dumps(archive,ensure_ascii=False,indent=2),encoding="utf8")
    report={"acquired_at":archive["acquired_at"],"verified_at":datetime.now(timezone.utc).isoformat(),
            "mode":"offline_replay" if replay else "live_public_transport","scope":"Publisher indexes and articles; model-specific extraction, not end-user API/Android verification.",
            "results":rows}
    (directory/("replay.json" if replay else "live.json")).write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf8")
    for row in rows:
        print(row["target"],row["discovery"]["status"],[len(a["observations"]) for a in row["articles"]])
    return report


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    switch=parser.add_mutually_exclusive_group(required=True)
    switch.add_argument("--out",type=Path)
    switch.add_argument("--replay",type=Path)
    parser.add_argument("--model",action="append",default=[])
    args=parser.parse_args()
    if args.out and not args.model:
        parser.error("At least one --model is required for live mode")
    run(args.replay or args.out, args.model, bool(args.replay))
