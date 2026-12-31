"""Bounded publisher directory discovery and guest-specific public article revalidation.

No measurements, photos, checkout state or private evidence move between tasks.
New evidence must survive a fresh public fetch, parse and document/variant checks.
"""
from urllib.parse import urlsplit
from .independent_lab_discovery import IndependentLabDiscovery
from sqlalchemy import select
from . import schema as s
from .independent_labs import LAB_FIELDS, PUBLISHERS
from .discovery import Discovery
from .identification import listing_identity, match_identity


def prior_review_urls(engine, owner, current_task, model_key):
    doc, task, ev = s.document, s.task, s.evidence
    known = doc.c.metadata_json["normalized_identity"]["model_key"].as_string()
    supplied = doc.c.metadata_json["origin"].as_string()
    q = (select(doc.c.source_url).join(task,task.c.task_id==doc.c.task_id)
         .where(task.c.guest_session_hash==owner, task.c.task_id!=current_task,
                doc.c.source_kind=="media", doc.c.fetch_status=="parsed", supplied=="user_input",
                known==model_key, doc.c.platform_key.in_(tuple(PUBLISHERS)),
                select(ev.c.evidence_id).where(ev.c.document_id==doc.c.document_id,
                        ev.c.evidence_type=="media_report",ev.c.metric_key.in_(tuple(LAB_FIELDS))).exists())
         .order_by(doc.c.collected_at.desc(),doc.c.document_id).limit(12))
    with engine.connect() as connection:
        rows = connection.execute(q).scalars().all()
    urls = []
    for url in rows:
        if not url: continue
        u = urlsplit(url)
        if (u.scheme=="https" and u.netloc in {host for host,label in PUBLISHERS.values()}
                and not u.query and not u.fragment and url not in urls):
            urls.append(url)
    return urls[:2]


def _validate_article(pipeline, url, positions, key, force):
    page=pipeline.backend.collect(url,force=force)
    page.origin="media_discovery"
    page.identity=listing_identity(page)
    page.for_records=[p for p,_,_ in positions]
    matched=(page.status=="parsed" and page.source_kind=="media" and page.identity.model_key==key
             and any(f.key in LAB_FIELDS for f in page.facts))
    if not matched:
        page.facts=[]
        if page.status=="parsed":
            page.status="missing_data"
            page.message="候选正文不含所需型号及测试记录，没有采用其数值。"
    pipeline.records.append((positions[0][1],page))
    return page, matched


def enrich_public_reviews(pipeline, targets):
    lookup=IndependentLabDiscovery(pipeline.backend.fetch_index)
    cold_lookups=0
    by_model = {}
    for pos, (index, source) in enumerate(targets):
        ident = source.identity
        if (source.source_kind not in {"retailer","manufacturer"} or ident.status!="identified"
                or ident.category not in {"watch","tablet","laptop","camera"}):
            continue
        by_model.setdefault(ident.model_key, []).append((pos,index,ident))
    checked = 0
    priority=pipeline.priority_model("media")
    ordered=list(by_model.items())
    if priority:
        ordered.sort(key=lambda pair:pair[0]!=priority)
    for key, positions in ordered:
        if checked>=2:break
        if any(p.source_kind=="media" and p.identity.model_key==key and any(f.key in LAB_FIELDS for f in p.facts)
               for _,p in targets):
            continue
        urls=prior_review_urls(pipeline.backend.repo.engine, pipeline.task["guest_session_hash"], pipeline.task["task_id"], key)
        validated=False
        seen_urls=set()
        for url in urls:
            if checked>=2:break
            checked+=1
            # Refresh only the public article itself. Never copy values from another task.
            page,matched=_validate_article(pipeline,url,positions,key,True)
            for pos,_,ident in positions:
                decision = match_identity(ident,page.identity)[0]
                ok=matched and decision in {"exact_variant","model_reference"}
                pipeline.batch.attempts.append((pos,Discovery("found" if ok else "not_found",
                    "此前由本游客补录的公开测评链接，本轮重新取得并核对型号；仍按样机配置审查每个指标。" if ok
                    else "旧链接本轮未能重新核实型号或指标，没有沿用历史测量值。",
                    key, url, [url] if ok else [], provider="guest_public_review_index")))
            seen_urls.add(url)
            if matched:
                validated=True
                break
        ident=positions[0][2]
        if (validated or checked>=2 or cold_lookups>=2 or (ident.brand,ident.category) not in {
                ("Apple","tablet"),("Apple","laptop"),("Sony","camera")}):
            continue
        cold_lookups+=1
        discovery=lookup.discover(ident,force=pipeline.force)
        if len(discovery.candidates)==1 and discovery.candidates[0] not in seen_urls:
            checked+=1
            url=discovery.candidates[0]
            _,matched=_validate_article(pipeline,url,positions,key,pipeline.force)
            if not matched:
                discovery.status="not_found"
                discovery.message="目录提供的候选正文未核实该样机读数，不计作测评覆盖。"
                discovery.candidates=[]

        elif discovery.candidates:
            discovery.status="not_found";discovery.candidates=[]
            discovery.message="没有取得唯一且可核实的测评正文。"
        for pos,_,_ in positions:
            pipeline.batch.attempts.append((pos,discovery))
