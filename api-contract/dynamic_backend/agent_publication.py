"""Validate one immutable analysis snapshot before exposing a purchase decision."""
from .contracts import ShoppingDecision, ShoppingContinuation
from .jd_observations import validate_bindings, rebind


def key(ref):
    return ref["evidence_id"],ref["version"]


def _visible_refs(result,audit):
    """Each factual claim must refer to the actual candidate, not just the task."""
    declared={key(r) for r in result["evidence_refs"]}
    refs={a["alternative_id"]:set() for a in result["alternatives"]}
    for block in result["blocks"]:
        cells=list(block.get("data",[]))+list(block.get("series",[]))
        for row in block.get("rows",[]):
            cells.extend(row["cells"])
        for cell in cells:
            aid=cell["alternative_id"]
            if aid not in refs:continue
            # Conflict/unavailable rows are not verified factual cells; they can only explain a missing item.
            if "value" in cell and cell["value"]["kind"]=="missing":continue
            basis=cell["basis"]
            refs[aid].update(key(r) for r in basis.get("refs",basis.get("input_refs",[])))
    for group in audit["groups"]:
        if group["status"]=="conflict":continue
        for row in group["records"]:
            if row["alternative_id"] in refs:
                refs[row["alternative_id"]].add(key(row["evidence_ref"]))
    return {aid:values & declared for aid,values in refs.items()}


def checked_shopping(report,result,audit):
    decision=ShoppingDecision.model_validate(report["shopping"]).model_dump(mode="json")
    if ((result["task_id"],result["result_id"],result["task_revision"],result["run_id"])!=
        (report["task_id"],report["current_result_id"],report["expected_revision"],report["expected_run_id"]) or
        any(audit[k]!=result[k] for k in ("result_id","task_id","task_revision","run_id")) or
        decision["result_id"]!=result["result_id"] or report["mode"]!="purchase"):
        raise ValueError("Invalid purchase snapshot")
    candidates={a["alternative_id"]:a for a in result["alternatives"]}
    visible=_visible_refs(result,audit)
    if set(r["alternative_id"] for r in decision["rows"])!=set(candidates):
        raise ValueError("Purchase candidates do not match current analysis")
    for row in decision["rows"]:
        aid=row["alternative_id"]
        if (row["label"]!=candidates[aid]["label"] or
            any(not {key(ref) for ref in f["evidence_refs"]}<=visible[aid] for f in row["facts"])):
            raise ValueError("Evidence belongs to another candidate or analysis version")
        quote=row.get("jd_quote")
        if quote:
            bindings=[q for q in rebind(result,report.get("jd_quotes",[])) if q["alternative_id"]==aid]
            if len(bindings)!=1 or any(quote.get(k)!=v for k,v in bindings[0].items()):
                raise ValueError("Previous or unconfirmed quote cannot be published")
            validate_bindings(result,bindings)
    return decision


def turn_context(report):
    """Only compare structured intent and outcome status; never copy old evidence or price quotes."""
    decision=report["shopping"]
    if not report.get("previous_job_id") or not decision:return None
    before=report["previous_intent"];after=decision["intent"]
    def view(value):
        if isinstance(value,list):return ",".join(value) or None
        return str(value) if value is not None else None
    changes=[dict(field=k,before=view(before[k]),after=view(after[k])) for k in
             ("budget","min_storage_gb","min_ram_gb","max_weight_g","priorities","excluded")
             if before[k]!=after[k]]
    pending=decision["status"]=="clarify" or bool(after["clarifications"])
    return ShoppingContinuation(previous_job_id=report["previous_job_id"],
        previous_status=report["previous_status"],current_status=decision["status"],
        current_result_id=report["current_result_id"],changes=changes,clarification_pending=pending).model_dump(mode="json")
