"""Check a phone export or a desktop replay against the exact packaged questions, then render locally."""
import argparse
from collections import Counter
from hashlib import sha256
from html import escape
import json
from math import ceil
from pathlib import Path

ASSETS = Path(__file__).resolve().parents[1] / "app/src/debug/assets"
LABEL = {"price": "整件报价", "terms": "报价条件", "storage": "存储", "ram": "运存", "protocol": "测试方法"}


def check(ok, what):
    if not ok:
        raise ValueError(what)


def stats(rows, method):
    total = failures = hits = missed = extra = exact = 0
    times = []
    for row in rows:
        outcome = row.get(method)
        if outcome is None:
            continue
        total += outcome["nanos"]
        if outcome.get("error"):
            failures += 1
            continue
        times.append(outcome["nanos"])
        found, target = set(outcome["missing"]), set(row["case"]["expected"])
        hits += len(found & target)
        missed += len(target - found)
        extra += len(found - target)
        exact += int(found == target)
    times.sort()
    return dict(completed=len(times), failures=failures, hits=hits, missed=missed, falseAlarms=extra,
                exact=exact, totalNanos=total, p50Nanos=times[ceil(len(times)*.5)-1] if times else None,
                p95Nanos=times[ceil(len(times)*.95)-1] if times else None)


def verify(report):
    run = report["run"]
    name = run["suite"]
    check(name in ("gap_benchmark.json", "gap_holdout.json"), "unknown suite")
    raw = (ASSETS / name).read_bytes()
    check(sha256(raw).hexdigest() == run["sha256"], "dataset hash changed")
    dataset = json.loads(raw)
    check(run["labelOrigin"] == dataset["label_origin"], "label scope changed")
    rows = run["rows"]
    paired = run.get("modelName") is not None
    check(run["requested"] in (5, len(dataset["cases"])), "unknown sample size")
    check(run["status"] in ("finished", "cancelled", "error", "running", "interrupted"), "unknown completion state")
    check(len(rows) <= run["requested"], "extra rows")
    check(run["status"] != "finished" or len(rows) == run["requested"], "incomplete run")
    for index, row in enumerate(rows):
        gold = dataset["cases"][index]
        keys = gold["required"]
        prompt = dict(product=gold["product"], required=keys, fields={k: gold["input"][k] for k in keys})
        expected = {k: gold[k] for k in ("id","category","kind","sources","expected")} | {"input": prompt}
        check(row["case"] == expected, "case, order or label mismatch: " + gold["id"])
        check(paired == (row.get("model") is not None), "mixed modes")
        for method in (["rule","model"] if paired else ["rule"]):
            answer = row[method]
            check(type(answer["nanos"]) is int and answer["nanos"] >= 0, "invalid time")
            found = answer.get("missing")
            if answer.get("error"):
                check(found is None, "failed attempts cannot have predictions")
            else:
                check(isinstance(found, list) and len(found) == len(set(found)) and set(found) <= set(keys),
                      "invalid predictions")
    pairs = [r for r in rows if r.get("model") and not r["model"].get("error") and not r["rule"].get("error")]
    for method in ("rule", "model"):
        check(stats(rows, method) == report[method + "All"], method + " aggregate mismatch")
        check(stats(pairs, method) == report["paired" + method.title()], method + " paired mismatch")
    kinds = {row["case"]["kind"] for row in pairs}
    by_kind = {kind: {m: stats([r for r in pairs if r["case"]["kind"] == kind], m)
                      for m in ("rule","model")} for kind in kinds}
    check(report["byKind"] == by_kind, "subset aggregate mismatch")
    return dataset


def names(values):
    return "、".join(LABEL[k] for k in values) or "无"


def ms(ns):
    return f"{ns/1e6:.3f}" if ns is not None else "—"


