import json
from urllib.parse import parse_qs, urlsplit

import pytest

from dynamic_backend.jd_authorization import CALLBACK_PATH, JdAuthorization, JdOAuthConfig, return_page
from dynamic_backend.repository import BackendError


class MemoryRedis:
    def __init__(self):
        self.values = {}

    def pipeline(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return None

    def execute(self):
        return None

    def setex(self, key, seconds, value):
        self.values[key] = value

    def get(self, key):
        return self.values.get(key)

    def getdel(self, key):
        return self.values.pop(key, None)


def setup(exchange):
    callback = f"https://catalog.example.test{CALLBACK_PATH}"
    cache = MemoryRedis()
    auth = JdAuthorization(cache, "test", JdOAuthConfig("test-key", "test-secret", callback), exchange)
    return auth, cache, callback


def test_native_scope_callback_and_one_time_state():
    exchanges = []

    def exchange(config, code):
        exchanges.append(code)
        return code == "from-jd"

    auth, cache, callback = setup(exchange)
    created = auth.start("owner-1")
    url = urlsplit(created["authorize_url"])
    params = parse_qs(url.query)
    attempt = created["attempt"]
    state = params["state"][0]
    assert url.hostname == "open-oauth.jd.com"
    assert params["scope"] == ["snsapi_union_login"]
    assert params["redirect_uri"] == [callback]
    assert "test-secret" not in created["authorize_url"]
    assert auth.status("owner-1", attempt) == {"status": "pending"}
    assert auth.finish("0" * 48, "some-other-code") is None
    assert auth.finish(state, "from-jd") == attempt
    assert auth.finish(state, "from-jd") is None
    assert exchanges == ["from-jd"]
    assert auth.status("owner-1", attempt) == {"status": "authorized"}
    with pytest.raises(BackendError):
        auth.status("owner-2", attempt)
    payload = json.dumps(cache.values)
    assert "from-jd" not in payload and "test-secret" not in payload
    returned_html = return_page(attempt).body.decode()
    assert f"digitalselection-jd://oauth/return?attempt={attempt}" in returned_html
    assert state not in returned_html and "from-jd" not in returned_html


@pytest.mark.parametrize(("code", "status"), [(None, "cancelled"), ("wrong-code", "failed")])
def test_cancellation_or_invalid_code_never_reports_authorization(code, status):
    auth, _, _ = setup(lambda *_: False)
    created = auth.start("owner")
    state = parse_qs(urlsplit(created["authorize_url"]).query)["state"][0]
    auth.finish(state, code)
    assert auth.status("owner", created["attempt"]) == {"status": status}


def test_missing_platform_settings_fail_before_allocating_state():
    cache = MemoryRedis()
    auth = JdAuthorization(cache, "test", JdOAuthConfig("", ""))
    with pytest.raises(BackendError) as error:
        auth.start("owner")
    assert error.value.code == "JD_OAUTH_NOT_CONFIGURED"
    assert cache.values == {}
