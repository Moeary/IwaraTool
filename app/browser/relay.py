"""Iwara requests of the WebAssembly page go through the connected NAS's ``/relay``.

The Iwara API and image host answer cross-origin requests only from
``https://www.iwara.tv``, and a page on another site cannot reach a server
on the visitor's own network either (mixed content, private network access)
— unless that server has an HTTPS address and lets this site in.  So the
page works with real data only through the user's own IwaraTool server
(``core/remote``): ``<server>/relay/<host>/<path>?<query>`` forwards to
``https://<host>/<path>?<query>``, signed in with the device's token
(``X-IwaraTool-Token``, or ``?iwaratool_token=`` for pictures).  Without a
server the page shows the demo (``demo.py``).
"""
from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlencode, urlsplit

from ..core.remote.protocol import TOKEN_HEADER, TOKEN_PARAM

KEY_HEADER = TOKEN_HEADER
KEY_PARAM = TOKEN_PARAM
RELAYED_SUFFIXES = (".iwara.tv", ".iwara.ai", "oreno3d.com")
RELAY_PATH = "/relay"


@dataclass(frozen=True)
class RelayConfig:
    url: str = ""
    key: str = ""

    @property
    def configured(self) -> bool:
        return bool(self.url)


def current() -> RelayConfig:
    """The connected server's relay, or none (the demo)."""
    from ..core.remote import connection

    backend = connection.backend()
    return RelayConfig(backend.url + RELAY_PATH, backend.token) if backend else RelayConfig()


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
    """A picture address the page can load itself (the token in the query)."""
    config = config or current()
    if not url or not url.startswith(("http://", "https://")):
        return url
    relayed = rewrite(url, config)
    if relayed == url or not config.key:
        return relayed
    return relayed + ("&" if "?" in relayed else "?") + urlencode({KEY_PARAM: config.key})
