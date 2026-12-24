"""HTTP client of an IwaraTool server (``app/server/api.py``) and a manager that forwards to it."""
from __future__ import annotations

import functools
from typing import Any
from urllib.parse import urlencode

from ...i18n import current_language, tr
from .. import net_errors
from . import protocol

TIMEOUT = 30
CALL_TIMEOUT = 600
# A lookup a page waits for (what is downloaded): give up soon on a NAS that is away.
LOOKUP_TIMEOUT = (5, 30)
PAIR_TIMEOUT = 15
UNPAIR_TIMEOUT = 5  # disconnecting does not wait long for a NAS that is away


class RemoteError(RuntimeError):
    """The server could not be reached or refused the call (the message says why)."""


class Unauthorized(RemoteError):
    """The token is no longer valid (this device was removed on the server, or its password changed)."""


class NotAvailable(RemoteError):
    """The server is an older version without this call."""


def normalize_url(url: str) -> str:
    import sys

    url = (url or "").strip().rstrip("/")
    if url and "://" not in url:
        # A page in the browser reaches only HTTPS servers; an app on the local network mostly plain HTTP.
        url = ("https://" if sys.platform == "emscripten" else "http://") + url
    return url


def _session():
    import requests

    session = requests.Session()
    session.headers["Accept"] = "application/json"
    return session


def _away(exc: Exception) -> RemoteError:
    """The server was not reached (what the error itself says is its cause, for the log)."""
    import sys

    why = net_errors.kind(exc)
    hint = tr("Check that the NAS is on, that its address is right and that this network can reach it.",
              "请确认 NAS 已开机、地址正确，且当前网络能访问到它。",
              "NAS の電源とアドレス、このネットワークから届くかを確認してください。")
    if why in (net_errors.CERTIFICATE, net_errors.INSECURE):
        hint = tr("Use an https:// address with a trusted certificate, or an http:// one within your own network.",
                  "请改用证书受信任的 https:// 地址；在自己的局域网内也可以用 http:// 地址。",
                  "信頼できる証明書の https:// アドレスか、自宅のネットワーク内なら http:// のアドレスを使ってください。")
    if why == net_errors.NO_WAY and sys.platform == "darwin":  # what macOS answers an app it keeps off the local network
        hint += tr(" On this Mac, IwaraTool must also be allowed under System Settings → Privacy & Security → Local Network.",
                   "这台 Mac 还需在「系统设置 → 隐私与安全性 → 本地网络」中允许 IwaraTool。",
                   "この Mac では「システム設定 → プライバシーとセキュリティ → ローカルネットワーク」でも IwaraTool を許可してください。")
    return RemoteError(net_errors.unreachable(tr("the NAS", "NAS", "NAS"), exc, hint=hint))


def _pairing_refused(status: int) -> str:
    """Why ``/pair`` said no, in this device's language (the server answers in English)."""
    return {
        401: tr("Wrong password.", "访问口令不正确。", "アクセスパスワードが違います。"),
        429: tr("Too many wrong passwords. Try again later.", "口令错误次数过多，请稍后再试。",
                "パスワードの誤りが多すぎます。しばらくしてから再試行してください。"),
        503: tr("This server does not pair devices.", "这台服务器未开放设备配对。",
                "このサーバーは端末のペアリングに対応していません。"),
    }.get(status, "")


