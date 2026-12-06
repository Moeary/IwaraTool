"""Server mode: addresses the browser can load a server file or stream from.

On the desktop the player and the covers read a downloaded file straight from
its path.  In server mode (``app/server``) the viewer is a browser on another
device, so a path becomes ``/media/f/<token>/<name>``, which the web server
answers with the file (Range requests included).

The token carries the path itself and an HMAC over it, so nothing has to be
remembered and a path cannot be made up by the browser: only paths the app
handed out can be fetched (and only by a signed-in browser, see
``app/server/auth.py``).
"""
from __future__ import annotations

import base64
import hashlib
import hmac
from pathlib import Path
from urllib.parse import quote

PREFIX = "/media"
_state: dict[str, bytes | str] = {}


def enable(secret: bytes, prefix: str = PREFIX) -> None:
    """Called by the web server before the first session: hand out file addresses."""
    _state["secret"] = secret
    _state["prefix"] = prefix.rstrip("/")


def enabled() -> bool:
    return "secret" in _state


def prefix() -> str:
    return str(_state.get("prefix", PREFIX))


def _signature(raw: bytes) -> str:
    digest = hmac.new(bytes(_state["secret"]), raw, hashlib.sha256).digest()[:18]
    return base64.urlsafe_b64encode(digest).decode("ascii")


def _encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def token_for(path: str | Path) -> str:
    raw = str(path).encode("utf-8", "surrogateescape")
    return f"{_encode(raw)}.{_signature(raw)}"


def file_url(path: str | Path, *, download: bool = False) -> str:
    """``/media/f/<token>/<file name>`` (``?download=1`` asks the browser to save it)."""
    if not enabled():
        raise RuntimeError("web media is not enabled (server mode only)")
    name = quote(Path(path).name or "file")
    return f"{prefix()}/f/{token_for(path)}/{name}" + ("?download=1" if download else "")


def resolve(token: str) -> Path | None:
    """The path behind ``token``, or None when it was not signed here."""
    if not enabled():
        return None
    encoded, _, signature = token.partition(".")
    try:
        raw = _decode(encoded)
    except (ValueError, TypeError):
        return None
    if not signature or not hmac.compare_digest(signature, _signature(raw)):
        return None
    return Path(raw.decode("utf-8", "surrogateescape"))
