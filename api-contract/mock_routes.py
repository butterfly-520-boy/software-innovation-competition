"""Fictional /v1 routes. Register only when explicitly composing a demo application."""
from __future__ import annotations

import base64
import json
from copy import deepcopy
from typing import Annotated, Literal

from fastapi import FastAPI, File, Header, Query, Request, Response, UploadFile
from fastapi.responses import JSONResponse

import fixtures as f
import models as m
from mock_store import MockError, MockStore, stamp, token, wrap
from http_errors import error_body

Session = Annotated[str, Header(alias="X-Mock-Session", min_length=1, max_length=96,
    description="仅本机Mock的客户端分区标识，非生产认证。相同标识共享临时任务。")]
Idempotency = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=128,
    description="同会话/方法/路径下24小时内重试复用同键；不同请求体复用返回409。")]
Match = Annotated[str | None, Header(alias="If-Task-Revision", description="当前任务输入版本，如1。仅写操作校验；不是HTTP缓存验证器。")]
Scenario = Annotated[Literal[f.SCENARIOS], Header(alias="X-Mock-Scenario",
    description="仅Mock创建任务时有效。指定固定虚构场景，不是生产选购参数。")]

TASK_HEADERS = {"Task-Revision": {"schema": {"type": "string", "pattern": "^[1-9][0-9]*$"}, "description": "任务输入版本，用于If-Task-Revision。"}}
CREATED_HEADERS = {**TASK_HEADERS, "Location": {"schema": {"type": "string"}, "description": "已创建资源路径。"}}


