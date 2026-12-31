"""Single composition root. Legacy pilot routes require explicit dependency injection."""
import logging
import time

from dynamic_backend.jd_authorization import CALLBACK_PATH

from fastapi import FastAPI

from http_errors import ERRORS, register_handlers


class RedactJdCallback(logging.Filter):
    def filter(self, record):
        if isinstance(record.args, tuple) and len(record.args) >= 3:
            path = record.args[2]
            if isinstance(path, str) and path.partition("?")[0] == CALLBACK_PATH:
                record.args = (*record.args[:2], CALLBACK_PATH, *record.args[3:])
        return True


logging.getLogger("uvicorn.access").addFilter(RedactJdCallback())


def create_app(clock=time.monotonic, live_store=None, backend=None, *, include_demo=True):
    app = FastAPI(title="数码选购App核心接口（本地开发）", version="1.0.0-rc.2",
                  description="/v1/live为动态输入的MySQL/Redis后端，不导入固定商品目录；其余/v1路由是固定虚构Mock。"
                              "公开报价、受限来源测评、截图 OCR 和有界选购 Agent 按实际可用性返回；缺证据不推断。游客标识仅用于本机分区，不是生产认证；服务须绑定回环地址。",
                  responses=ERRORS, servers=[{"url": "http://127.0.0.1:8765", "description": "本机模拟服务"}])
    app.openapi_version = "3.1.1"
    register_handlers(app)
    if include_demo:
        from mock_routes import register_mock_routes
        register_mock_routes(app, clock)
    else:
        app.title = "数码选购 · 真实资料服务"
        app.description = "仅提供真实资料接口，访问时需要游客会话。"
        app.servers = [{"url": "http://127.0.0.1:8765", "description": "本机资料服务"}]

    if live_store is not None:
        # Explicit dependency injection only for archived source-pilot regression tests.
        from real_api import create_router
        app.include_router(create_router(live_store))
    else:
        from dynamic_backend.api import create_router
        app.include_router(create_router(backend))
    return app
