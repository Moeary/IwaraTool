"""Bring this device's library to the NAS it hands downloads to.

The files travel by hand (copied into the NAS's download folder); this
brings their records — titles, authors, tags, dates, "watched" — so the
NAS's library shows them and does not download them again.

The device sends its records in batches (``send``, the ``import_library``
call); the NAS (``merge``) finds each video's file in its download folder,
by the video ID in the file name or else by the same file name, and adds
the record pointing at it.  A record whose file is not on the NAS is left
out; a video the NAS already has keeps its record and only takes the
"watched" date.
"""
from __future__ import annotations

import os
import re
import secrets
import threading
import time
from collections.abc import Callable
from typing import Any

from ...logging_setup import get_logger

logger = get_logger(__name__)

BATCH = 50
VIDEO_EXTENSIONS = (".mp4", ".mkv", ".webm", ".mov", ".m4v")
THUMBNAIL_EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp")
IMPORT_PAUSE_SECONDS = 600.0  # one import's batches share its folder scan while they keep coming

# The current import's view of the download folder, shared by its batches (``merge``); each
# import (``send``) has its own ID, so importing again after copying more files scans afresh.
_scan_lock = threading.Lock()
_scan: list[dict[str, Any]] = [{"id": "", "root": "", "at": 0.0, "by_id": None, "by_name": None}]


def local_records(history) -> list[dict[str, Any]]:
    """Every record of this device's library, with its tags and saved API copy."""
    return history.list_records(include_raw=True)


def send(manager, records: list[dict[str, Any]], progress: Callable[[int, int], None] | None = None) -> dict[str, int]:
    """Hand ``records`` to the NAS behind ``manager`` (a ``RemoteManager``); the summed counts of ``merge``."""
    total = {"added": 0, "already": 0, "missing": 0}
    import_id = secrets.token_hex(8)
    for start in range(0, len(records), BATCH):
        answer = manager.client.call("import_library", records[start:start + BATCH], import_id) or {}
        for key in total:
            total[key] += int(answer.get(key, 0) or 0)
        if progress is not None:
            progress(min(start + BATCH, len(records)), len(records))
    return total


def _file_name(record: dict[str, Any]) -> str:
    path = str(record.get("file_path", "") or "") or str(record.get("remote_path", "") or "")
    return re.split(r"[\\/]", path)[-1].strip().lower()


def _files_by_name(root: str, skipped: set[str]) -> dict[str, str]:
    """Video files by lower-case name; a name found in more than one folder maps to "" (which one is
    meant cannot be told, so neither is guessed)."""
    found: dict[str, str] = {}
    for dirpath, dirnames, filenames in os.walk(root):
        if skipped:
            dirnames[:] = [d for d in dirnames
                           if os.path.normcase(os.path.abspath(os.path.join(dirpath, d))) not in skipped]
        for name in filenames:
            if name.lower().endswith(VIDEO_EXTENSIONS):
                key = name.lower()
                found[key] = "" if key in found else os.path.join(dirpath, name)
    return found


def _thumbnail(path: str) -> str:
    stem = os.path.splitext(path)[0]
    return next((stem + ext for ext in THUMBNAIL_EXTENSIONS if os.path.isfile(stem + ext)), "")


def merge(manager, records: list[dict[str, Any]], import_id: str = "") -> dict[str, int]:
    """On the NAS: add the records whose files are in the download folder (see the module docstring).

    ``{"added", "already", "missing"}``: records added, videos already in the
    library, records whose file is not here.
    """
    from ...config import app_config

    rows = [r for r in records or [] if isinstance(r, dict) and str(r.get("video_id", "") or "").strip()]
    if not rows:
        return {"added": 0, "already": 0, "missing": 0}
    root = os.path.abspath(str(app_config.download_dir or ""))
    existing = manager.history.get_records([str(r["video_id"]).strip() for r in rows])
    with _scan_lock:
        now = time.monotonic()
        scan = _scan[0]
        if not import_id or scan["id"] != import_id or scan["root"] != root or now - scan["at"] > IMPORT_PAUSE_SECONDS:
            # A new import: files copied a moment ago count.  Its later batches reuse this scan.
            with manager._existing_file_index_lock:
                manager._existing_file_index_built_at = 0
            scan = _scan[0] = {"id": import_id, "root": root, "at": now,
                               "by_id": manager._get_existing_file_index(), "by_name": None}
        scan["at"] = now
        by_id = scan["by_id"]
        by_name: dict[str, str] | None = scan["by_name"]
    already, missing = 0, 0
    to_import: list[dict[str, Any]] = []
    for record in rows:
        video_id = str(record["video_id"]).strip()
        if video_id in existing:
            already += 1
            if record.get("watched_at"):
                to_import.append(record)  # the history keeps the NAS's row and takes only the date
            continue
        path = by_id.get(video_id.lower(), "")
        if not path:
            name = _file_name(record)
            if name:
                if by_name is None:
                    by_name = _files_by_name(root, manager._temporary_output_dirs(root)) if os.path.isdir(root) else {}
                    with _scan_lock:
                        scan["by_name"] = by_name  # this import's scan (a newer import has its own)
                path = by_name.get(name, "")
        if not path or not os.path.isfile(path):
            missing += 1
            continue
        to_import.append({**record, "video_id": video_id, "file_path": os.path.abspath(path),
                          "thumbnail_path": _thumbnail(path), "storage": "local", "remote_path": ""})
    added = manager.history.import_records(to_import) if to_import else 0
    logger.info("Library import: %d added, %d already here, %d without a file", added, already, missing)
    return {"added": added, "already": already, "missing": missing}
