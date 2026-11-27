"""Local API entry: dynamic MySQL/Redis routes plus isolated demonstration endpoints."""
import logging

from dynamic_backend.jd_authorization import CALLBACK_PATH
from mock_api import app


class RedactJdCallback(logging.Filter):
    def filter(self, record):
        if isinstance(record.args, tuple) and len(record.args) >= 3:
            path = record.args[2]
            if isinstance(path, str) and path.partition("?")[0] == CALLBACK_PATH:
                record.args = (*record.args[:2], CALLBACK_PATH, *record.args[3:])
        return True


logging.getLogger("uvicorn.access").addFilter(RedactJdCallback())
