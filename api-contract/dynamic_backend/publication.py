"""Publish run-scoped evidence and its derived result in one fenced transaction."""
from sqlalchemy import delete, insert, select, update

from . import schema as s
from .common import issue, uid, utcnow
from .contracts import EvidenceAudit
from .identification import VERSION as IDENTITY_VERSION, display_label, match_identity
from .publication_records import PublicationRecords
from .repository import ADDED_COMPARISON_LINKS, COMPARISON_LIMIT, REMOVED_PRODUCTS
from .sources import normalize_url


def _owns_run(connection, task):
    # Same lock order as task mutation and worker claim. No write before both checks.
    current = connection.execute(
        select(s.task).where(s.task.c.task_id == task["task_id"]).with_for_update()
    ).mappings().one()
    run = connection.execute(
        select(s.run).where(s.run.c.run_id == task["run_id"]).with_for_update()
    ).mappings().one()
    return (current["active_run_id"] == task["run_id"] and current["revision"] == task["revision"]
            and run["state"] == "running" and run["lease_token"] == task["lease_token"])


def _primary_products(records, data):
    """Listings anchor a model, then user-provided official sources, then reviews."""
    direct = [(records[index][1], pid) for index, pid in data.record_products.items()
              if records[index][1].origin not in ("official_discovery", "media_discovery")]
    listings = {pid for source, pid in direct if source.source_kind == "retailer"}
    primary = listings | {pid for i, pid in data.record_products.items() if records[i][1].source_kind == "asset"}
    listing_models = {data.profiles[p].model_key for p in listings if data.profiles[p].model_key}
    for source, pid in direct:
        if source.source_kind == "manufacturer" and data.profiles[pid].model_key not in listing_models:
            primary.add(pid)
    anchored = {data.profiles[p].model_key for p in primary if data.profiles[p].model_key}
    for source, pid in direct:
        if source.source_kind != "media" or data.profiles[pid].status != "identified":
            continue
        if source.video_metadata and listings:
            continue
        key = data.profiles[pid].model_key
        if key not in anchored:
            primary.add(pid)
            if key:
                anchored.add(key)
    return primary


def _associate(records, data, primary):
    associations = []
    for index, (_, source) in enumerate(records):
        if source.source_kind not in ("manufacturer", "media"):
            continue
        pid = data.record_products.get(index)
        targets = {data.record_products[t] for t in source.for_records if t in data.record_products}
        # An automatically discovered price is scoped to its requested configuration.
        if pid and not (source.origin == "official_discovery" and source.price_quotes):
            key = data.profiles[pid].model_key
            targets.update(t for t in primary if t != pid and key and data.profiles[t].model_key == key)
        for target in targets:
            if pid:
                decision, reasons = match_identity(data.profiles[target], data.profiles[pid])
            else:
                decision, reasons = "source_unavailable", [source.message]
            entry = dict(
                association_id=uid("association"), task_id=data.task["task_id"], run_id=data.task["run_id"],
                target_product_id=target, source_product_id=pid, document_id=data.documents[index]["document_id"],
                decision=decision, created_at=utcnow(),
                details_json=dict(reasons=reasons, normalizer_version=IDENTITY_VERSION,
                                  scope="model_reference", source_kind=source.source_kind),
            )
            data.connection.execute(insert(s.association).values(**entry))
            associations.append(entry)
            if decision in ("rejected", "ambiguous", "source_unavailable"):
                data.problems.append(issue("association_" + decision, "参考来源关联未通过：" + "；".join(reasons)))
    return associations


def _discoveries(data, attempts):
    for position, attempt in attempts:
        details = dict(
            status=attempt.status, message=attempt.message, model_key=attempt.model_key, index_url=attempt.index_url,
            candidates=attempt.candidates, index_sha256=attempt.index_sha256, index_storage_key=attempt.index_storage_key,
            provider=attempt.provider, steps=attempt.steps,
        )
        data.connection.execute(insert(s.discovery).values(
            attempt_id=uid("discovery"), task_id=data.task["task_id"], run_id=data.task["run_id"],
            target_product_id=data.record_products.get(position), details_json=details, created_at=utcnow(),
        ))
        if attempt.status not in ("found", "provided"):
            data.problems.append(issue("discovery_" + attempt.status, attempt.message, attempt.status == "unavailable"))


def _single_product(pid, variant, label):
    return dict(alternative_id=uid("alternative"), label=label,
                items=[dict(product_id=pid, variant_id=variant, quantity=1)])


