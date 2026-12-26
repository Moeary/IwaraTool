"""Proxy selection for Hanime1 sessions that must not read ``.netrc``, and pages that are refused.

Every Hanime1 session sets ``trust_env = False`` so that requests never sends
credentials from ``.netrc``. That also drops the system proxy and the
``HTTPS_PROXY`` variables, which the Iwara sessions do use. Read only the
proxy part here, so both sites take the same route out of the machine.
"""
from __future__ import annotations

import urllib.request
from urllib.parse import urlsplit

from ...config import app_config
from ...i18n import tr
from .. import cloudflare, net_errors
from . import HanimeError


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


def _other_address() -> str:
    return tr(" Or use the site's other address (Settings → Hanime1).", "也可以换用另一个站点地址（设置 → Hanime1）。",
              "別のサイトアドレスも選べます（設定 → Hanime1）。")


def unreachable(error: BaseException) -> HanimeError:
    """For a page of the site that did not come (a file comes from other hosts)."""
    return HanimeError(net_errors.unreachable("Hanime1", error, hint=net_errors.network_hint() + _other_address()))


def refusal(response) -> str:
    """Why a page was refused, by Cloudflare or by the site itself; "" when it was not."""
    said = cloudflare.refusal(response, "Hanime1")
    if said or response.status_code != 403:
        return said
    return tr("Hanime1 refused access. Check the site in a browser.", "Hanime1 拒绝了访问，请用浏览器检查原站。",
              "Hanime1 にアクセスが拒否されました。ブラウザーでサイトを確認してください。")


def refuse(response) -> None:
    said = refusal(response)
    if said:
        raise HanimeError(said + _other_address())
