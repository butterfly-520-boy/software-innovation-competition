"""Evaluate a fixed author-defined local inference cohort (not overall accuracy).
Run with AGENT_PROVIDER=ollama, AGENT_MODEL_BASE_URL=the project-loopback endpoint,
AGENT_MODEL_NAME=the installed project model, AGENT_MODEL_API_KEY unset/empty.
No endpoint or model download is started here.
"""
from pathlib import Path
from datetime import datetime,timezone
from copy import deepcopy
import argparse,json,sys,time
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from dynamic_backend.agent_model import AgentModel,ModelFailure
from dynamic_backend.purchase_intent import parse_intent,has_semantic_hints,enrich_intent
from dynamic_backend.contracts import ShoppingIntent

LIMITS=("budget","min_storage_gb","min_ram_gb","max_weight_g","excluded")
FIXTURE=Path(__file__).with_name("agent_local_scenes_024.json")

def run(out):
    model=AgentModel()
    ready=model.status()
    if model.location!="local_pc" or not ready["ready"]:
        raise SystemExit("Requires the already installed local model, no network substitute.")
    report=dict(source="author-defined preregistered regression, same questions rules vs local model",
                model=ready["model"],provider=ready["provider"],inference_location=ready["inference_location"],
                start_utc=datetime.now(timezone.utc).isoformat(),cases=[])
    if out.exists():raise FileExistsError(out)
    for c in json.loads(FIXTURE.read_text("utf8")):
        base=parse_intent(c["goal"]); original=deepcopy(base); value=base; used=False; usage={}; reason=None
        def matches(r):
            keys=set(r["priorities"])
            return set(c["must"])<=keys<=set(c["allowed"]) and not r["clarifications"] and all(r[k]==original[k] for k in LIMITS)
        started=time.monotonic()
        try:
            if has_semantic_hints(base,c["goal"]) and not base["clarifications"]:
                used=True
                value,usage=enrich_intent(base,c["goal"],model,60)
            ShoppingIntent.model_validate(value)
        except ModelFailure as exc:reason=str(exc);value=base
        report["cases"].append({**c,"rules_pass":matches(original),"assisted_pass":not reason and matches(value),
            "hard_limits_preserved":all(value[k]==original[k] for k in LIMITS),"original_unmodified":base==original,
            "called_model":used,"usage":usage,"seconds":round(time.monotonic()-started,3),
            "rules":original,"actual":value,"failure":reason})
        report["summary"]={"examined":len(report["cases"]),"rules_pass":sum(r["rules_pass"] for r in report["cases"]),
           "assisted_pass":sum(r["assisted_pass"] for r in report["cases"]),"actual_model_calls":sum(r["called_model"] for r in report["cases"]),
           "hard_limits_preserved":sum(r["hard_limits_preserved"] for r in report["cases"]),
           "failures":sum(bool(r["failure"]) for r in report["cases"])}
        out.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
        print(c["id"],report["cases"][-1]["assisted_pass"],used,value["priorities"],flush=True)
    return report
if __name__=="__main__":
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument("--out",required=True,type=Path);run(a.parse_args().out)
