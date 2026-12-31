"""Paired, deterministic prompts on an installed loopback model; no price or consumer data."""
import argparse, json, sys, time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from dynamic_backend.agent_model import AgentModel, ModelFailure
from dynamic_backend.purchase_intent import parse_intent,enrich_intent
from dynamic_backend.purchase_followup import continue_intent
LIMITS=("budget","min_storage_gb","min_ram_gb","max_weight_g")

SCENES=[
 ("预算3000元，晚上玩原神",["gpu_efficiency"]),
 ("预算4000元，经常剪视频",["cpu_efficiency"]),
 ("至少256GB存储，出差找不到插座",["battery"]),
 ("预算六千，习惯下载很多离线电影",["storage"]),
 ("预算3000元，不打游戏，优先续航",["battery"]),
 ("预算四千，我不剪视频，只看轻便",["carry"]),
 ("后台切换应用经常重载，预算两千",["ram"]),
 ("午休只有十分钟可以临时补电，预算五千",["charging"]),
]
TURNS=[
 ("再加500元","2500.00",256,False),("把预算改为1800元","1800.00",256,False),
 ("其他不变，取消最低存储要求","2000.00",None,False),("预算减三千元","2000.00",256,True),
 ("预算加500元，再减100元","2000.00",256,True),("预算不限",None,256,False),
 ("只看轻便","2000.00",256,False),("再加100美元","2000.00",256,True),
]
def main(path):
    model=AgentModel()
    if model.location!="local_pc" or not model.status()["ready"]:
        raise SystemExit("Install and start the project-local model; never substitute a hosted model")
    records=[]; turns=[]
    for goal,expected in SCENES:
        baseline=parse_intent(goal)
        now=time.monotonic();error=None
        try: answer,usage=enrich_intent(baseline,goal,model,65)
        except ModelFailure as exc: answer,usage=baseline,{};error=type(exc).__name__
        records.append(dict(goal=goal,expected=expected,explicit=baseline["priorities"],assisted=answer["priorities"],
          immutable_limits=all(answer[k]==baseline[k] for k in LIMITS),seconds=round(time.monotonic()-now,3),usage=usage,error=error))
    prior=parse_intent("预算2000元，至少256GB存储，优先续航")
    for goal,amount,storage,clarifies in TURNS:
        fresh=parse_intent(goal); result,_=continue_intent(prior,goal)
        def snapshot(x):return [x["budget"],x["min_storage_gb"],bool(x["clarifications"])]
        turns.append(dict(goal=goal,expected=[amount,storage,clarifies],standalone=snapshot(fresh),continued=snapshot(result)))
    summary=dict(scene_total=len(records),explicit=sum(r["explicit"]==r["expected"] for r in records),
                 assisted=sum(r["assisted"]==r["expected"] for r in records),
                 unchanged_limits=sum(r["immutable_limits"] for r in records),model_errors=sum(r["error"] is not None for r in records),
                 turn_total=len(turns),standalone=sum(r["standalone"]==r["expected"] for r in turns),
                 continued=sum(r["continued"]==r["expected"] for r in turns))
    output=dict(scope="预先列出的作者自拟中文案例；比较同一句话，不是独立用户研究或购物成功率",model=model.status(),
                summary=summary,scenes=records,turns=turns)
    with path.open("x", encoding="utf8") as file:json.dump(output,file,ensure_ascii=False,indent=2)
    print(json.dumps(summary,ensure_ascii=False))
if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("output",type=Path)
    main(parser.parse_args().output)