def _error(response) -> RemoteError:
    pairing = "/pair" in str(getattr(response, "url", "") or "")
    try:
        body = response.json()
        message = str(body.get("error") or "") if isinstance(body, dict) else ""
    except ValueError:
        message = ""
    if 300 <= response.status_code < 400:
        # Never followed: the token would go to wherever the redirect points.  The hint is the
        # server's base address there (the part before /api/v1), which is what the field takes.
        from urllib.parse import urljoin

        target = urljoin(str(getattr(response, "url", "") or ""), str(response.headers.get("location", "") or ""))
        where = target.split(protocol.API_PREFIX, 1)[0].rstrip("/") if protocol.API_PREFIX in target else target
        return RemoteError(tr(f"The server redirects to {where}; enter that address instead.",
                              f"服务器重定向到 {where}，请改填这个地址。",
                              f"サーバーは {where} へリダイレクトしています。そのアドレスを入力してください。"))
    if pairing and message:  # said by the server itself, not by a proxy in front of it
        message = _pairing_refused(response.status_code) or message
    if not message:
        status = response.status_code
        # A proxy in front of the server answers for it while it is down or still starting.
        message = tr(f"IwaraTool on the NAS does not answer; it may still be starting (HTTP {status}).",
                     f"NAS 上的 IwaraTool 没有响应，可能仍在启动（HTTP {status}）。",
                     f"NAS の IwaraTool が応答しません。まだ起動中かもしれません（HTTP {status}）。") \
            if status in (502, 503, 504) else tr(f"The NAS answered with an error (HTTP {status}).",
                                                 f"NAS 返回错误（HTTP {status}）。",
                                                 f"NAS がエラーを返しました（HTTP {status}）。")
    if response.status_code == 401 and not pairing:
        return Unauthorized(tr("The NAS no longer accepts this device (it was removed there, or its password changed). "
                               "Connect again in Settings → Downloads.",
                               "NAS 不再接受本设备（已在 NAS 上移除，或访问口令已更改）。请在「设置 → 下载」中重新连接。",
                               "NAS はこの端末を受け付けなくなりました（NAS 側で削除されたか、パスワードが変更されました）。"
                               "設定 → ダウンロード で接続し直してください。"))
    if response.status_code == 401:
        return Unauthorized(message)
    if response.status_code == 400 and message.endswith(" is not available"):  # api.call: not a call it knows
        return NotAvailable(message)
    return RemoteError(message)


def _json_object(response) -> dict[str, Any]:
    """The answer as a JSON object; anything else (a proxy's login page, another site) is a connection error."""
    try:
        data = response.json()
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise _not_a_server()
    return data


def _not_a_server() -> RemoteError:
    return RemoteError(tr("This address does not answer like an IwaraTool server.",
                          "这个地址的应答不像 IwaraTool 服务器。",
                          "このアドレスは IwaraTool サーバーとして応答していません。"))


def pair(url: str, password: str, device: str, *, session=None) -> dict[str, Any]:
    """Sign this device in with the server's password: ``{"token", "version", "name"}``."""
    import requests

    session = session or _session()
    try:
        response = session.post(f"{normalize_url(url)}{protocol.API_PREFIX}/pair",
                                json={"password": password, "device": device}, timeout=PAIR_TIMEOUT,
                                allow_redirects=False)
    except requests.RequestException as exc:
        raise _away(exc) from exc
    if response.status_code != 200:
        raise _error(response)
    data = _json_object(response)
    if not data.get("token"):
        raise _not_a_server()
    return data


class RemoteClient:
    def __init__(self, url: str, token: str, *, session=None):
        self.url = normalize_url(url)
        self.token = token
        self.session = session or _session()
        self.session.headers[protocol.TOKEN_HEADER] = token

    def _post(self, path: str, payload: dict[str, Any], timeout=TIMEOUT) -> Any:
        import requests

        try:
            response = self.session.post(f"{self.url}{protocol.API_PREFIX}{path}", json=payload, timeout=timeout,
                                         allow_redirects=False)
        except requests.RequestException as exc:
            raise _away(exc) from exc
        if response.status_code != 200:
            raise _error(response)
        return _json_object(response)

    def call(self, method: str, *args, **kwargs) -> Any:
        # A listing pre-check reads a whole author or playlist on the server: allow it minutes.
        return self.call_within(CALL_TIMEOUT, method, *args, **kwargs)

    def call_within(self, timeout, method: str, *args, **kwargs) -> Any:
        data = self._post("/call", {"method": method, "args": protocol.encode(list(args)),
                                    "kwargs": protocol.encode(kwargs), "language": current_language()},
                          timeout=timeout)
        if isinstance(data, dict) and data.get("error"):
            raise RemoteError(str(data["error"]))
        return protocol.decode(data.get("result") if isinstance(data, dict) else None)

    def unpair(self) -> bool:
        """Leave the server's paired devices (best effort: False when it cannot be reached)."""
        try:
            return bool(self._post("/unpair", {}, timeout=UNPAIR_TIMEOUT).get("removed"))
        except (RemoteError, ValueError, AttributeError):
            return False

    def info(self) -> dict[str, Any]:
        import requests

        try:
            response = self.session.get(f"{self.url}{protocol.API_PREFIX}/info", timeout=PAIR_TIMEOUT,
                                        allow_redirects=False)
        except requests.RequestException as exc:
            raise _away(exc) from exc
        if response.status_code != 200:
            raise _error(response)
        return _json_object(response)

    def absolute(self, path: str) -> str:
        """A server path (``/media/…``) the player or an image can load: the address and the token."""
        if not path or "://" in path:
            return path
        joiner = "&" if "?" in path else "?"
        return f"{self.url}{path}{joiner}{urlencode({protocol.TOKEN_PARAM: self.token})}"


