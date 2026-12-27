"""Reproduce contract tests and a real loopback HTTP smoke check; save evidence."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

import httpx

from export_contract import PNG

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "verification"


def http_smoke():
    with socket.socket() as socket_:
        socket_.bind(("127.0.0.1", 0))
        port = socket_.getsockname()[1]
    log_path = OUT / "mock-http.log"
    exchanges = []
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    environment = {**os.environ, "PYTHONUTF8": "1"}
    with log_path.open("w", encoding="utf-8") as log:
        process = subprocess.Popen([sys.executable, "-m", "uvicorn", "mock_api:app", "--host", "127.0.0.1", "--port", str(port)],
                                   cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, creationflags=flags, env=environment)
        try:
            with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=5.0, trust_env=False) as client:
                for _ in range(100):
                    if process.poll() is not None:
                        raise RuntimeError("Mock server exited; inspect mock-http.log")
                    try:
                        ready = client.get("/openapi.json")
                        if ready.status_code == 200:
                            break
                    except httpx.TransportError:
                        pass
                    time.sleep(0.05)
                else:
                    raise RuntimeError("Mock server did not start")

                def send(method, path, expected=200, **kwargs):
                    response = client.request(method, path, **kwargs)
                    exchanges.append({"method": method, "path": path, "status": response.status_code,
                                      "data_mode": response.headers.get("X-Data-Mode")})
                    assert response.status_code == expected, response.text
                    assert response.headers["X-Data-Mode"] == "mock"
                    return response

                assert send("GET", "/openapi.json").json()["openapi"] == "3.1.1"
                assert len(send("GET", "/v1/capabilities").json()["data"]["categories"]) == 6
                assert send("GET", "/v1/products/search?q=phone").json()["data"]["items"]
                upload = send("POST", "/v1/assets", 201, files={"file": ("demo.png", PNG, "image/png")}).json()["data"]
                created = send("POST", "/v1/tasks", 201, headers={"Idempotency-Key": "http-create", "X-Mock-Scenario": "cross_category"},
                               json={"inputs": [{"kind": "asset_ref", "entry": "upload", "payload": {"asset_id": upload["asset_id"]}}]}).json()["data"]
                tid, rid = created["task_id"], created["active_run"]["run_id"]
                for _ in range(30):
                    run = send("GET", f"/v1/runs/{rid}").json()["data"]
                    if run["state"] == "succeeded":
                        break
                    time.sleep(0.05)
                else:
                    raise AssertionError("Mock task did not complete")
                task_response = send("GET", f"/v1/tasks/{tid}")
                task = task_response.json()["data"]
                result = send("GET", f"/v1/tasks/{tid}/results/{task['latest_result_id']}").json()["data"]
                assert len(result["alternatives"]) == 2
                assert {b["type"] for b in result["blocks"]} >= {"summary", "metric_comparison", "capability_matrix"}
                ref = result["evidence_refs"][0]
                send("GET", f"/v1/tasks/{tid}/evidence/{ref['evidence_id']}?version={ref['version']}")
                send("PATCH", f"/v1/tasks/{tid}", json={"constraints": {"use_cases": ["updated demo"]}},
                     headers={"Idempotency-Key": "http-update", "If-Task-Revision": task_response.headers["Task-Revision"]})
                send("PATCH", f"/v1/tasks/{tid}", 412, json={"constraints": {}},
                     headers={"Idempotency-Key": "http-stale", "If-Task-Revision": "1"})
                return {"passed": True, "request_count": len(exchanges), "result_block_types": sorted({b["type"] for b in result["blocks"]}), "exchanges": exchanges}
        finally:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    OUT.mkdir(exist_ok=True)
    command = [sys.executable, "-m", "pytest", "-q", "--basetemp", ".test-tmp", "--junitxml", str(OUT / "pytest.xml")]
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
                            env={**os.environ, "PYTHONUTF8": "1"})
    (OUT / "pytest-output.txt").write_text(result.stdout + result.stderr, encoding="utf-8")
    print(result.stdout)
    suites = ET.parse(OUT / "pytest.xml").getroot()
    report = {"verified_at_utc": datetime.now(timezone.utc).isoformat(), "python": sys.version,
              "scope": "Contract, fictional mock and loopback HTTP only; no live source/model/Android verification",
              "pytest": {key: sum(int(s.attrib.get(key, 0)) for s in suites.findall("testsuite")) for key in ("tests", "failures", "errors", "skipped")}}
    if result.returncode != 0:
        report["passed"] = False
        (OUT / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        raise SystemExit(result.returncode)
    try:
        report["http_smoke"] = http_smoke()
        report["passed"] = True
    except Exception as exc:
        report.update(passed=False, http_error=str(exc))
        raise
    finally:
        (OUT / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    counts = report["pytest"]
    print(f"{counts['tests'] - counts['skipped']} passed, {counts['skipped']} skipped. "
          f"{report['http_smoke']['request_count']} loopback HTTP requests. Mock server stopped.")


if __name__ == "__main__":
    main()
