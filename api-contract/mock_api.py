"""Local, stateful contract mock. No live collection, OCR, Agent or model runs here."""

from __future__ import annotations

import base64
import hashlib
import json
import threading
import time
from copy import deepcopy
from datetime import datetime, timezone
from typing import Annotated, Callable, Literal
from uuid import uuid4

from fastapi import FastAPI, File, Header, Query, Request, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

import fixtures as f
import models as m

Session = Annotated[str, Header(alias="X-Mock-Session", min_length=1, max_length=96,
    description="仅本机Mock的客户端分区标识，非生产认证。相同标识共享临时任务。")]
Idempotency = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=128,
    description="同会话/方法/路径下24小时内重试复用同键；不同请求体复用返回409。")]
Match = Annotated[str | None, Header(alias="If-Task-Revision", description="当前任务输入版本，如1。仅写操作校验；不是HTTP缓存验证器。")]
Scenario = Annotated[Literal[f.SCENARIOS], Header(alias="X-Mock-Scenario",
    description="仅Mock创建任务时有效。指定固定虚构场景，不是生产选购参数。")]


class MockError(Exception):
    def __init__(self, status, code, message, **details):
        self.status, self.code, self.message, self.details = status, code, message, details


def token(prefix):
    return f"{prefix}_{uuid4().hex}"


def stamp():
    return datetime.now(timezone.utc).isoformat()


def wrap(data):
    return {"data": data, "meta": {"data_mode": "mock", "request_id": token("request")}}


def error_body(code, message, *, retryable=False, **details):
    return {"error": {"code": code, "message": message, "retryable": retryable,
                      "details": details}, "meta": {"data_mode": "mock", "request_id": token("request")}}