class _RemoteHistory:
    def __init__(self, client: RemoteClient):
        self._client = client

    def __getattr__(self, name: str):
        if name in protocol.HISTORY_METHODS:
            return functools.partial(self._client.call_within, LOOKUP_TIMEOUT, "history." + name)
        raise AttributeError(name)


class RemoteManager:
    """Quacks like the download manager for the downloads and the library; every call is a request."""

    remote = True

    def __init__(self, client: RemoteClient):
        self.client = client
        self.history = _RemoteHistory(client)
        self.media: dict[str, str] = {}  # server path → its /media address, from the last library read

    def __getattr__(self, name: str):
        if name in protocol.MANAGER_METHODS:
            return functools.partial(self.client.call, name)
        raise AttributeError(f"{name} is not available from an IwaraTool server")

    def library_snapshot(self):
        data = self.client.call("library_snapshot") or {}
        self.media.update(data.get("media") or {})
        states = {key: tuple(value) for key, value in (data.get("states") or {}).items()}
        tags = {key: tuple(value) for key, value in (data.get("tags") or {}).items()}
        return list(data.get("records") or []), states, tags, dict(data.get("infos") or {})

    def media_url(self, path: str) -> str:
        """The address of a server file the library listed, '' when it was not listed."""
        found = self.media.get(str(path or ""))
        return self.client.absolute(found) if found else ""

    def downloaded_media(self, video_id: str) -> str:
        """The server's copy of ``video_id`` as an address this device can play, '' when it has none."""
        return self.client.absolute(self.client.call_within(LOOKUP_TIMEOUT, "downloaded_media", video_id) or "")

    def download_states(self, video_ids: list[str]) -> dict[str, dict[str, str]]:
        """``{id: {"status", "task"}}``: what the server downloaded or queued of these videos (api.download_states)."""
        ids = list(dict.fromkeys(str(v).strip() for v in video_ids if str(v or "").strip()))
        states: dict[str, dict[str, str]] = {}
        for start in range(0, len(ids), protocol.STATES_LIMIT):
            batch = ids[start:start + protocol.STATES_LIMIT]
            try:
                found = self.client.call_within(LOOKUP_TIMEOUT, "download_states", batch)
            except NotAvailable:
                # A server before v1.4.1: its records alone (unchecked on its disk, no tasks).
                found = {video_id: {"status": "downloaded", "task": ""} for video_id in (self.history.get_records(batch) or {})}
            states.update(found if isinstance(found, dict) else {})
        return states

    def media_link(self, path: str, *, download: bool = False) -> str:
        """A file the server downloaded, as an address ('' when the server does not know it)."""
        return self.client.absolute(self.client.call("media_link", path, download) or "")

    def rules(self) -> dict[str, Any]:
        """``{"rules": [{"id", "name", …}], "active": id}`` — the server's download rules."""
        return self.client.call("rules") or {}

    def rule_payload(self, rule_id: str) -> dict[str, Any]:
        return self.client.call("rule_payload", rule_id) or {}
