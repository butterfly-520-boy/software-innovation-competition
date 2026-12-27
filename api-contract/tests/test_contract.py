import json
from copy import deepcopy
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator, FormatChecker
from openapi_spec_validator import validate
from pydantic import ValidationError

import fixtures as f
import models as m
from export_contract import Clock, PNG, generate, operation_for, standalone_schema
from mock_api import create_app

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def api():
    clock = Clock()
    with TestClient(create_app(clock)) as client:
        yield client, clock


def create(client, scenario="single_product", body=None, key="create", session="local-demo"):
    response = client.post("/v1/tasks", json=body or f.request_body(scenario), headers={
        "Idempotency-Key": key, "X-Mock-Scenario": scenario, "X-Mock-Session": session})
    assert response.status_code == 201, response.text
    return response


def finish(client, clock, task):
    clock.value += 4
    response = client.get(f"/v1/tasks/{task['task_id']}")
    assert response.status_code == 200, response.text
    done = response.json()["data"]
    result = client.get(f"/v1/tasks/{task['task_id']}/results/{done['latest_result_id']}")
    assert result.status_code == 200, result.text
    return done, result.json()["data"]


def validator(spec, schema):
    root = {**schema, "components": spec["components"]}
    return Draft202012Validator(root, format_checker=FormatChecker())


def test_openapi_document_valid_and_exports_agree():
    spec = json.loads((ROOT / "openapi.json").read_text(encoding="utf-8"))
    validate(spec)
    assert yaml.safe_load((ROOT / "openapi.yaml").read_text(encoding="utf-8")) == spec
    removal_path = "/v1/live/tasks/{task_id}/comparison/remove"
    removal = spec["paths"][removal_path]["post"]
    assert removal["operationId"] == "liveRemoveComparisonItem"
    assert {"200", "412", "428"} <= removal["responses"].keys()
    existing_paths = {path: methods for path, methods in spec["paths"].items() if path != removal_path}
    assert len(existing_paths) == 54
    assert sum(len(v) for v in existing_paths.values()) == 58
    legacy = {k: v for k, v in spec['paths'].items() if not k.startswith('/v1/live/')}
    assert len(legacy) == 12
    assert sum(len(v) for v in legacy.values()) == 13


def test_generated_files_have_no_drift():
    spec, messages = generate()
    assert spec == json.loads((ROOT / "openapi.json").read_text(encoding="utf-8"))
    stored = json.loads((ROOT / "examples/http-exchanges.json").read_text(encoding="utf-8"))
    assert messages == stored["exchanges"]
    for name, filename in [("Result", "result"), ("TaskCreate", "task-create"), ("Evidence", "evidence")]:
        assert standalone_schema(spec, name) == json.loads((ROOT / f"schemas/{filename}.schema.json").read_text(encoding="utf-8"))


def test_every_fixture_validates_against_its_operation():
    spec = json.loads((ROOT / "openapi.json").read_text(encoding="utf-8"))
    messages = json.loads((ROOT / "examples/http-exchanges.json").read_text(encoding="utf-8"))["exchanges"]
    operations = set()
    for msg in messages:
        req, res = msg["request"], msg["response"]
        _, op = operation_for(spec, req["method"], req["path"])
        operations.add(op["operationId"])
        if "body" in req:
            validator(spec, op["requestBody"]["content"][req["content_type"]]["schema"]).validate(req["body"])
        for param in op["parameters"] if "parameters" in op else []:
            source = req["query"] if param["in"] == "query" else req["headers"] if param["in"] == "header" else {}
            if param["name"] in source:
                value = source[param["name"]]
                validator(spec, param["schema"]).validate(value)
        validator(spec, op["responses"][str(res["status"])]["content"]["application/json"]["schema"]).validate(res["body"])
        assert res["body"]["meta"]["data_mode"] == "mock"
        if op["operationId"] == "getResult":
            m.Result.model_validate(res["body"]["data"])
    assert len(operations) == 13


