"""The access password of server mode.

Everything the server answers — the Flet client, its WebSocket, ``/media``
— needs a signed-in browser.  Signing in is a small page of its own
(``/login``), independent of the Flet interface, which sets a cookie:

    <expiry>.<HMAC(secret, expiry + password fingerprint)>

The secret is random and kept in the data folder, so sign-ins survive a
restart; changing the password changes the fingerprint and signs every
browser out.  Wrong passwords are slowed down per client address and locked
out for a while after many attempts.  The WebSocket is also refused when its
``Origin`` is another site (a page elsewhere cannot drive the app with the
viewer's cookie).

Apps paired with the server (``/api/v1/pair``, ``core/remote``) carry a token
naming their device instead of the cookie:

    d.<device id>.<expiry>.<HMAC(secret, "d." + device id + expiry + password fingerprint)>

in the ``X-IwaraTool-Token`` header, or ``?iwaratool_token=`` where a picture
or a video player cannot send headers.  It works only while the device is
still in the paired list (``devices.py``), so a device can be removed alone.
``/api``, ``/media`` and ``/relay`` answer the sites in ``allowed_origins``
across origins (CORS), for the WebAssembly page.
"""
from __future__ import annotations

import hashlib
import hmac
import html
import secrets
import time
from http.cookies import SimpleCookie
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

from ..logging_setup import get_logger

logger = get_logger(__name__)

COOKIE = "iwaratool_session"
MAX_AGE = 30 * 24 * 3600
LOGIN_PATH = "/login"
LOGOUT_PATH = "/logout"
FAILURES_BEFORE_LOCK = 10
LOCK_SECONDS = 15 * 60
SECRET_FILE = "web_secret"


def load_secret(data_dir: Path) -> bytes:
    """The server's signing key, made once and kept beside the settings (owner-only)."""
    path = data_dir / SECRET_FILE
    try:
        value = bytes.fromhex(path.read_text(encoding="ascii").strip())
        if len(value) >= 32:
            return value
    except (OSError, ValueError):
        pass
    value = secrets.token_bytes(32)
    data_dir.mkdir(parents=True, exist_ok=True)
    path.write_text(value.hex(), encoding="ascii")
    try:
        path.chmod(0o600)
    except OSError:
        pass
    return value


class Authenticator:
    def __init__(self, password: str, secret: bytes, devices=None):
        self._password = hashlib.sha256(password.encode("utf-8")).digest()
        self._secret = secret
        self.devices = devices  # devices.Devices: the apps that may use a device token

    def devices_key(self) -> str:
        """Names the password without revealing it (the paired list starts over when it changes)."""
        return hmac.new(self._secret, b"devices." + self._password, hashlib.sha256).hexdigest()[:32]

    def _sign(self, expiry: int) -> str:
        return hmac.new(self._secret, f"{expiry}.".encode() + self._password, hashlib.sha256).hexdigest()

    def issue(self, now: float | None = None, *, max_age: int = MAX_AGE) -> str:
        expiry = int((now or time.time()) + max_age)
        return f"{expiry}.{self._sign(expiry)}"

    def valid(self, token: str, now: float | None = None) -> bool:
        expiry_text, _, signature = (token or "").partition(".")
        if not expiry_text.isdigit() or not signature:
            return False
        if int(expiry_text) < (now or time.time()):
            return False
        return hmac.compare_digest(signature, self._sign(int(expiry_text)))

    def _sign_device(self, device_id: str, expiry: int) -> str:
        return hmac.new(self._secret, f"d.{device_id}.{expiry}.".encode() + self._password, hashlib.sha256).hexdigest()

    def issue_device(self, device_id: str, now: float | None = None, *, max_age: int) -> str:
        expiry = int((now or time.time()) + max_age)
        return f"d.{device_id}.{expiry}.{self._sign_device(device_id, expiry)}"

    def device_of(self, token: str, now: float | None = None) -> str:
        """The device a well-signed, unexpired device token names ('' otherwise; not whether it is still paired)."""
        parts = (token or "").split(".")
        if len(parts) != 4 or parts[0] != "d" or not parts[1].isalnum() or not parts[2].isdigit():
            return ""
        device_id, expiry = parts[1], int(parts[2])
        if expiry < (now or time.time()) or not hmac.compare_digest(parts[3], self._sign_device(device_id, expiry)):
            return ""
        return device_id

    def device_token_valid(self, token: str, address: str = "", now: float | None = None) -> bool:
        """A paired device's token, its device still listed (and noted as seen)."""
        device_id = self.device_of(token, now)
        return bool(device_id) and self.devices is not None and self.devices.seen(device_id, address, now)

    def check_password(self, candidate: str) -> bool:
        return hmac.compare_digest(hashlib.sha256(candidate.encode("utf-8")).digest(), self._password)