def register_mock_routes(app: FastAPI, clock):
    store = MockStore(clock)
    app.state.store = store

    @app.exception_handler(MockError)
    async def mock_error(request, exc):
        return JSONResponse(status_code=exc.status, content=error_body(exc.code, exc.message, **exc.details))

    @app.get("/v1/capabilities", response_model=m.Envelope[m.Capabilities], operation_id="getCapabilities", tags=["能力"])
    def get_capabilities():
        return wrap(f.capabilities())

    @app.get("/v1/products/search", response_model=m.Envelope[m.SearchResult], operation_id="searchProducts", tags=["产品"])
    def search_products(q: Annotated[str, Query(min_length=1, max_length=300)], category_id: m.Category | None = None,
                        cursor: str | None = None, limit: Annotated[int, Query(ge=1, le=50)] = 20):
        offset = 0
        if cursor:
            try:
                parsed = json.loads(base64.urlsafe_b64decode(cursor.encode()))
                if parsed["q"] != q or parsed["category_id"] != category_id or type(parsed["offset"]) is not int or parsed["offset"] < 0:
                    raise ValueError()
                offset = parsed["offset"]
            except (ValueError, KeyError, TypeError):
                raise MockError(400, "INVALID_CURSOR", "游标无效或不属于当前查询。")
        items = [p for p in f.products().values() if (category_id is None or p["category_id"] == category_id)
                 and q.casefold() in " ".join([p["model"], *p["aliases"]]).casefold()]
        next_cursor = None
        if offset + limit < len(items):
            next_cursor = base64.urlsafe_b64encode(json.dumps({"q": q, "category_id": category_id, "offset": offset + limit}).encode()).decode()
        return wrap({"items": items[offset:offset + limit], "next_cursor": next_cursor, "coverage": "mock_catalog"})

    @app.get("/v1/products/{product_id}", response_model=m.Envelope[m.Product], operation_id="getProduct", tags=["产品"])
    def get_product(product_id: m.Id):
        if product_id not in f.products():
            raise MockError(404, "PRODUCT_NOT_FOUND", "Mock目录中没有该产品。")
        return wrap(f.products()[product_id])

    @app.post("/v1/assets", status_code=201, response_model=m.Envelope[m.Asset], operation_id="uploadAsset", tags=["输入"])
    async def upload_asset(file: Annotated[UploadFile, File(description="PNG/JPEG/WebP，单文件最多10MiB。")],
                           session: Session = "local-demo"):
        try:
            if file.content_type not in ("image/png", "image/jpeg", "image/webp"):
                raise MockError(415, "UNSUPPORTED_MEDIA", "仅接收PNG/JPEG/WebP图片。")
            raw = await file.read(10485761)
            if len(raw) > 10485760:
                raise MockError(413, "ASSET_TOO_LARGE", "图片超过10MiB。")
            valid = (raw.startswith(b"\x89PNG\r\n\x1a\n") if file.content_type == "image/png" else
                     raw.startswith(b"\xff\xd8\xff") if file.content_type == "image/jpeg" else
                     raw.startswith(b"RIFF") and raw[8:12] == b"WEBP")
            if not valid:
                raise MockError(422, "INVALID_IMAGE_HEADER", "文件头与声明的图片类型不符。")
            data = {"asset_id": token("asset"), "mime_type": file.content_type, "size_bytes": len(raw), "state": "stored", "created_at": stamp()}
            with store.lock:
                store.session(session)["assets"][data["asset_id"]] = {"meta": data, "bytes": raw}
            return wrap(data)
        finally:
            await file.close()

    @app.post("/v1/tasks", status_code=201, response_model=m.Envelope[m.Task], operation_id="createTask", tags=["任务"],
              responses={201: {"headers": CREATED_HEADERS}})
    def create_task(body: m.TaskCreate, response: Response, idempotency: Idempotency,
                    session: Session = "local-demo", scenario: Scenario = "single_product"):
        data = body.model_dump(mode="json")

        def action(s):
            store.validate_refs(s, data["inputs"], data["alternatives"], data["constraints"])
            if not data["alternatives"] and scenario != "needs_confirmation":
                refs = [i["payload"] for i in data["inputs"] if i["kind"] == "product_ref"]
                data["alternatives"] = [f.alternative(r["product_id"]) for r in refs] if refs else f.request_body(scenario)["alternatives"]
            store.validate_refs(s, data["inputs"], data["alternatives"], data["constraints"])
            tid = token("task")
            task = {"task_id": tid, "revision": 1, **deepcopy(data), "active_run": {},
                    "latest_result_id": None, "result_is_current": False, "created_at": stamp(), "updated_at": stamp()}
            record = {"task": task, "scenario": scenario, "evidence": {eid: {1: e} for eid, e in f.evidence_catalog().items()}}
            s["tasks"][tid] = record
            store.start_run(s, record, "initial")
            return store.view_task(s, record), {"Location": f"/v1/tasks/{tid}", "Task-Revision": store.revision_token(task)}

        return store.write(session, idempotency, "POST /v1/tasks", {"body": data, "scenario": scenario}, response, action)

    @app.get("/v1/tasks/{task_id}", response_model=m.Envelope[m.Task], operation_id="getTask", tags=["任务"], responses={200: {"headers": TASK_HEADERS}})
    def get_task(task_id: m.Id, response: Response, session: Session = "local-demo"):
        with store.lock:
            s = store.session(session)
            record = store.task(s, task_id)
            response.headers["Task-Revision"] = store.revision_token(record["task"])
            return wrap(store.view_task(s, record))

    @app.patch("/v1/tasks/{task_id}", response_model=m.Envelope[m.Task], operation_id="updateTask", tags=["任务"], responses={200: {"headers": TASK_HEADERS}})
    def patch_task(task_id: m.Id, body: m.TaskPatch, response: Response, idempotency: Idempotency,
                   match: Match = None, session: Session = "local-demo"):
        changes = {key: (getattr(body, key).model_dump(mode="json") if key == "constraints" else
                        [item.model_dump(mode="json") for item in body.alternatives]) for key in body.model_fields_set}

        def action(s):
            record = store.task(s, task_id)
            task = record["task"]
            store.check_match(task, match)
            updated = {**task, **deepcopy(changes)}
            store.validate_refs(s, updated["inputs"], updated["alternatives"], updated["constraints"])
            task.update(changes)
            return store.bump(s, record, "conditions_changed"), {"Task-Revision": store.revision_token(task)}

        return store.write(session, idempotency, f"PATCH /v1/tasks/{task_id}", changes, response, action)

    @app.post("/v1/tasks/{task_id}/inputs", status_code=201, response_model=m.Envelope[m.InputMutation], operation_id="appendInputs", tags=["输入"], responses={201: {"headers": TASK_HEADERS}})
    def append_inputs(task_id: m.Id, body: m.InputsAppend, response: Response, idempotency: Idempotency,
                      match: Match = None, session: Session = "local-demo"):
        data = body.model_dump(mode="json")

        def action(s):
            record = store.task(s, task_id)
            task = record["task"]
            store.check_match(task, match)
            store.validate_refs(s, data["inputs"], task["alternatives"], task["constraints"])
            if len(task["inputs"]) + len(data["inputs"]) > 100:
                raise MockError(422, "INPUT_LIMIT", "每个任务最多保留100条输入。")
            indexes = list(range(len(task["inputs"]), len(task["inputs"]) + len(data["inputs"])))
            task["inputs"].extend(deepcopy(data["inputs"]))
            updated = store.bump(s, record, "inputs_changed")
            return {"added_input_indexes": indexes, "task": updated}, {"Task-Revision": store.revision_token(task)}

        return store.write(session, idempotency, f"POST /v1/tasks/{task_id}/inputs", data, response, action)

    @app.post("/v1/tasks/{task_id}/runs", status_code=201, response_model=m.Envelope[m.Run], operation_id="createRun", tags=["任务"], responses={201: {"headers": CREATED_HEADERS}})
    def create_run(task_id: m.Id, body: m.RunCreate, response: Response, idempotency: Idempotency,
                   match: Match = None, session: Session = "local-demo"):
        data = body.model_dump(mode="json")

        def action(s):
            record = store.task(s, task_id)
            store.check_match(record["task"], match)
            run = store.start_run(s, record, body.reason)
            return deepcopy(run), {"Location": f"/v1/runs/{run['run_id']}", "Task-Revision": store.revision_token(record["task"])}

        return store.write(session, idempotency, f"POST /v1/tasks/{task_id}/runs", data, response, action)

    @app.get("/v1/runs/{run_id}", response_model=m.Envelope[m.Run], operation_id="getRun", tags=["任务"])
    def get_run(run_id: m.Id, session: Session = "local-demo"):
        with store.lock:
            s = store.session(session)
            if run_id not in s["runs"]:
                raise MockError(404, "NOT_FOUND", "执行批次不存在或不属于当前Mock分区。")
            store.refresh_run(s, s["runs"][run_id])
            return wrap(deepcopy(s["runs"][run_id]["run"]))

    @app.get("/v1/tasks/{task_id}/results/{result_id}", response_model=m.Envelope[m.Result], operation_id="getResult", tags=["结果"])
    def get_result(task_id: m.Id, result_id: m.Id, session: Session = "local-demo"):
        with store.lock:
            s = store.session(session)
            store.view_task(s, store.task(s, task_id))
            result = s["results"].get(result_id)
            if not result or result["task_id"] != task_id:
                raise MockError(404, "RESULT_NOT_READY", "结果尚不可用或不属于当前任务。")
            return wrap(deepcopy(result))

    @app.get("/v1/tasks/{task_id}/evidence/{evidence_id}", response_model=m.Envelope[m.Evidence], operation_id="getEvidence", tags=["证据"])
    def get_evidence(task_id: m.Id, evidence_id: m.Id, session: Session = "local-demo",
                     version: Annotated[int | None, Query(ge=1, description="不传取当前版；历史结果按其引用版本查询。") ] = None):
        with store.lock:
            record = store.task(store.session(session), task_id)
            versions = record["evidence"].get(evidence_id)
            if not versions or (version is not None and version not in versions):
                raise MockError(404, "EVIDENCE_NOT_FOUND", "没有该证据版本。")
            return wrap(deepcopy(versions[version or max(versions)]))

    @app.post("/v1/tasks/{task_id}/evidence/{evidence_id}/corrections", status_code=201,
              response_model=m.Envelope[m.CorrectionMutation], operation_id="correctEvidence", tags=["证据"], responses={201: {"headers": TASK_HEADERS}})
    def correct_evidence(task_id: m.Id, evidence_id: m.Id, body: m.CorrectionCreate, response: Response,
                         idempotency: Idempotency, match: Match = None, session: Session = "local-demo"):
        data = body.model_dump(mode="json", exclude_unset=True)

        def action(s):
            record = store.task(s, task_id)
            task = record["task"]
            store.check_match(task, match)
            versions = record["evidence"].get(evidence_id)
            if not versions:
                raise MockError(404, "EVIDENCE_NOT_FOUND", "没有该证据。")
            if max(versions) != body.base_evidence_version:
                raise MockError(409, "EVIDENCE_VERSION_CONFLICT", "证据已更新，请先核查当前版本。")
            correction_id = token("correction")
            new = {**deepcopy(versions[max(versions)]), **data["changes"], "version": max(versions) + 1,
                   "evidence_type": "user_provided", "extraction_status": "needs_review",
                   "source": {"kind": "user_text", "input_index": len(task["inputs"]), "excerpt": body.reason, "collected_at": stamp()}}
            # Guard the simple fixture calculator against unsupported value changes.
            metric, value = new["metric_id"], new["value"]
            if ((metric == "purchase_cost" and (value["kind"] != "money" or value["currency"] != "CNY")) or
                (metric == "carry_weight" and (value["kind"] != "number" or value["unit"] != "g" or value["value"] < 0)) or
                (metric == "power_curve" and (value["kind"] != "series" or value["x_unit"] != "s" or value["y_unit"] != "W"))):
                raise MockError(422, "METRIC_VALUE_MISMATCH", "该值类型或单位与Mock指标定义不符。")
            if metric == "purchase_cost" and float(value["amount"]) > 10000000:
                raise MockError(422, "MOCK_VALUE_RANGE", "模拟单项价格上限为1000万元。")
            if metric == "carry_weight" and value["value"] > 1000000:
                raise MockError(422, "MOCK_VALUE_RANGE", "模拟单项重量上限为1000000g。")
            m.Evidence.model_validate(new)
            versions[new["version"]] = new
            task["inputs"].append({"kind": "text", "entry": "upload", "payload": {"text": body.reason}})
            updated = store.bump(s, record, "correction")
            return {"correction_id": correction_id, "corrected_evidence": new, "task": updated}, {"Task-Revision": store.revision_token(task)}

        return store.write(session, idempotency, f"POST /v1/tasks/{task_id}/evidence/{evidence_id}/corrections", data, response, action)
