"""Exception mapping shared by the development and live web applications."""
from uuid import uuid4

from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

import models as m

ERROR_STATUSES = (400, 401, 403, 404, 409, 412, 413, 415, 422, 428, 429, 503)
ERRORS = {code: {"model": m.ErrorResponse, "description": "统一结构错误；具体code见响应。"} for code in ERROR_STATUSES}


def error_body(code, message, *, retryable=False, **details):
    return {"error": {"code": code, "message": message, "retryable": retryable,
                      "details": details}, "meta": {"data_mode": "mock", "request_id": "request_" + uuid4().hex}}


def register_handlers(app):
    @app.middleware("http")
    async def response_headers(request, call_next):
        response = await call_next(request)
        response.headers["X-Data-Mode"] = "live" if request.url.path.startswith('/v1/live/') else "mock"
        response.headers["Cache-Control"] = "no-store"
        return response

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

    from dynamic_backend.common import BackendError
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