@pytest.mark.parametrize("scenario", f.SCENARIOS)
def test_scenario_states_and_result_shapes(api, scenario):
    client, clock = api
    created = create(client, scenario)
    task = created.json()["data"]
    rid = task["active_run"]["run_id"]
    assert created.headers["X-Data-Mode"] == "mock"
    assert created.headers["Task-Revision"] == "1"
    clock.value += 5
    run = client.get(f"/v1/runs/{rid}").json()["data"]
    if scenario == "needs_confirmation":
        assert run["state"] == "needs_confirmation" and run["confirmations"]
    elif scenario == "failed_run":
        assert run["state"] == "failed" and run["result_id"] is None
    else:
        assert run["state"] == "succeeded"
        _, result = finish(client, clock, task)
        m.Result.model_validate(result)
        if scenario == "partial_source_failure":
            assert result["quality"] == "partial"
            assert any(b["type"] == "evidence_issues" for b in result["blocks"])


@pytest.mark.parametrize("pid", [row[0] for row in f.CATALOG])
def test_all_six_categories_have_mock_records_and_results(api, pid):
    client, clock = api
    body = f.request_body()
    body["alternatives"] = [f.alternative(pid)]
    task = create(client, body=body).json()["data"]
    _, result = finish(client, clock, task)
    for ref in result["evidence_refs"]:
        response = client.get(f"/v1/tasks/{task['task_id']}/evidence/{ref['evidence_id']}", params={"version": ref["version"]})
        assert response.status_code == 200
        assert response.json()["data"]["product_id"] == pid


def test_idempotent_create_replay_and_body_conflict(api):
    client, _ = api
    first, second = create(client), create(client)
    assert first.json() == second.json()
    assert second.headers["Idempotency-Replayed"] == "true"
    changed = f.request_body()
    changed["constraints"]["budget"]["amount"] = "1.00"
    conflict = client.post("/v1/tasks", json=changed, headers={"Idempotency-Key": "create"})
    assert conflict.status_code == 409


def test_update_preconditions_defaults_and_retry_replay(api):
    client, clock = api
    task = create(client).json()["data"]
    path = f"/v1/tasks/{task['task_id']}"
    body = {"constraints": {"budget": {"amount": "5100.00", "currency": "CNY", "basis": "incremental_spend"}}}
    assert client.patch(path, json=body, headers={"Idempotency-Key": "missing"}).status_code == 428
    assert client.patch(path, json=body, headers={"Idempotency-Key": "wrong", "If-Task-Revision": "9"}).status_code == 412
    headers = {"Idempotency-Key": "patch", "If-Task-Revision": "1"}
    updated = client.patch(path, json=body, headers=headers)
    assert updated.status_code == 200, updated.text
    assert updated.json()["data"]["revision"] == 2
    assert updated.json()["data"]["constraints"]["owned_items"] == []
    assert client.patch(path, json=body, headers=headers).json() == updated.json()
    assert client.patch(path, json=body, headers={"Idempotency-Key": "stale", "If-Task-Revision": "1"}).status_code == 412
    finish(client, clock, updated.json()["data"])


def test_late_old_run_does_not_overwrite_current_result(api):
    client, clock = api
    task = create(client, "stale_result").json()["data"]
    old = task["active_run"]["run_id"]
    clock.value += 0.1
    new = client.patch(f"/v1/tasks/{task['task_id']}", json={"constraints": {"use_cases": ["新用途"]}},
                       headers={"Idempotency-Key": "update", "If-Task-Revision": "1"}).json()["data"]
    clock.value += 0.4
    current = client.get(f"/v1/tasks/{task['task_id']}").json()["data"]
    assert current["result_is_current"]
    result_id = current["latest_result_id"]
    clock.value += 3
    old_run = client.get(f"/v1/runs/{old}").json()["data"]
    current = client.get(f"/v1/tasks/{task['task_id']}").json()["data"]
    assert old_run["state"] == "superseded"
    assert current["latest_result_id"] == result_id
    assert current["active_run"]["run_id"] == new["active_run"]["run_id"]
    assert current["revision"] == 2


def test_same_revision_refresh_does_not_publish_previous_run(api):
    client, clock = api
    task = create(client).json()["data"]
    response = client.post(f"/v1/tasks/{task['task_id']}/runs", json={"reason": "refresh"},
                           headers={"Idempotency-Key": "refresh", "If-Task-Revision": "1"})
    assert response.status_code == 201
    new_run = response.json()["data"]
    clock.value += 1
    done, result = finish(client, clock, task)
    assert done["revision"] == 1 and result["run_id"] == new_run["run_id"]


