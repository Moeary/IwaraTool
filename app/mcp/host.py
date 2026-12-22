"""What the tools reach outside the core: the managers in use and the interface's sign-ins.

Iwara's account belongs to the program.  ASMR.one, Hanime1, Jellyfin and Emby
sign-ins belong to the desktop window (``app/ui/services/agent_accounts.py``
registers itself here); on a server each browser tab has its own, so an agent
has only Iwara there.
"""
from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass
from typing import Any, Protocol


class Accounts(Protocol):
    def describe(self) -> list[dict[str, Any]]: ...

    def sign_in(self, site: str, username: str, password: str) -> dict[str, Any]: ...


_accounts: Accounts | None = None


def set_accounts(value: Accounts | None) -> None:
    global _accounts
    _accounts = value


def accounts() -> Accounts | None:
    return _accounts


def local_manager() -> Any:
    """This device's manager: accounts, subscriptions, search and repair."""
    from ..core.download.manager import download_manager

    return download_manager


def downloads_manager() -> Any:
    """Where downloads and the library are: this device, or the NAS it is connected to."""
    from ..core.remote import connection

    return connection.active() or local_manager()


def on_nas() -> bool:
    return bool(getattr(downloads_manager(), "remote", False))


@dataclass(frozen=True)
class Call:
    when: float
    tool: str
    ok: bool


_recent: deque[Call] = deque(maxlen=20)  # shown in Settings, so the user sees what agents did


def note_call(tool: str, ok: bool) -> None:
    _recent.append(Call(time.time(), tool, ok))


def recent_calls() -> list[Call]:
    return list(_recent)[::-1]
