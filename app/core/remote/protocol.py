"""What a client may ask an IwaraTool server, and how values travel as JSON.

The client calls the server's download manager by method name
(``POST /api/v1/call``).  Only the names below are accepted: the download
queue, the waiting list, the library and its temporary copies — what the
desktop and Android apps hand over to a NAS.  Subscriptions, settings and
browsing stay on each device.
"""
from __future__ import annotations

import dataclasses
from enum import Enum
from pathlib import Path
from typing import Any

API_PREFIX = "/api/v1"
TOKEN_HEADER = "X-IwaraTool-Token"
TOKEN_PARAM = "iwaratool_token"  # pictures and video players cannot send headers

MANAGER_METHODS = frozenset({
    # waiting list
    "preview_videos", "preview_selection", "preview_listing", "stage_preview", "confirm_staged",
    "discard_staged", "staged_batches", "staged_example", "staged_rule_name", "restage", "staged_counts",
    "download_anyway",
    # links
    "listing_kind", "add_url", "add_url_mark_downloaded",
    # tasks
    "get_tasks", "get_task", "cancel_task", "retry_task", "retry_all_failed", "cancel_all_active",
    "restore_all_cancelled", "restore_cancelled_task", "clear_completed", "remove_task", "set_task_priority",
    # library
    "get_history_records", "get_history_tags", "remove_history_records", "rename_history_file",
    "set_videos_watched", "update_history_details", "sync_history_with_download_folder",
    "upgradable_ids", "upgrade_quality", "list_temporary_copies", "delete_temporary_copies",
    # subscriptions (they stay on the device; what they downloaded is the server's)
    "mark_video_items_downloaded", "restore_subscription_items_downloaded",
})
HISTORY_METHODS = frozenset({"get_record", "get_records"})
# Calls that are not manager methods (app/server/api.py answers them).
EXTRA_CALLS = frozenset({"library_snapshot", "rules", "rule_payload", "downloaded_media", "media_link",
                         "import_library", "download_states"})
STATES_LIMIT = 20000  # video IDs in one download_states call (every subscription's items at once)
# Task fields a task list does not need over the network (large API copies).
HEAVY_TASK_FIELDS = ("raw_json", "stage_raw_json")


def encode(value: Any, *, light_tasks: bool = False) -> Any:
    """``value`` as JSON-ready data; dataclasses carry their type name."""
    from ..media_sources import source_for
    from ..models import DownloadTask
    from ..nfo import NfoInfo

    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, DownloadTask):
        data = {f.name: encode(getattr(value, f.name)) for f in dataclasses.fields(value)}
        source = source_for(value.video_id)
        if source and source.transient_links:
            data["download_url"] = ""
            if not source.stable_covers:
                data["thumbnail_url"] = ""
        if light_tasks:
            for name in HEAVY_TASK_FIELDS:
                data[name] = ""
        return {"__type": "DownloadTask", **data}
    if isinstance(value, NfoInfo):
        return {"__type": "NfoInfo", **{f.name: encode(getattr(value, f.name)) for f in dataclasses.fields(value)}}
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {f.name: encode(getattr(value, f.name), light_tasks=light_tasks) for f in dataclasses.fields(value)}
    if isinstance(value, dict):
        return {str(k): encode(v, light_tasks=light_tasks) for k, v in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [encode(v, light_tasks=light_tasks) for v in value]
    return str(value)


def decode(value: Any) -> Any:
    """The inverse of ``encode`` for the types it marks (lists stay lists)."""
    from ..models import DownloadTask, TaskStatus
    from ..nfo import NfoInfo

    if isinstance(value, list):
        return [decode(v) for v in value]
    if not isinstance(value, dict):
        return value
    kind = value.get("__type")
    if kind == "DownloadTask":
        names = {f.name for f in dataclasses.fields(DownloadTask)}
        data = {k: v for k, v in value.items() if k in names}
        try:
            data["status"] = TaskStatus(data.get("status", TaskStatus.QUEUED_META.value))
        except ValueError:
            data["status"] = TaskStatus.QUEUED_META
        return DownloadTask(**data)
    if kind == "NfoInfo":
        names = {f.name for f in dataclasses.fields(NfoInfo)}
        data = {k: (tuple(v) if isinstance(v, list) else v) for k, v in value.items() if k in names}
        return NfoInfo(**data)
    return {k: decode(v) for k, v in value.items()}
