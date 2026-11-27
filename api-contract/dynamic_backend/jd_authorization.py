"""JD native OAuth handoff. The app receives only an attempt ID and its status."""
from dataclasses import dataclass, field
from hmac import compare_digest
import json
import os
import re
import secrets
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from fastapi.responses import HTMLResponse
from redis import RedisError

from .config import ROOT
from .repository import BackendError


AUTHORIZE = "https://open-oauth.jd.com/oauth2/to_login"
TOKEN = "https://open-oauth.jd.com/oauth2/access_token"
CALLBACK_PATH = "/v1/live/jd-authorization/callback"
SCOPE = "snsapi_union_login"
STATE = re.compile(r"[0-9a-f]{48}")
ATTEMPT = re.compile(r"[0-9a-f]{32}")
TTL = 600


@dataclass(frozen=True)
class JdOAuthConfig:
    app_key: str
    app_secret: str = field(repr=False)
    redirect_uri: str = ""

    @classmethod
    def load(cls):
        values = {}
        example = ROOT / "deploy/jd-oauth.env"
        if example.is_file():
            for line in example.read_text(encoding="utf-8-sig").splitlines():
                name, separator, value = line.partition("=")
                if separator and not name.lstrip().startswith("#"):
                    values[name.strip()] = value.strip()
        values.update(os.environ)
        return cls(*(values.get(key, "").strip() for key in (
            "JD_OAUTH_APP_KEY", "JD_OAUTH_APP_SECRET", "JD_OAUTH_REDIRECT_URI")))

    def ready(self):
        try:
            url = urlsplit(self.redirect_uri)
            return bool(self.app_key and self.app_secret and url.scheme == "https" and url.hostname
                        and not url.username and not url.password and url.path == CALLBACK_PATH
                        and not url.query and not url.fragment)
        except ValueError:
            return False


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def exchange_code(config, code):
    args = {
        "app_key": config.app_key,
        "app_secret": config.app_secret,
        "grant_type": "authorization_code",
        "code": code,
    }
    request = Request(f"{TOKEN}?{urlencode(args)}", headers={"Accept": "application/json"})
    try:
        with build_opener(NoRedirect()).open(request, timeout=8) as response:
            raw = response.read(32769)
        if len(raw) > 32768:
            return False
        payload = json.loads(raw)
        return isinstance(payload, dict) and payload.get("code") in (0, "0") and bool(payload.get("access_token"))
    except (OSError, ValueError, TypeError):
        return False


class JdAuthorization:
    def __init__(self, cache, namespace, config=None, exchange=exchange_code):
        self.cache = cache
        self.namespace = namespace
        self.config = config if config is not None else JdOAuthConfig.load()
        self.exchange = exchange

    def key(self, group, identifier):
        return f"{self.namespace}:jd-oauth:{group}:{identifier}"

    def start(self, owner):
        if not self.config.ready():
            raise BackendError(503, "JD_OAUTH_NOT_CONFIGURED",
                               "京东原生授权待配置。需要审核通过的应用和已登记的 HTTPS 回调地址。")
        state, attempt = secrets.token_hex(24), secrets.token_hex(16)
        pending = json.dumps({"owner": owner, "status": "pending"})
        state_key = self.key("state", state)
        attempt_key = self.key("attempt", attempt)
        try:
            with self.cache.pipeline() as pipe:
                pipe.setex(state_key, TTL, attempt)
                pipe.setex(attempt_key, TTL, pending)
                pipe.execute()
        except RedisError as exc:
            raise BackendError(503, "JD_OAUTH_UNAVAILABLE", "京东授权暂不可用。") from exc
        query = urlencode({"app_key": self.config.app_key, "response_type": "code",
                           "redirect_uri": self.config.redirect_uri, "state": state, "scope": SCOPE})
        return {"attempt": attempt, "authorize_url": f"{AUTHORIZE}?{query}"}

    def status(self, owner, attempt):
        try:
            raw = self.cache.get(self.key("attempt", attempt)) if ATTEMPT.fullmatch(attempt) else None
        except RedisError as exc:
            raise BackendError(503, "JD_OAUTH_UNAVAILABLE", "京东授权暂不可用。") from exc
        if raw:
            record = json.loads(raw)
            if compare_digest(record["owner"], owner):
                return {"status": record["status"]}
        raise BackendError(404, "JD_OAUTH_EXPIRED", "没有可核对的授权请求，请重新发起。")

    def finish(self, state, code):
        if not self.config.ready() or not state or not STATE.fullmatch(state):
            return None
        try:
            identifier = self.cache.getdel(self.key("state", state))
            if not identifier:
                return None
            attempt = identifier.decode() if isinstance(identifier, bytes) else identifier
            key = self.key("attempt", attempt)
            raw = self.cache.get(key)
            if not raw:
                return None
            record = json.loads(raw)
            if not code:
                record["status"] = "cancelled"
            elif len(code) <= 1024 and code.isprintable() and self.exchange(self.config, code):
                record["status"] = "authorized"
            else:
                record["status"] = "failed"
            self.cache.setex(key, TTL, json.dumps(record))
            return attempt
        except RedisError:
            return None


def return_page(attempt):
    headers = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
               "Content-Security-Policy": "default-src 'none'; base-uri 'none'; frame-ancestors 'none'"}
    if not attempt or not ATTEMPT.fullmatch(attempt):
        return HTMLResponse('<meta charset="utf-8"><title>数码选购</title><p>授权请求已失效，请返回数码选购重试。</p>',
                            status_code=400, headers=headers)
    url = f"digitalselection-jd://oauth/return?attempt={attempt}"
    return HTMLResponse(
        '<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<meta http-equiv="refresh" content="0;url={url}"><title>数码选购</title>'
        f'<h2>返回数码选购</h2><p><a href="{url}">打开数码选购查看结果</a></p>', headers=headers)
