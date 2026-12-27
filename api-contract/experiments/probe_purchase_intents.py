"""Replay synthetic shopper requests using only the project's local Qwen provider."""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dynamic_backend.agent_model import AgentModel
from dynamic_backend.purchase_agent import select_route
from dynamic_backend.purchase_intent import parse_intent, enrich_intent


def main():
    model = AgentModel()
    if model.location != "local_pc" or not model.status()["ready"]:
        raise SystemExit("Start the project-local model first.")
    examples = [
        ("预算六千，256GB 起，常出差想少带充电宝", "battery"),
        ("上课一天找不到插座，不考虑重量", "battery"),
        ("每天通勤，背包重，最多花五千", "carry"),
        ("经常拍视频需要存素材，运行内存至少12GB", "storage"),
    ]
    runs = []
    for goal, target in examples:
        intent, usage = enrich_intent(parse_intent(goal), goal, model, 70)
        runs.append(dict(goal=goal, intent=intent, usage=usage, expected=[target]))
    routes = [
        dict(id="r1", slot=1, pid="fixtureA", field="carry", action="official"),
        dict(id="r2", slot=1, pid="fixtureA", field="price", action="price"),
    ]
    choice, tokens = select_route(model, routes, parse_intent("预算5000，轻便优先"), 65)
    path = ROOT.parent / "output/agent-decision/qwen-final.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(dict(model=model.status(), intents=runs, choice=choice, tokens=tokens),
                               ensure_ascii=False, indent=2), encoding="utf-8")
    matched = sum(r["intent"]["priorities"] == r["expected"] for r in runs)
    print(f"Local Qwen scenario matches {matched}/{len(runs)}, next action {choice['action']}")
    if matched != len(runs) or choice["action"] != "price":
        raise SystemExit("Review scenario differences in the saved report.")


if __name__ == "__main__":
    main()