class Throttle:
    """Wrong passwords per client: a growing delay, then a lock-out."""

    def __init__(self):
        self._failures: dict[str, tuple[int, float]] = {}

    def locked(self, client: str, now: float | None = None) -> float:
        """Seconds the client still has to wait, 0 when it may try."""
        count, last = self._failures.get(client, (0, 0.0))
        if count < FAILURES_BEFORE_LOCK:
            return 0.0
        remaining = last + LOCK_SECONDS - (now or time.time())
        if remaining <= 0:
            self._failures.pop(client, None)
            return 0.0
        return remaining

    def failed(self, client: str, now: float | None = None) -> float:
        """Record a failure; returns how long to delay the answer."""
        count, _last = self._failures.get(client, (0, 0.0))
        self._failures[client] = (count + 1, now or time.time())
        if len(self._failures) > 10_000:  # forget the oldest rather than grow without end
            oldest = min(self._failures, key=lambda key: self._failures[key][1])
            self._failures.pop(oldest, None)
        return min(0.25 * (2 ** count), 4.0)

    def succeeded(self, client: str) -> None:
        self._failures.pop(client, None)


def _headers(scope) -> dict[str, str]:
    return {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}


def _cookie(headers: dict[str, str]) -> str:
    jar = SimpleCookie()
    try:
        jar.load(headers.get("cookie", ""))
    except Exception:
        return ""
    morsel = jar.get(COOKIE)
    return morsel.value if morsel else ""


def _same_origin(headers: dict[str, str]) -> bool:
    origin = headers.get("origin", "")
    if not origin:
        return True  # not a browser page asking (or an old one)
    host = headers.get("x-forwarded-host") or headers.get("host", "")
    return urlsplit(origin).netloc.lower() == host.split(",")[0].strip().lower()


def _query_token(scope) -> str:
    from ..core.remote.protocol import TOKEN_PARAM

    values = parse_qs(scope.get("query_string", b"").decode("latin-1")).get(TOKEN_PARAM)
    return values[0] if values else ""


def _token(scope, headers: dict[str, str]) -> str:
    from ..core.remote.protocol import TOKEN_HEADER

    return headers.get(TOKEN_HEADER.lower(), "") or _query_token(scope)


CORS_ALLOW_HEADERS = "content-type, x-iwaratool-token, authorization, x-version, x-site, range, accept, accept-language"
CORS_EXPOSE_HEADERS = "content-type, content-range, accept-ranges, content-length, etag, last-modified, retry-after"


def _safe_next(value: str) -> str:
    """Only a path on this server (never ``//elsewhere``)."""
    if not value.startswith("/") or value.startswith("//") or "\\" in value:
        return "/"
    return value


def _secure(scope, headers: dict[str, str]) -> bool:
    return scope.get("scheme") in ("https", "wss") or headers.get("x-forwarded-proto", "").startswith("https")


