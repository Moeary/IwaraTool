"""Server mode settings: command line first, then ``IWARATOOL_WEB_*`` variables.

=============================  =========================================
``--host`` / ``IWARATOOL_WEB_HOST``          address to listen on (``127.0.0.1``; ``0.0.0.0`` in Docker)
``--port`` / ``IWARATOOL_WEB_PORT``          port (``8550``)
``IWARATOOL_WEB_PASSWORD``                   access password
``IWARATOOL_WEB_PASSWORD_FILE``              … or a file holding it (Docker secrets)
``IWARATOOL_WEB_NO_AUTH=1``                  no password even off loopback (behind your own sign-in proxy)
``IWARATOOL_WEB_ROOTS``                      extra server folders the folder picker may open (``:``/``;`` separated)
``IWARATOOL_WEB_NAME``                       the name paired apps show for this server (default the host
                                             name; ``IwaraTool-<container ID>`` in a container)
``IWARATOOL_WEB_ALLOWED_ORIGINS``            other sites whose pages may use ``/api``, ``/media`` and ``/relay``
                                             with a paired token (comma separated; ``*`` for any; default the
                                             WebAssembly demo page, ``https://moeary.github.io``)
=============================  =========================================
"""
from __future__ import annotations

import argparse
import ipaddress
import os
import platform
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8550
DEFAULT_ORIGINS = ("https://moeary.github.io",)  # where the WebAssembly demo page is published


def _flag(name: str, default: bool = False, environ=os.environ) -> bool:
    value = environ.get(name, "").strip().lower()
    if not value:
        return default
    return value in ("1", "true", "yes", "on")


NAME_LIMIT = 60
_CONTAINER_MARKERS = ("/.dockerenv", "/run/.containerenv")  # Docker, Podman


def _in_container() -> bool:
    return any(os.path.exists(marker) for marker in _CONTAINER_MARKERS)


def server_name(environ=os.environ, *, host: str | None = None, container: bool | None = None) -> str:
    """The name paired apps show: ``IWARATOOL_WEB_NAME``, else the host name.

    A container's host name is its ID (``15b712bd2567``) unless the compose file sets one, so
    there it reads ``IwaraTool-15b712bd2567``.
    """
    name = " ".join(environ.get("IWARATOOL_WEB_NAME", "").split())[:NAME_LIMIT]
    if name:
        return name
    host = (platform.node() if host is None else host) or ""
    host = host.split(".")[0]
    if not host:
        return "IwaraTool"
    if _in_container() if container is None else container:
        return f"IwaraTool-{host}"
    return host


def is_loopback(host: str) -> bool:
    if host in ("localhost", ""):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


@dataclass(frozen=True)
class ServerSettings:
    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT
    password: str = field(default="", repr=False)
    no_auth: bool = False
    roots: tuple[Path, ...] = ()
    allowed_origins: tuple[str, ...] = DEFAULT_ORIGINS

    @property
    def auth_required(self) -> bool:
        return bool(self.password)

    def problem(self) -> str:
        """Why the server must not start with these settings, '' when it may."""
        if not self.password and not self.no_auth and not is_loopback(self.host):
            return ("Refusing to listen on %s without a password: the interface holds your Iwara account. "
                    "Set IWARATOOL_WEB_PASSWORD (or IWARATOOL_WEB_NO_AUTH=1 behind a proxy that signs users in)."
                    % self.host)
        return ""


def _password(environ) -> str:
    direct = environ.get("IWARATOOL_WEB_PASSWORD", "")
    if direct:
        return direct
    file = environ.get("IWARATOOL_WEB_PASSWORD_FILE", "").strip()
    if file:
        return Path(file).expanduser().read_text(encoding="utf-8").strip()
    return ""


def _paths(text: str) -> tuple[Path, ...]:
    parts = [p for chunk in text.split(os.pathsep) for p in chunk.split(";")]
    return tuple(Path(p.strip()).expanduser() for p in parts if p.strip())


def parse(argv: list[str], environ=os.environ) -> ServerSettings:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--host", default=environ.get("IWARATOOL_WEB_HOST", "") or DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=int(environ.get("IWARATOOL_WEB_PORT", "") or DEFAULT_PORT))
    args, _unknown = parser.parse_known_args(argv)
    raw_origins = environ.get("IWARATOOL_WEB_ALLOWED_ORIGINS")
    origins = (DEFAULT_ORIGINS if raw_origins is None
               else tuple(o.strip().rstrip("/") for o in raw_origins.split(",") if o.strip()))
    return ServerSettings(
        host=args.host,
        port=args.port,
        password=_password(environ),
        no_auth=_flag("IWARATOOL_WEB_NO_AUTH", environ=environ),
        roots=_paths(environ.get("IWARATOOL_WEB_ROOTS", "")),
        allowed_origins=origins,
    )
