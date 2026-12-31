"""Run the *production* identity/discovery/spec readers on a reproducible sample.
New inputs only via CLI or a manifest; this is validation, never a production SKU list.
python api-contract/experiments/verify_category_official.py --manifest ... --out NEW_DIRECTORY [--live]
Manifest rows: {"name": "...", "query": "..."} for a live official directory,
{"name":"...", "url":"https://...","snapshot":"...", "sha256":"...", "checked_at":"..."}
for a prior public snapshot; or {"name":"...", "url":"https://..."} for a live direct source.
"""
from __future__ import annotations
import argparse, hashlib, json, re, sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from dynamic_backend.category_specs import FIELDS
from dynamic_backend.discovery import OfficialDiscovery
from dynamic_backend.identification import identify,listing_identity
from dynamic_backend.product_html import parse_html
from dynamic_backend.source_transport import PublicTransport,policy,normalize_url
from urllib.parse import urlsplit

def execute(manifest, out, live):
    out.mkdir(parents=True,exist_ok=False)
    sources=out/"raw"; sources.mkdir()
    rawcache={}; report=[]
    def save_bytes(raw):
        digest=hashlib.sha256(raw).hexdigest()
        f=sources/(digest+'.bin')
        if not f.exists(): f.write_bytes(raw)
        return digest,str(f.relative_to(out))
    def fetch(url,force=False,directory_step=False):
        # No login, proxy or nonpublic address; identical policy as production transport.
        if not live:raise ValueError("live fetch disabled")
        if url not in rawcache:
            raw,final=PublicTransport()(url)
            rawcache[url]=(raw,*save_bytes(raw),final)
        raw,digest,stored,final=rawcache[url]
        if normalize_url(final)!=normalize_url(url):
            old,new=urlsplit(url),urlsplit(final)
            route=re.fullmatch(r"/electronics/interchangeable-lens-cameras/(ilce-6\d{3})/specifications",old.path)
            if not (directory_step and route and old.scheme==new.scheme=="https" and old.netloc==new.netloc=="www.sony.co.in"
                    and new.path=="/interchangeable-lens-cameras/products/"+route[1] and not new.fragment):
                raise ValueError("redirected URL was not verified as the same source")
        return raw,digest,stored
    for row in manifest:
        info={"name":row["name"],"mode":"snapshot_replay" if "snapshot" in row else "direct_live" if "url" in row else "discovery_live",
              "verification_time":datetime.now(timezone.utc).isoformat()}
        if "query" in row:info["query"]=row["query"]
        try:
            if row.get("query"):
                target=identify(row["query"])
                found=OfficialDiscovery(lambda u,**kw: fetch(u,directory_step=True,**kw)).discover(target)
                info.update(query_model_key=target.model_key,discovery_status=found.status,index_url=found.index_url,index_sha256=found.index_sha256,candidates=found.candidates,steps=found.steps)
                if len(found.candidates)!=1:raise ValueError("no single exact directory entry")
                url=found.candidates[0]
            else:url=row["url"]
            info["url"]=url; host=policy(urlsplit(url).hostname or "")
            if host is None or host[1]!="manufacturer":raise ValueError("not an approved manufacturer's public page")
            if "snapshot" in row:
                raw=Path(row["snapshot"]).read_bytes()
                info["stored_snapshot_sha256"]=hashlib.sha256(raw).hexdigest()
                # Some original Windows verification files were written as text. Reconstitute
                # LF only when the reconstructed bytes *exactly* match the acquisition hash.
                if info["stored_snapshot_sha256"]!=row.get("sha256") and raw.count(b"\r\n") and row.get("sha256")==hashlib.sha256(raw.replace(b"\r\n",b"\n")).hexdigest():
                    raw=raw.replace(b"\r\n",b"\n"); info["restoration"]="CRLF to LF, original acquisition SHA256 matched"
                if not re.fullmatch(r"[0-9a-f]{64}",row.get("sha256","")) or hashlib.sha256(raw).hexdigest()!=row["sha256"]:
                    raise ValueError("snapshot hash does not match original receipt")
                digest,stored=save_bytes(raw)
                info["source_checked_at"]=row.get("checked_at")
            else:
                raw,digest,stored=fetch(url)
                info["source_checked_at"]=info["verification_time"]
            parsed=parse_html(url,raw); ident=listing_identity(parsed);info.update(raw_sha256=digest,raw=stored,parser_status=parsed.status,
                identity_status=ident.status,model_key=ident.model_key,model=ident.model,category=ident.category,
                professional_facts=[dict(metric=f.key,value=f.value,excerpt=f.excerpt,conditions=f.conditions) for f in parsed.facts if f.key in FIELDS])
            if row.get("expected_model_key") and ident.model_key!=row["expected_model_key"]:raise ValueError("direct/snapshot model does not match target")
            if row.get("query") and ident.model_key!=target.model_key:raise ValueError("fetched page's model does not match the query")
            if ident.status!="identified" or not info["professional_facts"]:raise ValueError("no unambiguous scoped professional field")
            info["status"]="verified_official_reference"
        except Exception as exc:
            info.update(status="unverified",reason=(getattr(exc,"message",None) or str(exc))[:240])
            info.pop("professional_facts",None)
        report.append(info)
        (out/"report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf8")
    return report

if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--manifest",required=True,type=Path);ap.add_argument("--out",required=True,type=Path)
    ap.add_argument("--live",action="store_true");ns=ap.parse_args()
    report=execute(json.loads(ns.manifest.read_text(encoding="utf-8-sig")),ns.out,ns.live)
    for row in report: print(row["name"],row["status"],row.get("model_key"),len(row.get("professional_facts",[])),row.get("reason",""))
