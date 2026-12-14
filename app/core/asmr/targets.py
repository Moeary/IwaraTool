"""Where a work's files may be fetched from: public HTTPS hosts only.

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


# Proxy tools such as Clash answer every name with an address from this range ("fake-ip")
# and connect to the real host themselves; it is never a machine on the local network.
_FAKE_IP = (ipaddress.ip_network("198.18.0.0/15"), ipaddress.ip_network("fdfe:dcba:9876::/64"))


def _global(address: str, *, resolved: bool = False) -> bool:
    try:
        ip = ipaddress.ip_address(address.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if resolved and any(ip in network for network in _FAKE_IP if ip.version == network.version):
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
        # Not resolvable here: only a proxy, which resolves it on its own side, could reach it.
        return proxied
    verdict = bool(addresses) and all(_global(str(address), resolved=True) for address in addresses)
    with _lock:
        if len(_cache) > 256:
            _cache.clear()
        _cache[host] = (now, verdict)
    return verdict


def allowed(url: str, *, proxied: bool = False) -> bool:
    """An HTTPS address on a public host (``proxied``: a proxy connects, so a name this machine
    cannot resolve is let through to it)."""
    try:
        parts = urlsplit(str(url or ""))
    except ValueError:
        return False
    return parts.scheme == "https" and bool(parts.hostname) and public_host(parts.hostname or "", proxied=proxied)


def peer_public(response) -> bool:
    """Whether the connection ``response`` came over ends at a public address: the name was checked
    before connecting, but it may resolve differently when the connection is made."""
    try:
        sock = response.raw.connection.sock
        address = sock.getpeername()[0] if sock is not None else ""
    except (AttributeError, OSError, IndexError, TypeError):
        return False
    return bool(address) and _global(str(address), resolved=True)
