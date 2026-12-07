"""The apps paired with this server (``paired_devices.json``), each with a token of its own.

Pairing (``POST /api/v1/pair``) adds a device and signs a token naming it;
the token works only while the device is listed here, so one device can be
removed in Settings → Downloads without touching the others.  Changing the
password still signs every device out: the file remembers which password
its devices paired with and starts empty under another one.
"""
from __future__ import annotations

import json
import secrets
import threading
import time
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from ..logging_setup import get_logger

logger = get_logger(__name__)

FILE_NAME = "paired_devices.json"
SEEN_SAVE_INTERVAL = 300  # seconds between writes of a device's "last seen"


@dataclass(frozen=True)
class Device:
    id: str
    name: str
    paired_at: float
    last_seen: float = 0.0
    address: str = ""


class Devices:
    def __init__(self, path: Path, key: str = ""):
        self._path = Path(path)
        self._key = key  # identifies the password the devices paired with
        self._lock = threading.Lock()
        self._devices: dict[str, Device] = {}
        self._saved_seen: dict[str, float] = {}
        self._unsaved = False  # a change (a removal) the file does not hold yet: written again on flush
        self._load()

    def _load(self) -> None:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(data, dict) or str(data.get("key", "")) != self._key:
            if data:
                logger.info("The password changed: every paired device has to pair again")
            return
        for item in data.get("devices") or []:
            try:
                device = Device(id=str(item["id"]), name=str(item.get("name", "") or ""),
                                paired_at=float(item.get("paired_at") or 0), last_seen=float(item.get("last_seen") or 0),
                                address=str(item.get("address", "") or ""))
            except (KeyError, TypeError, ValueError):
                continue
            if device.id:
                self._devices[device.id] = device
                self._saved_seen[device.id] = device.last_seen

    def _save(self) -> bool:
        data = {"key": self._key, "devices": [asdict(d) for d in self._devices.values()]}
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self._path.with_name(self._path.name + ".tmp")
            temporary.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
            try:
                temporary.chmod(0o600)
            except OSError:
                pass
            temporary.replace(self._path)
        except OSError:
            logger.exception("Could not save the paired devices")
            self._unsaved = True
            return False
        self._saved_seen = {d.id: d.last_seen for d in self._devices.values()}
        self._unsaved = False
        return True

    def add(self, name: str, address: str = "", now: float | None = None) -> Device:
        now = now or time.time()
        with self._lock:
            device = Device(id=secrets.token_hex(8), name=(name or "").strip()[:80], paired_at=now,
                            last_seen=now, address=address)
            self._devices[device.id] = device
            self._save()
        return device

    def known(self, device_id: str) -> bool:
        with self._lock:
            return device_id in self._devices

    def seen(self, device_id: str, address: str = "", now: float | None = None) -> bool:
        """Note a request from the device; False when it is not (or no longer) paired."""
        now = now or time.time()
        with self._lock:
            device = self._devices.get(device_id)
            if device is None:
                return False
            self._devices[device_id] = replace(device, last_seen=now, address=address or device.address)
            if now - self._saved_seen.get(device_id, 0.0) >= SEEN_SAVE_INTERVAL:
                self._save()
            return True

    def remove(self, device_id: str) -> bool:
        """Sign the device out.  Its token stops working at once; ``OSError`` when the list could not be
        written (it would come back after a restart), which the next change or ``flush`` tries again."""
        with self._lock:
            if self._devices.pop(device_id, None) is None:
                return False
            if not self._save():
                raise OSError("The paired devices could not be saved; the device may come back after a restart")
        return True

    def list(self) -> list[Device]:
        """Every paired device, the most recently seen first."""
        with self._lock:
            return sorted(self._devices.values(), key=lambda d: (d.last_seen, d.paired_at), reverse=True)

    def flush(self) -> None:
        with self._lock:
            if self._unsaved or any(d.last_seen != self._saved_seen.get(d.id) for d in self._devices.values()):
                self._save()


_current: list[Devices | None] = [None]


def use(devices: Devices | None) -> None:
    """The server's list (``app.build``); the settings page reads it from here."""
    _current[0] = devices


def current() -> Devices | None:
    return _current[0]
