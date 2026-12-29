"""Export the executable contract and deterministic HTTP fixtures (no live data)."""

from __future__ import annotations

import base64
import itertools
import json
import re
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import yaml
from fastapi.testclient import TestClient

import fixtures as f
from application import create_app

ROOT = Path(__file__).resolve().parent
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aDTsAAAAASUVORK5CYII=")


class Clock:
    def __init__(self):
        self.value = 0.0

    def __call__(self):
        return self.value


def operation_for(spec, method, path):
    for template, methods in spec["paths"].items():
        if method.lower() in methods and re.fullmatch(re.sub(r"\{[^}]+\}", "[^/]+", template), path):
            return template, methods[method.lower()]
    raise AssertionError((method, path))


def generate():
    clock = Clock()
    app = create_app(clock)
    spec = app.openapi()
    messages = []
    counter = itertools.count(1)

    def next_uuid():
        return SimpleNamespace(hex=f"{next(counter):032x}")

    with (
        patch("mock_store.uuid4", side_effect=next_uuid),
        patch("http_errors.uuid4", side_effect=next_uuid),
        patch("mock_store.stamp", return_value=f.STAMP),
        patch("mock_routes.stamp", return_value=f.STAMP),
        TestClient(app) as client,
    ):
        def send(label, method, path, body=None, headers=None, params=None, files=None):
            headers = headers or {}
            kwargs = {"headers": headers, "params": params}
            if body is not None:
                kwargs["json"] = body
            if files is not None:
                kwargs["files"] = files
            response = client.request(method, path, **kwargs)
            assert response.status_code < 400, (label, response.text)
            template, operation = operation_for(spec, method, path)
            request = {"method": method, "path": path, "path_template": template, "headers": headers, "query": params or {}}
            if body is not None:
                request.update(content_type="application/json", body=body)
            if files is not None:
                request.update(content_type="multipart/form-data", body={"file": "<PNG binary; see export_contract.PNG>"})
            messages.append({"label": label, "operation_id": operation["operationId"], "request": request,
                             "response": {"status": response.status_code,
                                          "headers": {k: v for k, v in response.headers.items() if k in ("task-revision", "location", "x-data-mode", "cache-control")},
                                          "body": response.json()}})
            return response

        send("catalog_capabilities", "GET", "/v1/capabilities")
        send("catalog_search", "GET", "/v1/products/search", params={"q": "演示"})
        send("catalog_product", "GET", "/v1/products/phone_a")
        asset = send("asset_upload", "POST", "/v1/assets", files={"file": ("demo.png", PNG, "image/png")}).json()["data"]
        saved = {}
        for scenario in f.SCENARIOS:
            created = send(f"{scenario}_create", "POST", "/v1/tasks", f.request_body(scenario),
                           {"Idempotency-Key": f"create_{scenario}", "X-Mock-Scenario": scenario})
            task = created.json()["data"]
            tid, rid = task["task_id"], task["active_run"]["run_id"]
            saved[scenario] = task
            send(f"{scenario}_queued", "GET", f"/v1/runs/{rid}")
            clock.value += 0.1
            send(f"{scenario}_progress", "GET", f"/v1/runs/{rid}")
            if scenario == "needs_confirmation":
                send("confirmation_resolve", "PATCH", f"/v1/tasks/{tid}", {"alternatives": [f.alternative("phone_a")]},
                     {"If-Task-Revision": "1", "Idempotency-Key": "confirm"})
            if scenario == "stale_result":
                updated = send("stale_result_change", "PATCH", f"/v1/tasks/{tid}",
                               {"constraints": {"budget": {"amount": "5000.00", "currency": "CNY"}}},
                               {"If-Task-Revision": "1", "Idempotency-Key": "change_stale"}).json()["data"]
                clock.value += 0.4
                send("stale_new_run_first", "GET", f"/v1/runs/{updated['active_run']['run_id']}")
            clock.value += 3.0
            send(f"{scenario}_terminal_run", "GET", f"/v1/runs/{rid}")
            terminal = send(f"{scenario}_terminal_task", "GET", f"/v1/tasks/{tid}").json()["data"]
            if terminal["latest_result_id"]:
                result = send(f"{scenario}_result", "GET", f"/v1/tasks/{tid}/results/{terminal['latest_result_id']}").json()["data"]
                for ref in result["evidence_refs"]:
                    send(f"{scenario}_{ref['evidence_id']}", "GET", f"/v1/tasks/{tid}/evidence/{ref['evidence_id']}", params={"version": ref["version"]})

        tid = saved["single_product"]["task_id"]
        appended = send("supplement_image", "POST", f"/v1/tasks/{tid}/inputs",
                        {"inputs": [{"kind": "asset_ref", "entry": "upload", "payload": {"asset_id": asset["asset_id"]}}]},
                        {"If-Task-Revision": "1", "Idempotency-Key": "append_image"}).json()["data"]["task"]
        corrected = send("correct_cost", "POST", f"/v1/tasks/{tid}/evidence/evidence_phone_a_purchase_cost/corrections",
                         {"base_evidence_version": 1, "changes": {"value": {"kind": "money", "amount": "4799.00", "currency": "CNY"}},
                          "reason": "模拟：用户核对报价"}, {"If-Task-Revision": str(appended["revision"]), "Idempotency-Key": "correct_cost"}).json()["data"]
        send("historical_evidence", "GET", f"/v1/tasks/{tid}/evidence/evidence_phone_a_purchase_cost", params={"version": 1})
        refreshed = send("refresh_run", "POST", f"/v1/tasks/{tid}/runs", {"reason": "refresh"},
                         {"If-Task-Revision": str(corrected["task"]["revision"]), "Idempotency-Key": "refresh"}).json()["data"]
        clock.value += 1.0
        done = send("corrected_task", "GET", f"/v1/tasks/{tid}").json()["data"]
        send("corrected_result", "GET", f"/v1/tasks/{tid}/results/{done['latest_result_id']}")

    # Include actual request/response samples in the OpenAPI document.
    for message in messages:
        req, res = message["request"], message["response"]
        op = spec["paths"][req["path_template"]][req["method"].lower()]
        if "body" in req:
            content = op["requestBody"]["content"][req["content_type"]]
            content.setdefault("examples", {})[message["label"]] = {"value": deepcopy(req["body"])}
        content = op["responses"][str(res["status"])]["content"]["application/json"]
        content.setdefault("examples", {})[message["label"]] = {"value": deepcopy(res["body"])}
    for route, path in spec["paths"].items():
        for method, op in path.items():
            if method not in ("get", "post", "patch"):
                continue
            for response in op["responses"].values():
                response.setdefault("headers", {})["X-Data-Mode"] = {"schema": {"type": "string", "const": "live" if route.startswith('/v1/live/') else "mock"}, "description": "实际数据模式；live与Mock路由隔离。"}
    spec["info"]["description"] += "\n任务写入采用Task-Revision/If-Task-Revision应用层版本头；不对含动态状态的任务响应声明强ETag。"
    spec["x-contract-source"] = ["models.py", "mock_api.py", "dynamic_backend/contracts.py", "dynamic_backend/api.py", "export_contract.py"]
    return spec, messages