class MockStore:
    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self.clock = clock
        self.lock = threading.RLock()
        self.sessions = {}

    def session(self, session):
        return self.sessions.setdefault(session, {"tasks": {}, "runs": {}, "results": {}, "assets": {}, "memo": {}})

    @staticmethod
    def revision_token(task):
        return str(task["revision"])

    def task(self, s, task_id):
        if task_id not in s["tasks"]:
            raise MockError(404, "NOT_FOUND", "任务不存在或不属于当前Mock分区。")
        return s["tasks"][task_id]

    def validate_refs(self, s, inputs, alternatives, constraints):
        catalog = f.products()

        def product(pid, variant=None):
            if pid not in catalog:
                raise MockError(404, "PRODUCT_NOT_FOUND", "Mock目录中没有该产品。")
            if variant is not None and variant not in {v["variant_id"] for v in catalog[pid]["variants"]}:
                raise MockError(422, "VARIANT_MISMATCH", "配置不属于指定产品。")

        for obj in inputs:
            p = obj["payload"]
            if obj["kind"] == "product_ref":
                product(p["product_id"], p.get("variant_id"))
            if obj["kind"] == "asset_ref" and p["asset_id"] not in s["assets"]:
                raise MockError(404, "ASSET_NOT_FOUND", "素材不存在或不属于当前Mock分区。")
        ids = [a["alternative_id"] for a in alternatives]
        if len(ids) != len(set(ids)):
            raise MockError(422, "DUPLICATE_ALTERNATIVE", "方案ID不得重复。")
        for item in [i for a in alternatives for i in a["items"]] + constraints.get("owned_items", []):
            product(item["product_id"], item.get("variant_id"))

    def check_match(self, task, match):
        if match is None:
            raise MockError(428, "PRECONDITION_REQUIRED", "请提供当前任务的If-Task-Revision。")
        if match != self.revision_token(task):
            raise MockError(412, "REVISION_CONFLICT", "任务条件已更新，请重新获取任务。", current_revision=task["revision"])

    def write(self, session, key, scope, body, response, action):
        """Atomically check replay before preconditions, then mutate and cache result."""
        with self.lock:
            s = self.session(session)
            fingerprint = hashlib.sha256(json.dumps(body, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
            memo_key = (scope, key)
            memo = s["memo"].get(memo_key)
            if memo and memo["expires"] > self.clock():
                if memo["fingerprint"] != fingerprint:
                    raise MockError(409, "IDEMPOTENCY_CONFLICT", "同一幂等键对应了不同请求。")
                response.headers.update(memo["headers"])
                response.headers["Idempotency-Replayed"] = "true"
                return deepcopy(memo["body"])
            working = deepcopy(s)
            data, headers = action(working)
            payload = wrap(deepcopy(data))
            response.headers.update(headers)
            working["memo"][memo_key] = {"fingerprint": fingerprint, "expires": self.clock() + 86400,
                                   "headers": dict(headers), "body": deepcopy(payload)}
            self.sessions[session] = working
            return payload

    def start_run(self, s, record, reason):
        task = record["task"]
        for run_record in s["runs"].values():
            old = run_record["run"]
            if old["task_id"] == task["task_id"] and old["state"] in ("queued", "running", "needs_confirmation"):
                old["state"] = "superseded"
        rid, result_id = token("run"), token("result")
        scenario = record["scenario"]
        blocked = not task["alternatives"]
        run = {"run_id": rid, "task_id": task["task_id"], "task_revision": task["revision"],
               "state": "queued", "stage": "resolve", "reason": reason, "result_id": None,
               "issues": [], "confirmations": [], "created_at": stamp(), "updated_at": stamp(), "poll_after_ms": 300}
        evidence = {eid: deepcopy(versions[max(versions)]) for eid, versions in record["evidence"].items()}
        result = None if blocked or scenario == "failed_run" else f.make_result(task, rid, result_id, evidence, scenario)
        if result:
            m.Result.model_validate(result)
        duration = 2.0 if scenario == "stale_result" and task["revision"] == 1 else 0.3
        s["runs"][rid] = {"run": run, "start": self.clock(), "duration": duration,
                           "result": result, "scenario": scenario, "blocked": blocked}
        task["active_run"] = run
        task["result_is_current"] = False
        return run

    def refresh_run(self, s, rr):
        run = rr["run"]
        elapsed = self.clock() - rr["start"]
        superseded = run["state"] == "superseded"
        if rr["blocked"]:
            if not superseded:
                run.update(state="needs_confirmation", confirmations=[{
                    "code": "ambiguous_variant", "message": "模拟：请选择明确产品与配置后继续。",
                    "candidate_product_ids": ["phone_a", "phone_b"], "resolve_via": "patch_task"}], poll_after_ms=0)
            return
        if elapsed < rr["duration"]:
            if not superseded:
                run["state"] = "queued" if elapsed < 0.05 else "running"
                run["stage"] = "resolve" if elapsed < 0.05 else "acquire"
            return
        run.update(stage="complete", poll_after_ms=0)
        if rr["scenario"] == "failed_run":
            if not superseded:
                run["state"] = "failed"
                run["issues"] = [{"code": "mock_failure", "message": "模拟执行失败，无分析结果。",
                                  "source_id": "mock_lab", "evidence_refs": [], "retryable": True}]
            return
        result = rr["result"]
        s["results"][result["result_id"]] = deepcopy(result)
        run["result_id"] = result["result_id"]
        if not superseded:
            run["state"] = "succeeded"
        if rr["scenario"] == "partial_source_failure":
            run["issues"] = deepcopy(result["blocks"][-1]["issues"])
        task = s["tasks"][run["task_id"]]["task"]
        if not superseded and task["revision"] == run["task_revision"] and task["active_run"]["run_id"] == run["run_id"]:
            task["latest_result_id"] = result["result_id"]
            task["result_is_current"] = True

    def view_task(self, s, record):
        # Time-based state simulation only; no GET triggers collection or model work.
        tid = record["task"]["task_id"]
        for rr in s["runs"].values():
            if rr["run"]["task_id"] == tid:
                self.refresh_run(s, rr)
        return deepcopy(record["task"])

    def bump(self, s, record, reason):
        task = record["task"]
        task["revision"] += 1
        task["updated_at"] = stamp()
        self.start_run(s, record, reason)
        return self.view_task(s, record)


ERROR_STATUSES = (400, 401, 403, 404, 409, 412, 413, 415, 422, 428, 429, 503)
ERRORS = {code: {"model": m.ErrorResponse, "description": "统一结构错误；具体code见响应。"} for code in ERROR_STATUSES}
TASK_HEADERS = {"Task-Revision": {"schema": {"type": "string", "pattern": "^[1-9][0-9]*$"}, "description": "任务输入版本，用于If-Task-Revision。"}}
CREATED_HEADERS = {**TASK_HEADERS, "Location": {"schema": {"type": "string"}, "description": "已创建资源路径。"}}


def create_app(clock=time.monotonic, live_store=None, backend=None):
    app = FastAPI(title="数码选购App核心接口（本地开发）", version="0.14.0",
                  description="/v1/live为动态输入的MySQL/Redis后端，不导入固定商品目录；其余/v1路由是固定虚构Mock。"
                              "尚未接入实时售价、媒体视频OCR或领域模型。游客标识仅用于本机分区，不是生产认证；服务须绑定回环地址。",
                  responses=ERRORS, servers=[{"url": "http://127.0.0.1:8765", "description": "本机模拟服务"}])
    app.openapi_version = "3.1.1"
    store = MockStore(clock)
    app.state.store = store

    @app.middleware("http")
    async def mock_headers(request, call_next):
        response = await call_next(request)
        response.headers["X-Data-Mode"] = "live" if request.url.path.startswith('/v1/live/') else "mock"
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(MockError)
    async def mock_error(request, exc):
        return JSONResponse(status_code=exc.status, content=error_body(exc.code, exc.message, **exc.details))

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        fields = [".".join(str(v) for v in e["loc"]) for e in exc.errors()]
        body = error_body("VALIDATION_ERROR", "请求字段不符合接口契约。", fields=fields)
        if request.url.path.startswith('/v1/live/'):
            body['meta']['data_mode'] = 'live'
        return JSONResponse(status_code=422, content=body)

    @app.exception_handler(HTTPException)
    async def http_error(request, exc):
        body = error_body("HTTP_ERROR", str(exc.detail))
        if request.url.path.startswith('/v1/live/'):
            body['meta']['data_mode'] = 'live'
        return JSONResponse(status_code=exc.status_code, content=body)

    from dynamic_backend.repository import BackendError
    from sqlalchemy.exc import SQLAlchemyError
    from redis.exceptions import RedisError

    @app.exception_handler(BackendError)
    async def backend_error(request, exc):
        body=error_body(exc.code,exc.message,**exc.details)
        body['meta']['data_mode']='live'
        return JSONResponse(status_code=exc.status,content=body)

    @app.exception_handler(SQLAlchemyError)
    @app.exception_handler(RedisError)
    async def service_error(request, exc):
        body=error_body('SERVICE_UNAVAILABLE','数据库或任务服务暂时不可用，请检查本地服务后重试。',retryable=True)
        body['meta']['data_mode']='live'
        return JSONResponse(status_code=503,content=body)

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

    if live_store is not None:
        # Explicit dependency injection only for archived source-pilot regression tests.
        from real_api import create_router
        app.include_router(create_router(live_store))
    else:
        from dynamic_backend.api import create_router
        app.include_router(create_router(backend))
    return app


app = create_app()