def test_confirmation_and_empty_selection(api):
    client, clock = api
    task = create(client, "needs_confirmation").json()["data"]
    path = f"/v1/tasks/{task['task_id']}"
    updated = client.patch(path, json={"alternatives": [f.alternative("camera_a")]},
                           headers={"Idempotency-Key": "confirm", "If-Task-Revision": "1"})
    assert updated.status_code == 200
    finish(client, clock, updated.json()["data"])
    cleared = client.patch(path, json={"alternatives": []}, headers={"Idempotency-Key": "clear", "If-Task-Revision": "2"})
    assert cleared.status_code == 200
    assert cleared.json()["data"]["active_run"]["state"] == "needs_confirmation"


def test_correction_recalculates_and_preserves_history(api):
    client, clock = api
    task = create(client).json()["data"]
    _, old_result = finish(client, clock, task)
    path = f"/v1/tasks/{task['task_id']}/evidence/evidence_phone_a_purchase_cost"
    changed = client.post(path + "/corrections", json={"base_evidence_version": 1,
        "changes": {"value": {"kind": "money", "amount": "4000.00", "currency": "CNY"}}, "reason": "模拟核对"},
        headers={"Idempotency-Key": "correct", "If-Task-Revision": "1"})
    assert changed.status_code == 201, changed.text
    assert changed.json()["data"]["corrected_evidence"]["version"] == 2
    _, new_result = finish(client, clock, changed.json()["data"]["task"])
    cost = next(b for b in new_result["blocks"] if b["block_id"] == "block_purchase_cost")
    assert cost["data"][0]["value"]["amount"] == "4000.00"
    assert client.get(path, params={"version": 1}).json()["data"]["value"]["amount"] == "4999.00"
    assert client.get(path, params={"version": 2}).json()["data"]["source"]["kind"] == "user_text"
    historical = client.get(f"/v1/tasks/{task['task_id']}/results/{old_result['result_id']}").json()["data"]
    assert historical == old_result


def test_rejected_correction_does_not_change_task(api):
    client, _ = api
    task = create(client).json()["data"]
    path = f"/v1/tasks/{task['task_id']}"
    bad = client.post(path + "/evidence/evidence_phone_a_purchase_cost/corrections", json={"base_evidence_version": 1,
        "changes": {"value": {"kind": "number", "value": 4000.0, "unit": "g"}}, "reason": "错误单位"},
        headers={"Idempotency-Key": "bad", "If-Task-Revision": "1"})
    assert bad.status_code == 422
    assert client.get(path).json()["data"]["revision"] == 1


def test_upload_reference_append_and_isolation(api):
    client, _ = api
    task = create(client).json()["data"]
    asset = client.post("/v1/assets", files={"file": ("demo.png", PNG, "image/png")})
    assert asset.status_code == 201
    aid = asset.json()["data"]["asset_id"]
    body = {"inputs": [{"kind": "asset_ref", "entry": "screen", "payload": {"asset_id": aid}}]}
    added = client.post(f"/v1/tasks/{task['task_id']}/inputs", json=body, headers={"Idempotency-Key": "append", "If-Task-Revision": "1"})
    assert added.status_code == 201 and added.json()["data"]["task"]["revision"] == 2
    assert client.get(f"/v1/tasks/{task['task_id']}", headers={"X-Mock-Session": "other"}).status_code == 404
    other = create(client, session="other", key="other_create").json()["data"]
    denied = client.post(f"/v1/tasks/{other['task_id']}/inputs", json=body,
                         headers={"X-Mock-Session": "other", "Idempotency-Key": "cross", "If-Task-Revision": "1"})
    assert denied.status_code == 404


@pytest.mark.parametrize("body", [
    {"inputs": []},
    {"inputs": [{"kind": "query", "entry": "screen", "payload": {"text": "x"}}]},
    {"inputs": [{"kind": "link", "entry": "share", "payload": {"url": "not-a-url"}}]},
    {"inputs": [{"kind": "query", "entry": "search", "payload": {"text": "x", "url": "https://example.invalid"}}]},
    {"inputs": [{"kind": "query", "entry": "search", "payload": {"text": "x"}}], "unexpected": True},
])
def test_invalid_inputs_rejected_by_runtime_and_schema(api, body):
    client, _ = api
    spec = client.get("/openapi.json").json()
    schema = spec["paths"]["/v1/tasks"]["post"]["requestBody"]["content"]["application/json"]["schema"]
    assert list(validator(spec, schema).iter_errors(body))
    response = client.post("/v1/tasks", json=body, headers={"Idempotency-Key": "invalid"})
    assert response.status_code == 422
    m.ErrorResponse.model_validate(response.json())