def _alternatives(records, data, primary):
    task = data.task
    removed = set(task["constraints_json"].get(REMOVED_PRODUCTS, []))
    alternatives = list(task["alternatives"])
    referenced = {i["product_id"] for alt in alternatives for i in alt["items"]}
    for source in task["inputs"]:
        if source["kind"] != "product_ref":
            continue
        pid = source["payload"]["product_id"]
        if pid not in removed and pid not in referenced:
            product = data.repo._product_row(data.connection, pid)
            alternatives.append(_single_product(pid, source["payload"].get("variant_id"), product["model_label"]))
            referenced.add(pid)
    selected_links = set(task["constraints_json"].get(ADDED_COMPARISON_LINKS, []))
    selected = set()
    for position, pid in data.record_products.items():
        index, source = records[position]
        if source.origin not in ("user_input", "ranked_catalog") or not 0 <= index < len(task["inputs"]):
            continue
        item = task["inputs"][index]
        if item["kind"] == "link" and normalize_url(item["payload"]["url"]) in selected_links:
            selected.add(pid)
    automatic = primary & selected if alternatives else primary
    eligible = automatic - removed - referenced
    for pid, source in data.products.items():
        if pid in eligible:
            alternatives.append(_single_product(pid, data.variants[pid], display_label(data.profiles[pid], source.title)))
    if len(alternatives) > COMPARISON_LIMIT:
        data.problems.append(issue("comparison_limit", "对比最多同时展示6个商品；可从对比页移除商品或资料。"))
        return alternatives[:COMPARISON_LIMIT]
    return alternatives


def _ask_for_confirmation(data, now):
    kinds = {item["kind"] for item in data.task["inputs"]}
    if "asset_ref" in kinds:
        message = "截图已保存。请打开截图核对页，确认型号、金额类型和关联商品后继续分析。"
    elif "link" in kinds:
        message = "已保留当前链接和分享标题，但来源尚不能核实商品身份。可补充可访问的官方或测评链接；无需重复输入已有标题。"
    else:
        message = "未在动态索引或已接入的官方目录中找到唯一匹配型号。请补充商品或测评链接继续，不从预置型号中猜选。"
    progress = dict(state="needs_confirmation", stage="resolve", updated_at=now)
    data.connection.execute(update(s.run).where(s.run.c.run_id == data.task["run_id"]).values(
        **progress, issues=data.problems, lease_token=None, lease_until=None,
        confirmations=[dict(code="ambiguous_product", message=message, candidate_product_ids=[], resolve_via="patch_task")],
    ))
    data.connection.execute(update(s.task).where(s.task.c.task_id == data.task["task_id"]).values(**progress))


def _complete(data, alternatives, associations, build_result, now):
    audit = {}
    result = build_result(data.task, alternatives, data.evidence, data.problems,
                          data.profiles, associations, data.fact_lookup, audit)
    result_id = result["result_id"]
    data.connection.execute(insert(s.result).values(
        result_id=result_id, task_id=data.task["task_id"], run_id=data.task["run_id"],
        task_revision=data.task["revision"], schema_version=1, result_json=result, created_at=now,
    ))
    EvidenceAudit.model_validate(audit)
    data.connection.execute(insert(s.audit).values(result_id=result_id, report_json=audit, created_at=now))
    progress = dict(state="succeeded", stage="complete", updated_at=now)
    data.connection.execute(update(s.run).where(s.run.c.run_id == data.task["run_id"]).values(
        **progress, result_id=result_id, issues=data.problems, lease_token=None, lease_until=None,
    ))
    # Do not persist derived alternatives as user choices on the task.
    data.connection.execute(update(s.task).where(s.task.c.task_id == data.task["task_id"]).values(
        **progress, latest_result_id=result_id,
    ))


def publish(repo, task, records, issues, attempts, build_result):
    """Keep evidence, audit, latest-result pointer and outbox acknowledgement atomic."""
    with repo.engine.begin() as connection:
        if not _owns_run(connection, task):
            return False
        data = PublicationRecords(repo, connection, task, issues)
        data.persist(records)
        primary = _primary_products(records, data)
        associations = _associate(records, data, primary)
        _discoveries(data, attempts)
        alternatives = _alternatives(records, data, primary)
        now = utcnow()
        if not alternatives and task["inputs"] and not task["constraints_json"].get(REMOVED_PRODUCTS):
            _ask_for_confirmation(data, now)
        else:
            _complete(data, alternatives, associations, build_result, now)
        connection.execute(delete(s.outbox).where(s.outbox.c.run_id == task["run_id"]))
        return True
