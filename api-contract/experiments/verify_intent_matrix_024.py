"""Replay fixed authored intent matrix against current code and the saved 0.23 commit.

This test does not call a model, retailer or shared database. It does not change the
checkout. The baseline is executed from its tracked source only inside this process.
"""
import argparse,copy,json,subprocess,sys,types
from datetime import datetime,timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"api-contract"))
sys.path.insert(0,str(ROOT/"api-contract/tests"))
from test_agent_semantics_024 import FIXTURE,FIELDS,check_case
from dynamic_backend.purchase_intent import parse_intent
from dynamic_backend.purchase_followup import continue_intent

BASELINE="5efd58b"
def old_module(name):
    path="api-contract/dynamic_backend/"+name+".py"
    source=subprocess.run(["git","show",BASELINE+":"+path],cwd=ROOT,check=True,capture_output=True).stdout.decode("utf8")
    module=types.ModuleType("dynamic_backend."+name)
    module.__package__="dynamic_backend"
    exec(compile(source,path,"exec"),module.__dict__)
    return module

def baseline_functions():
    full="dynamic_backend.purchase_intent"
    current=sys.modules[full]
    try:
        old=old_module("purchase_intent")
        sys.modules[full]=old
        followed=old_module("purchase_followup")
        return old.parse_intent,followed.continue_intent
    finally:sys.modules[full]=current

def run(out):
    old_initial,old_continued=baseline_functions()
    rows=[]
    for c in FIXTURE["cases"]:
        def replay(initial,follow):
            try:
                ok,result=check_case(c,initial,follow)
                return {"pass":ok,"intent":result}
            except Exception as exc:
                return {"pass":False,"error_type":type(exc).__name__}
        rows.append({**c,"baseline":replay(old_initial,old_continued),"current":replay(parse_intent,continue_intent)})
    report={"scope":"预先定义的工程回归场景，针对发现的缺陷与既有语义边界；非盲评或总体用户准确率。",
            "baseline_commit":BASELINE,"checked_at_utc":datetime.now(timezone.utc).isoformat(),
            "fixed_prior":FIXTURE["prior"],"rows":rows,"summary":{}}
    for mode in ["initial","continue","all"]:
        r=[x for x in rows if mode=="all" or x["mode"]==mode]
        report["summary"][mode]={"count":len(r),"baseline_pass":sum(x["baseline"]["pass"] for x in r),
            "current_pass":sum(x["current"]["pass"] for x in r)}
    if out.exists():raise FileExistsError(out)
    out.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    print(report["summary"])

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--out",required=True,type=Path);run(p.parse_args().out)
