"""Read subscription items and mark them seen / downloaded / restored."""

from __future__ import annotations

import os
from typing import Any

from ...i18n import tr
from ...logging_setup import get_logger
from ...signal_bus import signal_bus
from ..download.task_metadata import _subscription_download_block_from_error
from .. import site as sites
from ..download.locations import record_is_remote, resolve_record_location

logger = get_logger(__name__)


def nas_manager():
    """The NAS's manager when downloads go there (``core/remote``), else None.

    Subscriptions stay in this device's database, but while connected the NAS downloads
    them: what is downloaded or queued is then the NAS's (its records and tasks), and
    this device's own records are not mixed in.  Without a connection nothing of the
    NAS is read.
    """
    from ..remote import connection

    return connection.active()


def nas_download_states(video_ids: list[str]) -> dict[str, dict[str, str]] | None:
    """``{id: {"status", "task"}}`` from the NAS when connected (``{}`` when it does not answer), else None."""
    from ..remote.client import RemoteError

    nas = nas_manager()
    if nas is None:
        return None
    try:
        return nas.download_states(video_ids)
    except RemoteError as exc:
        logger.info("The NAS did not say what it downloaded: %s", exc)
        return {}


def _apply_nas_state(item: dict[str, Any], state: dict[str, str]) -> None:
    status = str(state.get("status", "") or "")
    item["downloaded"] = bool(status)
    item["download_file_path"] = ""  # a path on the NAS: nothing this device can open
    item["download_remote"] = status == "remote"  # the NAS's own aria2 host
    item["download_file_exists"] = status == "downloaded"


