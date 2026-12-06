"""Where the WebAssembly page sends its Iwara requests.

A relay forwards ``<relay>/<host>/<path>?<query>`` to ``https://<host>/<path>?<query>``
and answers with CORS headers for this page.  Its key travels as
``X-Relay-Key`` (API calls) or ``?relay_key=`` (pictures, which cannot carry
headers).  The Docker server (``/relay``, ``IWARATOOL_WEB_RELAY_KEY``) and
``scripts/relay/cloudflare-worker.js`` (a Cloudflare Worker) speak this protocol.

The choice is kept in ``relay.json`` in the data folder (IndexedDB).
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote, urlencode, urlsplit

KEY_HEADER = "X-Relay-Key"
KEY_PARAM = "relay_key"
RELAYED_SUFFIXES = (".iwara.tv", ".iwara.ai", "oreno3d.com")
FILE_NAME = "relay.json"


@dataclass(frozen=True)
class RelayConfig:
    url: str = ""
    key: str = ""

    @property
    def configured(self) -> bool:
        return bool(self.url)


_current: dict[str, RelayConfig] = {"config": RelayConfig()}


def _file() -> Path:
    from ..paths import app_data_dir

    return app_data_dir() / FILE_NAME


def normalize_url(url: str) -> str:
    url = (url or "").strip().rstrip("/")
    if url and "://" not in url:
        url = "https://" + url
    return url


def load() -> RelayConfig:
    try:
        data = json.loads(_file().read_text(encoding="utf-8"))
        config = RelayConfig(normalize_url(str(data.get("url", ""))), str(data.get("key", "")))
    except (OSError, ValueError, AttributeError):
        config = RelayConfig()
    _current["config"] = config
    return config


def save(config: RelayConfig) -> None:
    path = _file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"url": config.url, "key": config.key}), encoding="utf-8")
    _current["config"] = config


def clear() -> None:
    try:
        os.remove(_file())
    except OSError:
        pass
    _current["config"] = RelayConfig()


def current() -> RelayConfig:
    return _current["config"]


def relayed_host(host: str | None) -> bool:
    host = (host or "").lower()
    return any(host == suffix.lstrip(".") or host.endswith(suffix) for suffix in RELAYED_SUFFIXES)


def rewrite(url: str, config: RelayConfig | None = None) -> str:
    """``https://host/path?q`` → ``<relay>/host/path?q`` for Iwara hosts; anything else unchanged."""
    config = config or current()
    parts = urlsplit(url)
    if not config.configured or not relayed_host(parts.hostname):
        return url
    path = parts.path or "/"
    return f"{config.url}/{parts.netloc}{path}" + (f"?{parts.query}" if parts.query else "")


def image_url(url: str, config: RelayConfig | None = None) -> str:
    """A picture address the page can load itself (the key in the query)."""
    config = config or current()
    if not url or not url.startswith(("http://", "https://")):
        return url
    relayed = rewrite(url, config)
    if relayed == url or not config.key:
        return relayed
    return relayed + ("&" if "?" in relayed else "?") + urlencode({KEY_PARAM: config.key})


def probe_url(config: RelayConfig) -> str:
    """A small API call that proves the relay works (and reaches Iwara)."""
    return rewrite("https://api.iwara.tv/videos?" + urlencode({"rating": "general", "limit": "1"}), config)


def describe(config: RelayConfig) -> str:
    parts = urlsplit(config.url)
    return parts.netloc + quote(parts.path) if parts.netloc else config.url