def standalone_schema(spec, name):
    available = spec["components"]["schemas"]
    found = {}

    def visit(obj):
        if isinstance(obj, dict):
            if "$ref" in obj:
                key = obj["$ref"].removeprefix("#/components/schemas/")
                if key not in found:
                    found[key] = deepcopy(available[key])
                    visit(found[key])
            for key, value in obj.items():
                if key != "$ref":
                    visit(value)
        elif isinstance(obj, list):
            for value in obj:
                visit(value)

    visit({"$ref": f"#/components/schemas/{name}"})
    raw = json.dumps({"$schema": "https://json-schema.org/draft/2020-12/schema", "$ref": f"#/$defs/{name}", "$defs": found}, ensure_ascii=False)
    return json.loads(raw.replace("#/components/schemas/", "#/$defs/"))


def dump_json(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main():
    spec, messages = generate()
    dump_json(ROOT / "openapi.json", spec)
    (ROOT / "openapi.yaml").write_text(yaml.safe_dump(spec, allow_unicode=True, sort_keys=False), encoding="utf-8")
    dump_json(ROOT / "examples" / "http-exchanges.json", {"data_mode": "mock", "note": "固定虚构资料；不代表真实商品、媒体、采集或模型效果。", "exchanges": messages})
    for name, filename in [("Result", "result"), ("TaskCreate", "task-create"), ("Evidence", "evidence")]:
        dump_json(ROOT / "schemas" / f"{filename}.schema.json", standalone_schema(spec, name))
    print(f"Exported {len(spec['paths'])} paths, {len(messages)} HTTP examples, 3 standalone schemas.")


if __name__ == "__main__":
    main()