LOGIN_PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
<title>IwaraTool</title>
<link rel="icon" type="image/png" href="/favicon.png">
<style>
:root{color-scheme:light dark;--bg:#f6f6f8;--card:#fff;--text:#1b1b1f;--muted:#6b6b76;--accent:#d6336c;--line:#e2e2e8}
@media (prefers-color-scheme:dark){:root{--bg:#121216;--card:#1d1d23;--text:#ececf1;--muted:#a0a0ab;--line:#2c2c35}}
*{box-sizing:border-box}body{margin:0;min-height:100vh;display:grid;place-items:center;background:var(--bg);
color:var(--text);font:15px/1.5 system-ui,-apple-system,"Segoe UI","PingFang SC","Hiragino Sans","Microsoft YaHei",sans-serif}
form{width:min(360px,calc(100vw - 32px));background:var(--card);border:1px solid var(--line);border-radius:16px;padding:28px}
h1{margin:0 0 4px;font-size:22px}p{margin:0 0 20px;color:var(--muted)}
input{width:100%;padding:11px 12px;border-radius:10px;border:1px solid var(--line);background:transparent;color:inherit;font:inherit}
input:focus{outline:2px solid var(--accent);outline-offset:1px}
button{margin-top:14px;width:100%;padding:11px;border:0;border-radius:10px;background:var(--accent);color:#fff;font:inherit;font-weight:600;cursor:pointer}
.error{color:#e5484d;margin:12px 0 0;min-height:1.5em}
</style></head>
<body><form method="post" action="/login">
<h1>IwaraTool</h1><p data-i18n="hint">Enter the access password of this server.</p>
<input type="hidden" name="next" value="{next}">
<input type="password" name="password" autocomplete="current-password" autofocus required
 data-i18n-placeholder="password" placeholder="Password">
<button type="submit" data-i18n="submit">Sign in</button>
<div class="error" data-i18n="{error_key}">{error}</div>
</form>
<script>
const t={zh:{hint:"请输入此服务器的访问口令。",password:"访问口令",submit:"登录",wrong:"口令不正确。",locked:"尝试次数过多，请稍后再试。"},
ja:{hint:"このサーバーのアクセスパスワードを入力してください。",password:"パスワード",submit:"サインイン",wrong:"パスワードが違います。",locked:"試行回数が多すぎます。しばらくしてから再試行してください。"}};
const l=(navigator.language||"en").slice(0,2),d=t[l];if(d){document.documentElement.lang=l;
document.querySelectorAll("[data-i18n]").forEach(e=>{const k=e.dataset.i18n;if(d[k])e.textContent=d[k]});
document.querySelectorAll("[data-i18n-placeholder]").forEach(e=>{e.placeholder=d[e.dataset.i18nPlaceholder]})}
</script></body></html>
"""

ERRORS = {"wrong": "Wrong password.", "locked": "Too many attempts. Try again later."}


def login_page(next_path: str = "/", error: str = "") -> bytes:
    return (LOGIN_PAGE.replace("{next}", html.escape(_safe_next(next_path), quote=True))
            .replace("{error_key}", error).replace("{error}", html.escape(ERRORS.get(error, "")))).encode("utf-8")


class AuthMiddleware:
    """ASGI middleware: the sign-in page, and a valid cookie (or a paired app's token) for everything else.

    ``open_prefixes`` / ``open_paths`` pass without either (icons, the health check, pairing).
    ``token_prefixes`` also accept the token and answer ``allowed_origins`` across origins.
    ``own_paths`` (exact, HTTP only) check a token of their own (``mcp.py``).
    """

    def __init__(self, app, authenticator: Authenticator | None, *, open_prefixes: tuple[str, ...] = (),
                 open_paths: tuple[str, ...] = (), token_prefixes: tuple[str, ...] = (),
                 allowed_origins: tuple[str, ...] = (), throttle: Throttle | None = None,
                 own_paths: tuple[str, ...] = ()):
        self.app = app
        self.auth = authenticator
        self.open_prefixes = open_prefixes
        self.open_paths = open_paths
        self.token_prefixes = token_prefixes
        self.allowed_origins = tuple(o.rstrip("/") for o in allowed_origins)
        self.throttle = throttle or Throttle()
        self.own_paths = own_paths

    def _cors(self, headers: dict[str, str]) -> list[tuple[bytes, bytes]]:
        origin = headers.get("origin", "").rstrip("/")
        if not origin or (origin not in self.allowed_origins and "*" not in self.allowed_origins):
            return []
        found = [
            (b"access-control-allow-origin", origin.encode("latin-1")),
            (b"access-control-allow-methods", b"GET, HEAD, POST, PUT, DELETE, OPTIONS"),
            (b"access-control-allow-headers", CORS_ALLOW_HEADERS.encode()),
            (b"access-control-expose-headers", CORS_EXPOSE_HEADERS.encode()),
            (b"access-control-max-age", b"86400"),
            (b"vary", b"Origin"),
        ]
        if headers.get("access-control-request-private-network") == "true":
            # Chrome asks before a public page reaches a server on the local network.
            found.append((b"access-control-allow-private-network", b"true"))
        return found

    async def __call__(self, scope, receive, send):
        kind = scope["type"]
        if kind not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        path = scope.get("path", "")
        if path.startswith(self.open_prefixes) and self.open_prefixes:
            return await self.app(scope, receive, send)
        if kind == "http" and path in self.own_paths:
            return await self.app(scope, receive, send)
        headers = _headers(scope)
        if kind == "http" and self.token_prefixes and path.startswith(self.token_prefixes):
            return await self._token_route(scope, receive, send, headers, path)
        if kind == "websocket":
            if not _same_origin(headers) or (self.auth is not None and not self.auth.valid(_cookie(headers))):
                logger.warning("Refused a WebSocket from %s (origin %r)", _client(scope), headers.get("origin", ""))
                await send({"type": "websocket.close", "code": 4401})
                return
            return await self.app(scope, receive, send)
        if self.auth is None:
            if path in (LOGIN_PATH, LOGOUT_PATH):
                return await _redirect(send, "/")
            return await self.app(scope, receive, send)
        if path == LOGIN_PATH:
            return await self._login(scope, receive, send, headers)
        if path == LOGOUT_PATH:
            return await _redirect(send, LOGIN_PATH, cookie=_cookie_header("", 0, _secure(scope, headers)))
        if self.auth.valid(_cookie(headers)):
            return await self.app(scope, receive, send)
        accept = headers.get("accept", "")
        if scope.get("method") == "GET" and ("text/html" in accept or path in ("", "/")):
            target = path + ("?" + scope["query_string"].decode("latin-1") if scope.get("query_string") else "")
            return await _redirect(send, f"{LOGIN_PATH}?next={quote(target, safe='/')}")
        await _respond(send, 401, b"Sign in first.", "text/plain; charset=utf-8")

    async def _token_route(self, scope, receive, send, headers, path) -> None:
        """``/api``, ``/media``, ``/relay``: CORS for the allowed sites, then the token or the cookie."""
        cors = self._cors(headers)
        if scope.get("method") == "OPTIONS" and headers.get("access-control-request-method"):
            return await _respond(send, 204, b"", "text/plain", cors)
        if cors:
            inner = send

            async def send(message):  # noqa: F811 - the same send, with the CORS headers added
                if message["type"] == "http.response.start":
                    message = {**message, "headers": [*message.get("headers", []), *cors]}
                await inner(message)
        if (path in self.open_paths or self.auth is None
                or self.auth.device_token_valid(_token(scope, headers), _client(scope))
                or (_same_origin(headers) and self.auth.valid(_cookie(headers)))):
            return await self.app(scope, receive, send)
        await _respond(send, 401, b'{"error": "Sign in first.", "reason": "unpaired"}', "application/json")

    async def _login(self, scope, receive, send, headers) -> None:
        import asyncio

        query = parse_qs(scope.get("query_string", b"").decode("latin-1"))
        if scope.get("method") != "POST":
            if self.auth.valid(_cookie(headers)):
                return await _redirect(send, _safe_next((query.get("next") or ["/"])[0]))
            return await _respond(send, 200, login_page((query.get("next") or ["/"])[0]), "text/html; charset=utf-8")
        body = await _read_body(receive, limit=16 * 1024)
        form = parse_qs(body.decode("utf-8", "replace"))
        next_path = _safe_next((form.get("next") or ["/"])[0])
        client = _client(scope)
        if self.throttle.locked(client):
            return await _respond(send, 429, login_page(next_path, "locked"), "text/html; charset=utf-8")
        if not self.auth.check_password((form.get("password") or [""])[0]):
            delay = self.throttle.failed(client)
            logger.warning("Wrong web password from %s", client)
            await asyncio.sleep(delay)
            return await _respond(send, 401, login_page(next_path, "wrong"), "text/html; charset=utf-8")
        self.throttle.succeeded(client)
        cookie = _cookie_header(self.auth.issue(), MAX_AGE, _secure(scope, headers))
        await _redirect(send, next_path, cookie=cookie)


def _client(scope) -> str:
    client = scope.get("client")
    return str(client[0]) if client else "?"


def _cookie_header(value: str, max_age: int, secure: bool) -> str:
    parts = [f"{COOKIE}={value}", "Path=/", f"Max-Age={max_age}", "HttpOnly", "SameSite=Lax"]
    if secure:
        parts.append("Secure")
    return "; ".join(parts)


async def _read_body(receive, *, limit: int) -> bytes:
    body = b""
    while True:
        message = await receive()
        body += message.get("body", b"")
        if len(body) > limit:
            return b""
        if not message.get("more_body"):
            return body


async def _respond(send, status: int, body: bytes, content_type: str, extra: list[tuple[bytes, bytes]] = ()) -> None:
    headers = [(b"content-type", content_type.encode()), (b"content-length", str(len(body)).encode()),
               (b"cache-control", b"no-store"), (b"x-frame-options", b"DENY"), *extra]
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": body})


async def _redirect(send, location: str, *, cookie: str = "") -> None:
    extra = [(b"location", location.encode("latin-1", "replace"))]
    if cookie:
        extra.append((b"set-cookie", cookie.encode("latin-1")))
    await _respond(send, 303, b"", "text/plain", extra)