@pytest.mark.parametrize("bad", [{}, {"constraints": None}, {"alternatives": None}])
def test_invalid_patch_schema_matches_runtime(api, bad):
    client, _ = api
    task = create(client).json()["data"]
    response = client.patch(f"/v1/tasks/{task['task_id']}", json=bad, headers={"Idempotency-Key": "invalid", "If-Task-Revision": "1"})
    assert response.status_code == 422
    spec = client.get("/openapi.json").json()
    schema = spec["paths"]["/v1/tasks/{task_id}"]["patch"]["requestBody"]["content"]["application/json"]["schema"]
    assert list(validator(spec, schema).iter_errors(bad))


@pytest.mark.parametrize("amount", [5000, "-1.00", "01.00", "1.234", "NaN"])
def test_money_type_and_precision(api, amount):
    client, _ = api
    body = f.request_body()
    body["constraints"]["budget"]["amount"] = amount
    assert client.post("/v1/tasks", json=body, headers={"Idempotency-Key": "invalid"}).status_code == 422


def test_missing_value_and_bad_provenance_rejected_by_json_schema():
    schema = json.loads((ROOT / "schemas/result.schema.json").read_text(encoding="utf-8"))
    task = {"task_id": "task_demo", "revision": 1, **f.request_body()}
    result = f.make_result(task, "run_demo", "result_demo", f.evidence_catalog(), "single_product")
    value = deepcopy(result)
    matrix = next(b for b in value["blocks"] if b["type"] == "capability_matrix")
    matrix["rows"][0]["cells"][0]["value"] = {"kind": "number", "value": 0.0, "unit": "score"}
    assert list(Draft202012Validator(schema, format_checker=FormatChecker()).iter_errors(value))
    with pytest.raises(ValidationError):
        m.Result.model_validate(value)


def test_semantic_units_and_series_and_reference_checks():
    task = {"task_id": "task_demo", "revision": 1, **f.request_body()}
    result = f.make_result(task, "run_demo", "result_demo", f.evidence_catalog(), "single_product")
    bad_unit = deepcopy(result)
    next(b for b in bad_unit["blocks"] if b["type"] == "metric_comparison")["unit"] = "g"
    with pytest.raises(ValidationError):
        m.Result.model_validate(bad_unit)
    bad_ref = deepcopy(result)
    bad_ref["evidence_refs"] = []
    with pytest.raises(ValidationError):
        m.Result.model_validate(bad_ref)
    bad_series = deepcopy(result)
    next(b for b in bad_series["blocks"] if b["type"] == "series_chart")["series"][0]["points"][1]["x"] = -1.0
    with pytest.raises(ValidationError):
        m.Result.model_validate(bad_series)


def test_upload_errors_and_search_pagination(api):
    client, _ = api
    assert client.post("/v1/assets", files={"file": ("demo.txt", b"hi", "text/plain")}).status_code == 415
    assert client.post("/v1/assets", files={"file": ("demo.png", b"bad", "image/png")}).status_code == 422
    assert client.post("/v1/assets", files={"file": ("demo.png", PNG + b"x" * 10485760, "image/png")}).status_code == 413
    first = client.get("/v1/products/search", params={"q": "演示", "limit": 2}).json()["data"]
    second = client.get("/v1/products/search", params={"q": "演示", "limit": 2, "cursor": first["next_cursor"]}).json()["data"]
    assert not set(p["product_id"] for p in first["items"]) & set(p["product_id"] for p in second["items"])
    assert client.get("/v1/products/search", params={"q": "other", "cursor": first["next_cursor"]}).status_code == 400
    assert client.get("/v1/products/search", params={"q": "演示", "cursor": "!"}).status_code == 400
    assert client.get("/v1/products/search", params={"q": "演示", "limit": 51}).status_code == 422
