"""Read-only check: Android parser fixtures still match exported backend examples."""

from pathlib import Path
import argparse
import hashlib
import json

parser = argparse.ArgumentParser()
parser.add_argument("--android-project", type=Path, default=Path("E:/AndroidProjects/DigitalSelection"))
args = parser.parse_args()
root = Path(__file__).resolve().parents[1]
source = root / "api-contract/examples/http-exchanges.json"
exchanges = json.loads(source.read_text(encoding="utf-8"))["exchanges"]
mapping = {"same_result": "same_category_result", "cross_result": "cross_category_result",
           "partial_result": "partial_source_failure_result", "same_task": "same_category_terminal_task",
           "evidence": "same_category_evidence_phone_a_purchase_cost"}
checks = []
for name, label in mapping.items():
    expected = next(x["response"]["body"] for x in exchanges if x["label"] == label)
    path = args.android_project / f"app/src/test/resources/contracts/{name}.json"
    actual = json.loads(path.read_text(encoding="utf-8"))
    checks.append({"fixture": name, "backend_example": label, "matches": actual == expected})
report = {"backend_examples_sha256": hashlib.sha256(source.read_bytes()).hexdigest(), "checks": checks,
          "passed": all(x["matches"] for x in checks)}
out = root / "output/android-integration/fixture-sync-report.json"
out.parent.mkdir(parents=True, exist_ok=True)
out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(f"{'PASS' if report['passed'] else 'FAIL'}: {len(checks)} Android fixtures compared with backend export.")
raise SystemExit(0 if report["passed"] else 1)
