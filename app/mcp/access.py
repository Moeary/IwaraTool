"""Who may use the MCP endpoint: the switch in Settings and the agents' token.

``mcp.json`` in the data folder (owner-only, never in a backup) holds the
token, an optional GitHub token for bug reports and the reports sent.
"""
from __future__ import annotations

import hmac
import json
import os
import secrets
import threading
from pathlib import Path
from typing import Any

from ..config import app_config
from ..logging_setup import get_logger

logger = get_logger(__name__)

FILE_NAME = "mcp.json"
ENDPOINT = "/mcp"
TOKEN_PREFIX = "iwt_"

_lock = threading.RLock()


def _file() -> Path:
    return Path(app_config.app_data_dir) / FILE_NAME


def _read() -> dict[str, Any]:
    try:
        data = json.loads(_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write(data: dict[str, Any]) -> None:
    path = _file()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    handle = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(handle, "w", encoding="utf-8") as stream:
        json.dump(data, stream, ensure_ascii=False, indent=1)
    os.replace(temporary, path)


def load(key: str, default: Any = None) -> Any:
    with _lock:
        return _read().get(key, default)


def save(key: str, value: Any) -> None:
    with _lock:
        data = _read()
        if value in (None, "", [], {}):
            data.pop(key, None)
        else:
            data[key] = value
        _write(data)


def enabled() -> bool:
    return bool(app_config.mcp_enabled)


def token() -> str:
    """The token agents send, made when first asked for."""
    with _lock:
        value = str(load("token", "") or "")
        return value or renew_token()


def renew_token() -> str:
    """A new token; every agent set up with the old one is refused from now on."""
    with _lock:
        value = TOKEN_PREFIX + secrets.token_urlsafe(32)
        save("token", value)
        return value


def token_valid(candidate: str) -> bool:
    known = str(load("token", "") or "")
    return bool(known and candidate) and hmac.compare_digest(known.encode(), candidate.encode())


def github_token() -> str:
    return str(load("github_token", "") or "")


def set_github_token(value: str) -> None:
    save("github_token", str(value or "").strip())


def secrets_in_use() -> list[str]:
    """Values a log or report must never show."""
    data = _read() if _file().is_file() else {}
    return [str(data[key]) for key in ("token", "github_token") if data.get(key)]


def client_command(url: str, value: str) -> str:
    """Adds the server to Claude Code; other clients take the same address and header."""
    return f'claude mcp add --transport http iwaratool {url} --header "Authorization: Bearer {value}"'


def client_config(url: str, value: str) -> str:
    """The ``mcpServers`` entry most clients read."""
    return json.dumps({"mcpServers": {"iwaratool": {
        "type": "http", "url": url, "headers": {"Authorization": f"Bearer {value}"}}}}, indent=2)
