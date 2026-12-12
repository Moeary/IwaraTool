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
from .. import providers, site as sites
from ..media_identity import normalize_record, record_site
from ..nfo import file_video_keys

logger = get_logger(__name__)

BATCH = 50
VIDEO_EXTENSIONS = (".mp4", ".mkv", ".webm", ".mov", ".m4v")
THUMBNAIL_EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp")
IMPORT_PAUSE_SECONDS = 600.0  # one import's batches share its folder scan while they keep coming

# The current import's view of the download folder, shared by its batches (``merge``); each
# import (``send``) has its own ID, so importing again after copying more files scans afresh.
_merge_lock = threading.Lock()
_scan: list[dict[str, Any]] = [{"id": "", "root": "", "at": 0.0, "by_id": None, "by_name": None}]


def local_records(history) -> list[dict[str, Any]]:
    """Every record of this device's library, with its tags and saved API copy."""
    return history.list_records(include_raw=True)


def supported_sites(manager, requested) -> set[str]:
    """Older servers import Iwara records. Each additional site needs explicit support at both ends."""
    wanted = set(requested)
    supported = wanted.intersection(sites.SITES)
    optional = {key for key in wanted - supported if key in providers.BROWSE_SITES
                and providers.BROWSE_SITES[key].enabled()}
    if optional:
        advertised = manager.client.info().get("library_sources")
        if isinstance(advertised, (list, tuple)):
            supported.update(key for key in optional if key in advertised)
    return supported


def send(manager, records: list[dict[str, Any]], progress: Callable[[int, int], None] | None = None) -> dict[str, int]:
    """Hand ``records`` to the NAS behind ``manager`` (a ``RemoteManager``); the summed counts of ``merge``."""
    total = {"added": 0, "already": 0, "missing": 0}
    supported = supported_sites(manager, (record_site(row) for row in records))
    import_id = secrets.token_hex(8)
    for start in range(0, len(records), BATCH):
        batch = []
        for row in records[start:start + BATCH]:
            record = normalize_record(row)
            if not record:
                total["conflicts"] = total.get("conflicts", 0) + 1
            elif record["source_site"] not in supported:
                total["unsupported"] = total.get("unsupported", 0) + 1
            else:
                # Only the basename is needed to locate the NAS copy. Keep private device paths here.
                batch.append({**record, "file_path": _file_name(record), "remote_path": "", "thumbnail_path": ""})
        if batch:
            answer = manager.client.call("import_library", batch, import_id) or {}
            for key in ("added", "already", "missing", "conflicts", "unsupported"):
                if answer.get(key):
                    total[key] = total.get(key, 0) + int(answer[key])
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
    # Two paired devices must not both claim a path between the lookup and the commit.
    with _merge_lock:
        return _merge(manager, records, import_id)


def _merge(manager, records: list[dict[str, Any]], import_id: str) -> dict[str, int]:
    from ...config import app_config

    totals = {"added": 0, "already": 0, "missing": 0}
    rows = []
    for raw in records or []:
        if not isinstance(raw, dict) or not raw.get("video_id"):
            continue
        record = normalize_record(raw)
        if not record:
            totals["conflicts"] = totals.get("conflicts", 0) + 1
        elif not providers.BROWSE_SITES[record["source_site"]].enabled():
            totals["unsupported"] = totals.get("unsupported", 0) + 1
        else:
            rows.append(record)
    if not rows:
        return totals
    root = os.path.abspath(str(app_config.download_dir or ""))
    existing = manager.history.get_records([str(r["video_id"]).strip() for r in rows])
    now = time.monotonic()
    scan = _scan[0]
    if not import_id or scan["id"] != import_id or scan["root"] != root or now - scan["at"] > IMPORT_PAUSE_SECONDS:
        # A new import: files copied a moment ago count. Its later batches reuse this scan.
        with manager._existing_file_index_lock:
            manager._existing_file_index_built_at = 0
        scan = _scan[0] = {"id": import_id, "root": root, "at": now,
                           "by_id": manager._get_existing_file_index(), "by_name": None,
                           "claimed": manager.history.recorded_file_paths()}
    scan["at"] = now
    by_id = scan["by_id"]
    by_name: dict[str, str] | None = scan["by_name"]
    root_real = os.path.normcase(os.path.realpath(root))
    claimed: set[str] = set()
    already, missing = 0, 0
    to_import: list[dict[str, Any]] = []
    for record in rows:
        video_id = str(record["video_id"]).strip()
        if video_id in existing:
            if record_site(existing[video_id]) != record["source_site"]:
                totals["conflicts"] = totals.get("conflicts", 0) + 1
                continue
            already += 1
            if record.get("watched_at"):
                to_import.append(record)  # the history keeps the NAS's row and takes only the date
            continue
        path = by_id.get(video_id.lower())
        if path == "":
            totals["conflicts"] = totals.get("conflicts", 0) + 1
            continue
        if path is None:
            name = _file_name(record)
            if name:
                if by_name is None:
                    by_name = _files_by_name(root, manager._temporary_output_dirs(root)) if os.path.isdir(root) else {}
                    scan["by_name"] = by_name
                path = by_name.get(name, "")
        if not path or not os.path.isfile(path) or not os.path.getsize(path):
            missing += 1
            continue
        # A bare basename cannot prove a Hanime1 ID. Never give a marked file to an Iwara row,
        # even when the incoming record has the same name, or reuse a file already in the library.
        real = os.path.normcase(os.path.realpath(path))
        if (real in claimed or real in scan["claimed"]
                or not real.startswith(root_real.rstrip(os.sep) + os.sep)):
            totals["conflicts"] = totals.get("conflicts", 0) + 1
            continue
        keys = file_video_keys(path)
        if os.path.islink(path):
            keys.update(file_video_keys(os.path.realpath(path)))
        if (keys or providers.BROWSE_SITES[record["source_site"]].media_keys) and keys != {video_id}:
            totals["conflicts"] = totals.get("conflicts", 0) + 1
            continue
        claimed.add(real)
        existing[video_id] = record
        to_import.append({**record, "video_id": video_id, "file_path": os.path.abspath(path),
                          "thumbnail_path": _thumbnail(path), "storage": "local", "remote_path": ""})
    added = manager.history.import_records(to_import) if to_import else 0
    scan["claimed"].update(claimed)
    logger.info("Library import: %d added, %d already here, %d without a file", added, already, missing)
    totals.update(added=added, already=already, missing=missing)
    return totals
