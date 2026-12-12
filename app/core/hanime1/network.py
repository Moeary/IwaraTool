"""Proxy selection for Hanime1 sessions that must not read ``.netrc``.

Every Hanime1 session sets ``trust_env = False`` so that requests never sends
credentials from ``.netrc``. That also drops the system proxy and the
``HTTPS_PROXY`` variables, which the Iwara sessions do use. Read only the
proxy part here, so both sites take the same route out of the machine.
"""
from __future__ import annotations

import urllib.request
from urllib.parse import urlsplit

from ...config import app_config


def system_proxies(url: str) -> dict[str, str]:
    """The system or environment proxy for ``url``, honouring its bypass list."""
    host = urlsplit(url).hostname or ""
    try:
        if host and urllib.request.proxy_bypass(host):
            return {}
        found = urllib.request.getproxies()
    except Exception:  # A broken system proxy setting must not stop a request.
        return {}
    return {scheme: found[scheme] for scheme in ("http", "https") if found.get(scheme)}


def _configured(url: str) -> dict[str, str]:
    return {"http": url, "https": url} if url else {}


def page_proxies(url: str) -> dict[str, str]:
    """Pages, the account and artwork follow the program's API proxy setting."""
    proxy = (app_config.api_proxy_url or "").strip() if app_config.api_proxy_enabled else ""
    return _configured(proxy) or system_proxies(url)


def file_proxies(url: str, chosen: dict | None) -> dict[str, str]:
    """``chosen`` is the download proxy picked by the caller; empty values mean none was set."""
    explicit = {scheme: value for scheme, value in (chosen or {}).items() if value}
    return explicit or system_proxies(url)


def connection_hint() -> str:
    from ...i18n import tr

    return tr("Check your network or proxy settings.", "请检查网络或代理设置。",
              "ネットワークまたはプロキシ設定を確認してください。")