def section(data):
    dataset = verify(data)
    run = data["run"]
    cohort = "留出集" if "holdout" in run["suite"] else "开发集"
    version = escape(run["checker"])
    sources = {item["id"]: item for item in dataset["sources"]}
    methods = {"rule": "规则"}
    if run.get("modelName"):
        methods["model"] = escape(run["modelName"])
    output = [f'<section><h2>{cohort} · {version} · {len(run["rows"])}/{run["requested"]} 题</h2>',
              f'<p>{escape(run["device"])}　{escape(run["status"])}　加载或复用 {ms(run.get("loadingNanos"))} ms</p>',
              '<div class="scroll"><table><tr><th>同题计分</th><th>命中 / 缺项</th><th>漏报</th><th>误报</th><th>整题一致</th><th>失败</th><th>中位 ms</th><th>P95 ms</th></tr>']
    for method, title in methods.items():
        x = data["paired"+method.title()] if len(methods)==2 else data["ruleAll"]
        output.append(f'<tr><th>{title}</th><td>{x["hits"]}/{x["hits"]+x["missed"]}</td><td>{x["missed"]}</td>'
                      f'<td>{x["falseAlarms"]}</td><td>{x["exact"]}/{x["completed"]}</td><td>{data[method+"All"]["failures"]}</td>'
                      f'<td>{ms(x["p50Nanos"])}</td><td>{ms(x["p95Nanos"])}</td></tr>')
    output.append("</table></div>")
    rows = run["rows"]
    counter = Counter(r["case"]["kind"] for r in rows)
    output.append(f'<p>历史摘要 {counter["observed"]} 题 · 受控改写 {counter["controlled"]} 题。展开查看输入、判定和原始来源。</p>')
    detail = []
    for row in rows:
        case = row["case"]
        wrong = any(set(row[k].get("missing") or []) != set(case["expected"]) or row[k].get("error") for k in methods)
        facts = "　".join(LABEL[k]+" "+escape(v or "空") for k,v in case["input"]["fields"].items())
        tag = "历史摘要" if case["kind"]=="observed" else "受控改写"
        lines = [f'<details><summary><strong class="{"bad" if wrong else "ok"}">{"需复核" if wrong else "一致"}</strong> '
                 f'{escape(case["id"])} · {escape(case["input"]["product"])} · {tag}</summary><p>{facts}</p>',
                 f'<p>标注缺项　{names(case["expected"])}</p>']
        for key,title in methods.items():
            result = row[key]
            missing = "失败" if result.get("error") else names(result["missing"])
            lines.append(f'<p>{title}　{missing}　{ms(result["nanos"])} ms</p>')
        for sid in case["sources"]:
            url = sources[sid]["url"]
            check(url.startswith("https://"), "source is not HTTPS")
            lines.append(f'<a href="{escape(url)}" target="_blank" rel="noreferrer">原始来源 · {escape(sid)}</a>')
        detail.append((not wrong, "".join(lines)+"</details>"))
    output.extend(html for _,html in sorted(detail, key=lambda x:x[0]))
    return "".join(output) + f'<footer>题库 SHA-256　{run["sha256"]}</footer></section>'


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", nargs="+", type=Path)
    parser.add_argument("--html", type=Path)
    args = parser.parse_args()
    parts = []
    for path in args.files:
        report = json.loads(path.read_bytes())
        parts.append(section(report))
        print("Verified", path.name, report["run"]["checker"], len(report["run"]["rows"]), "rows")
    if args.html:
        args.html.write_text("""<!doctype html><html lang="zh"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>数码选购 · 同题复核</title>
<style>body{margin:4vw auto;width:min(92%,980px);font:16px/1.6 system-ui;color:#17253d;background:#f4f6fc}
h1{font-size:clamp(26px,4vw,42px);letter-spacing:-.03em;margin:0}h2{margin:0;font-size:21px}
section{margin:24px 0;padding:24px;background:white;border-radius:16px;box-shadow:0 6px 24px #0f204308}
.scroll{overflow:auto}table{border-collapse:collapse;width:100%;white-space:nowrap}th,td{padding:10px;text-align:left}
th{color:#364d85;background:#ecf0fb}td{font-variant-numeric:tabular-nums;font-weight:600}
summary{cursor:pointer}details{padding:12px 0;border-top:1px solid #edf0f5}details p{margin:8px 0}
strong{font-size:13px;margin-right:12px}.ok{color:#017565}.bad{color:#b73620}a{color:#2856c2}
p,footer{font-size:14px;color:#465676}footer{overflow-wrap:anywhere;margin-top:18px;font-size:12px}</style>
<header>数码选购　/　区域赛实验记录</header><h1>同一份资料，谁能找出缺项？</h1>
<p>依据 AI 复核标签，未做独立人工标注。缺项只针对题面指定字段，历史信息不能作为当前报价。两种方法都成功返回的题才参加对照，失败另外列出。模型计时包含请求和解码，加载单列。桌面模型不能代表手机速度。复测同一留出集只用于分析改动。</p>
""" + "".join(parts) + "</html>", encoding="utf-8")
