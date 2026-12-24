"""Where a work's files may be fetched from: public HTTPS hosts only, and the self-hosted
Kikoeru server the user chose (wherever it is).

Mirrors hand out media addresses on CDNs that change, so the host itself is not
fixed; but an address (or a redirect) that points at this machine or the local
network is refused, since a NAS fetches these for its users.
"""
from __future__ import annotations

import ipaddress
import socket
import threading
import time
from urllib.parse import urlsplit

_CACHE_SECONDS = 300
_cache: dict[str, tuple[float, bool]] = {}
_lock = threading.Lock()
_LOCAL_SUFFIXES = (".localhost", ".local", ".internal", ".lan", ".home.arpa", ".intranet")


# Addresses a name may get that are not public, yet never a machine on the local network either:
_ELSEWHERE = (
    # Proxy tools such as Clash answer every name from here ("fake-ip") and connect to the real host themselves.
    ipaddress.ip_network("198.18.0.0/15"), ipaddress.ip_network("fdfe:dcba:9876::/64"),
    # Teredo, a tunnel over the internet: networks that answer names falsely hand these out beside other
    # hosts' addresses.  A proxy asks for the name itself, so the site is still reached.
    ipaddress.ip_network("2001::/32"),
)


def _global(address: str, *, resolved: bool = False) -> bool:
    try:
        ip = ipaddress.ip_address(address.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if resolved and any(ip in network for network in _ELSEWHERE if ip.version == network.version):
        return True
    return ip.is_global and not ip.is_multicast


def public_host(host: str, *, proxied: bool = False) -> bool:
    """False for loopback, private, link-local and other non-public hosts."""
    host = str(host or "").strip().strip("[]").lower().rstrip(".")
    if not host or host == "localhost" or host.endswith(_LOCAL_SUFFIXES) or "." not in host and ":" not in host:
        return False
    try:
        ipaddress.ip_address(host.split("%", 1)[0])
    except ValueError:
        pass
    else:
        return _global(host)
    now = time.monotonic()
    with _lock:
        cached = _cache.get(host)
    if cached and now - cached[0] < _CACHE_SECONDS:
        return cached[1]
    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)}
    except (OSError, UnicodeError):
        # Not resolvable here: where a proxy would connect cannot be known, so it is refused too.
        return False
    verdict = bool(addresses) and all(_global(str(address), resolved=True) for address in addresses)
    with _lock:
        if len(_cache) > 256:
            _cache.clear()
        _cache[host] = (now, verdict)
    return verdict


def allowed(url: str, *, proxied: bool = False, server: str | None = None) -> bool:
    """An HTTPS address on a public host, as this machine resolves it (``proxied`` is kept for
    callers; a name that does not resolve here is refused either way), or the self-hosted server
    (``server``: the one a request started with, else the one in use)."""
    from . import on_custom_server

    if on_custom_server(url, server):
        return True
    try:
        parts = urlsplit(str(url or ""))
    except ValueError:
        return False
    return parts.scheme == "https" and bool(parts.hostname) and public_host(parts.hostname or "", proxied=proxied)



def public_only_adapter():
    """A ``requests`` adapter whose direct HTTPS connections must reach a public address: checked
    on the connected socket, before anything is sent, so a name that resolves differently by
    then (or a redirect's next hop) cannot reach the local network.  Proxied requests connect to
    the proxy, which resolves the name itself; they are left alone."""
    from requests.adapters import HTTPAdapter
    from urllib3.connection import HTTPSConnection
    from urllib3.connectionpool import HTTPSConnectionPool
    from urllib3.exceptions import NewConnectionError

    class PublicConnection(HTTPSConnection):
        def _new_conn(self):
            sock = super()._new_conn()
            try:
                address = str(sock.getpeername()[0])
            except (OSError, IndexError, TypeError):
                address = ""
            if not address or not _global(address, resolved=True):
                sock.close()
                raise NewConnectionError(self, f"Refused a connection to a non-public address ({address or '?'})")
            return sock

    class PublicPool(HTTPSConnectionPool):
        ConnectionCls = PublicConnection

    class PublicOnlyAdapter(HTTPAdapter):
        def init_poolmanager(self, *args, **kwargs):
            super().init_poolmanager(*args, **kwargs)
            self.poolmanager.pool_classes_by_scheme = {**self.poolmanager.pool_classes_by_scheme, "https": PublicPool}

    return PublicOnlyAdapter()