class SubscriptionItemsMixin:
    """Read subscription items and mark them seen / downloaded / restored."""

    def get_subscription_items(self, source_id: int | None = None) -> list[dict[str, Any]]:
        items = self.subscriptions.list_items(source_id)
        video_ids = [str(item.get("video_id", "") or "") for item in items]
        nas_states = nas_download_states(video_ids)
        history_records = self.history.get_records(video_ids) if nas_states is None else {}
        with self._lock:
            task_info_by_video_id = {
                task.video_id.lower(): (task.status.value, task.error_msg)
                for task in self._tasks.values()
                if task.video_id
            }
        for item in items:
            video_id = str(item.get("video_id", "") or "")
            history_record = history_records.get(video_id)
            file_path = str(history_record.get("file_path", "") or "") if history_record else ""
            history_thumbnail_path = (
                str(history_record.get("thumbnail_path", "") or "") if history_record else ""
            )
            thumbnail_url = str(item.get("thumbnail_url", "") or "")
            cached_thumbnail_path = self._ensure_subscription_thumbnail_cache(
                video_id,
                thumbnail_url,
                history_thumbnail_path,
            )
            task_status, task_error = task_info_by_video_id.get(video_id.lower(), ("", ""))
            download_state = str(item.get("download_state", "") or "")
            download_reason = str(item.get("download_reason", "") or "")
            if not download_state and task_error:
                inferred_state, inferred_reason = _subscription_download_block_from_error(task_error)
                if inferred_state:
                    download_state = inferred_state
                    download_reason = inferred_reason or task_error
                    self.subscriptions.update_item_download_state(video_id, download_state, download_reason)
            if nas_states is None:
                location = resolve_record_location(history_record)
                item["downloaded"] = bool(history_record)
                item["download_file_path"] = location.local_path or file_path
                # A copy on the aria2 host is "remote", never "on this machine".
                item["download_remote"] = location.is_remote
                item["download_file_exists"] = bool(file_path and os.path.exists(file_path)) and not location.is_remote
            else:
                state = nas_states.get(video_id, {})
                _apply_nas_state(item, state)
                task_status = str(state.get("task", "") or "") or task_status
            item["thumbnail_path"] = cached_thumbnail_path  # always the cache, never the download's own cover
            item["task_status"] = task_status
            item["queued"] = bool(task_status)
            item["download_state"] = download_state
            item["download_reason"] = download_reason
            item["downloadable"] = not item["downloaded"] and not bool(task_status) and not download_state
        return items

    def subscription_cover_path(self, video_id: str, thumbnail_url: str = "") -> str:
        """Local path of a video's cover when it is already on disk, else ``""``.

        One file check per call: the overview resolves only the covers it is
        about to show instead of probing every video of every subscription.
        """

        video_id = str(video_id or "").strip()
        if not video_id:
            return ""
        record = self.history.get_record(video_id)
        history_path = str(record.get("thumbnail_path", "") or "") if record else ""
        cached = self._ensure_subscription_thumbnail_cache(video_id, str(thumbnail_url or ""), history_path)
        if cached:
            return cached
        # Never the cover next to the download itself: that file may be moved away.
        return (self._cached_video_cover(video_id) if not thumbnail_url else "") or (
            self._seed_cover_from_download(video_id, history_path)
        )

    def get_subscription_recent_items(
        self, per_source: int = 8, *, resolve_thumbnails: bool = True,
    ) -> dict[int, list[dict[str, Any]]]:
        """Latest items per source with their local download state (for the overview).

        ``resolve_thumbnails=False`` skips the per-video disk probe for cover
        files (hundreds of stat calls on a large library); callers then resolve
        the visible ones with :meth:`subscription_cover_path`.
        """

        recent = self.subscriptions.list_recent_items(per_source)
        items = [item for rows in recent.values() for item in rows]
        video_ids = [str(item.get("video_id", "") or "") for item in items]
        nas_states = nas_download_states(video_ids)
        history_records = self.history.get_records(video_ids) if nas_states is None else {}
        with self._lock:
            task_status_by_video_id = {
                task.video_id.lower(): task.status.value
                for task in self._tasks.values()
                if task.video_id
            }
        for item in items:
            video_id = str(item.get("video_id", "") or "")
            record = history_records.get(video_id)
            file_path = str(record.get("file_path", "") or "") if record else ""
            history_thumbnail_path = str(record.get("thumbnail_path", "") or "") if record else ""
            cached = (
                self._ensure_subscription_thumbnail_cache(
                    video_id, str(item.get("thumbnail_url", "") or ""), history_thumbnail_path,
                )
                if resolve_thumbnails
                else ""
            )
            item["thumbnail_path"] = cached  # always the cache, never the download's own cover
            item["queued"] = bool(task_status_by_video_id.get(video_id.lower()))
            if nas_states is not None:
                state = nas_states.get(video_id, {})
                _apply_nas_state(item, state)
                item["queued"] = item["queued"] or bool(state.get("task"))
                continue
            item["downloaded"] = bool(record)
            item["download_remote"] = record_is_remote(record)
            item["download_file_exists"] = bool(file_path and os.path.exists(file_path)) and not item["download_remote"]
        return recent

    def mark_subscription_items_seen(self, video_ids: list[str]):
        self.subscriptions.mark_items_seen(video_ids)

    def mark_subscription_items_downloaded(self, video_ids: list[str]) -> int:
        ids = [str(v or "").strip() for v in video_ids if str(v or "").strip()]
        if not ids:
            return 0
        items = self.subscriptions.get_items_by_video_ids(ids)
        known = {str(item.get("video_id", "") or "") for item in items}
        for video_id in ids:
            if video_id not in known:
                items.append({"video_id": video_id, "source_url": sites.video_url(video_id)})
        nas = nas_manager()
        # Connected: the NAS records them, so it does not download them (its library, not this device's).
        marked = int(nas.mark_video_items_downloaded(items) or 0) if nas is not None else self.mark_video_items_downloaded(items)
        if marked:
            self.subscriptions.mark_items_seen(ids)
        return marked

    def restore_subscription_items_downloaded(self, video_ids: list[str]) -> int:
        ids = list(dict.fromkeys(str(v or "").strip() for v in video_ids if str(v or "").strip()))
        nas = nas_manager()
        if nas is not None:  # the moved records are the NAS's, checked against its disk
            return int(nas.restore_subscription_items_downloaded(ids) or 0) if ids else 0
        restored = 0
        for video_id in ids:
            record = self.history.get_record(video_id)
            if not record or record_is_remote(record):  # a NAS copy is not "moved"
                continue
            file_path = str(record.get("file_path", "") or "")
            if file_path and os.path.exists(file_path):
                continue
            self.history.remove(video_id)
            restored += 1
        if restored:
            signal_bus.log_message.emit(
                tr(
                    f"[History] restored {restored} moved subscription videos",
                    f"[历史] 已还原 {restored} 个订阅视频的已移走状态",
                    f"[履歴] 移動済み状態を {restored} 件解除しました",
                )
            )
        return restored

    def mark_video_items_downloaded(self, items: list[dict[str, Any]]) -> int:
        marked = 0
        seen: set[str] = set()
        for item in items:
            video_id = str(item.get("video_id", "") or item.get("id", "") or "").strip()
            if not video_id or video_id.lower() in seen:
                continue
            seen.add(video_id.lower())
            existing = self.history.get_record(video_id, include_raw=True)
            meta = self._history_meta_from_item(item, existing)
            self.history.upsert_downloaded(meta)
            marked += 1
        if marked:
            signal_bus.log_message.emit(
                tr(
                    f"[History] marked {marked} videos as downloaded/moved",
                    f"[历史] 已标记 {marked} 个视频为已下载/已移走",
                    f"[履歴] {marked} 件を保存済み/移動済みとしてマーク",
                )
            )
        return marked

    def mark_subscription_source_seen(self, source_id: int):
        self.subscriptions.mark_source_seen(source_id)
