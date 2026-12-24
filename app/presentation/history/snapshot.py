"""One read of the library: records, their file states, tags and NFO details.

Runs where the files are: on this device, or on the IwaraTool server when
downloads go to a NAS (``core/remote``), which then sends the result as is.
"""
from __future__ import annotations

from typing import Any

from ...core.folder_listing import FolderListing
from ...core.nfo import NfoInfo, nfo_for_video
from ...logging_setup import get_logger
from . import asmr_works
from . import library as lib

logger = get_logger(__name__)

Snapshot = tuple[list[dict[str, Any]], dict[str, tuple], dict[str, tuple[str, ...]], dict[str, NfoInfo]]


def read(manager: Any) -> Snapshot:
    """``(records, states, tags, infos)``; blocking (database and every file).

    The files are checked from one listing per folder, not one by one: thousands
    of videos on a hard disk were thousands of seeks on every read.
    """
    records = manager.get_history_records()
    listing = FolderListing()
    # The library shows an ASMR.one work as one row.
    asmr_works.annotate(records, listing.isfile, lambda keys: _kept_details(manager, keys))
    states = {str(r.get("video_id", "") or ""): lib.compute_record_state(r, listing.isfile) for r in records}
    try:
        saved = manager.get_history_tags()
    except Exception:
        logger.exception("Reading the saved tags failed")
        saved = {}
    infos: dict[str, NfoInfo] = {}
    for record in records:
        video_id = str(record.get("video_id", "") or "")
        path = str(record.get("file_path", "") or "")
        if path and states.get(video_id, ("", ""))[1] == "ok":
            info = nfo_for_video(path, listing)
            if info is not None:
                infos[video_id] = info
    tags = {video_id: merged for video_id in set(saved) | set(infos)
            if (merged := lib.merge_tags(infos[video_id].tags if video_id in infos else (), saved.get(video_id, ())))}
    return records, states, tags, infos


def _kept_details(manager: Any, keys: list[str]) -> dict[str, str]:
    """The ``raw_json`` of some records (the list leaves it out: it is large)."""
    try:
        found = manager.history.get_records(keys, include_raw=True)
    except Exception:
        logger.exception("Reading the details of %d records failed", len(keys))
        return {}
    return {key: str(record.get("raw_json") or "") for key, record in found.items()}


def read_from(manager: Any) -> Snapshot:
    """The snapshot from ``manager``: a server's (``library_snapshot``) or read here."""
    remote = getattr(manager, "library_snapshot", None)
    return remote() if callable(remote) else read(manager)
