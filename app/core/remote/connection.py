"""Which IwaraTool server this device hands its downloads to (``nas_backend.json``)."""
from __future__ import annotations

import json
import os
import platform
import threading
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from ...logging_setup import get_logger
from .client import RemoteClient, RemoteManager, normalize_url, pair

logger = get_logger(__name__)

FILE_NAME = "nas_backend.json"


@dataclass(frozen=True)
class Backend:
    url: str
    token: str
    device: str = ""
    version: str = ""
    name: str = ""


_lock = threading.Lock()
_state: dict[str, Any] = {"loaded": False, "backend": None, "manager": None}


def _file() -> Path:
    """``nas_backend.json`` in the data folder; the WebAssembly page keeps it apart (its demo's data is not kept)."""
    from ...paths import app_data_dir

    override = os.environ.get("IWARATOOL_NAS_FILE", "").strip()
    return Path(override) if override else app_data_dir() / FILE_NAME


def device_name() -> str:
    import sys

    if sys.platform == "emscripten":
        return "Browser"
    return (platform.node() or "").split(".")[0] or platform.system() or "IwaraTool"


def _read() -> Backend | None:
    try:
        data = json.loads(_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not data.get("url") or not data.get("token"):
        return None
    return Backend(**{key: str(data.get(key, "") or "") for key in Backend.__dataclass_fields__})


def _write(backend: Backend | None) -> None:
    path = _file()
    if backend is None:
        try:
            os.remove(path)
        except OSError:
            pass
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(asdict(backend), ensure_ascii=False), encoding="utf-8")
    try:
        path.chmod(0o600)  # the token signs this device in to the server
    except OSError:
        pass


def _set(backend: Backend | None) -> None:
    _state["backend"] = backend
    _state["manager"] = RemoteManager(RemoteClient(backend.url, backend.token)) if backend else None
    _state["loaded"] = True


def backend() -> Backend | None:
    with _lock:
        if not _state["loaded"]:
            _set(_read())
        return _state["backend"]


def active() -> RemoteManager | None:
    """The server's manager when downloads go to a NAS, else None."""
    backend()
    return _state["manager"]


def connect(url: str, password: str, device: str = "") -> Backend:
    """Pair with the server and keep it; raises ``RemoteError`` with the reason."""
    url = normalize_url(url)
    device = device or device_name()
    answer = pair(url, password, device)
    found = Backend(url=url, token=str(answer["token"]), device=device,
                    version=str(answer.get("version", "") or ""), name=str(answer.get("name", "") or ""))
    RemoteClient(found.url, found.token).info()  # the token works for calls too
    with _lock:
        _write(found)
        _set(found)
    logger.info("Downloads now go to the IwaraTool server at %s", url)
    return found


def refresh_info() -> Backend | None:
    """Read the server's name and version again (both may change after pairing); the kept backend."""
    current = backend()
    if current is None:
        return None
    answer = RemoteClient(current.url, current.token).info()
    name = str(answer.get("name", "") or "") or current.name
    version = str(answer.get("version", "") or "") or current.version
    if (name, version) == (current.name, current.version):
        return current
    updated = Backend(url=current.url, token=current.token, device=current.device, version=version, name=name)
    with _lock:
        if _state["backend"] != current:  # disconnected or connected elsewhere meanwhile
            return _state["backend"]
        _write(updated)
        _state["backend"] = updated  # same address and token: the manager stays
    return updated


def disconnect() -> None:
    """Back to downloading on this device; the server forgets this device too when it can be reached."""
    manager = active()
    with _lock:
        _write(None)
        _set(None)
    if manager is not None:
        manager.client.unpair()
    logger.info("Downloads stay on this device again")


def media_url(path: str) -> str:
    """The server's address for a file its library listed; '' when not connected or not listed."""
    manager = active()
    return manager.media_url(path) if manager is not None and path else ""
