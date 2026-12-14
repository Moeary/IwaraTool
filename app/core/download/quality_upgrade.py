"""Download a recorded video again at a higher quality and replace the old file in place (issue #41).

Retries after network trouble sometimes ended with the lowest quality.  An
upgrade task always asks for the source quality, downloads only when the site
offers something better than the recorded file, writes to ``<old file>_temp``
and swaps it over the old file when complete; the record keeps its path and
gets the new quality.  When nothing better is offered the old file stays.
"""

from __future__ import annotations

import json
import os
import uuid
from typing import Any

from ...i18n import tr
from ...signal_bus import signal_bus
from ..models import DownloadTask, TaskStatus
from ..rules import default_rule_payload
from .. import site as sites
from ..media_sources import is_foreign, source_for
from .locations import record_is_remote, remote_mode_enabled

BEST_QUALITY = "Source"
_RANKS = {"source": 3, "1080": 3, "720": 2, "540": 2, "480": 1, "360": 1, "preview": 0}
_FINISHED = {TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED}


def quality_rank(quality: str) -> int:
    """Higher is better; ``-1`` for an unknown or missing quality."""
    return _RANKS.get(str(quality or "").strip().lower(), -1)


def can_upgrade(quality: str) -> bool:
    """A recorded quality below the source one (unknown qualities are not offered in bulk)."""
    rank = quality_rank(quality)
    return 0 <= rank < _RANKS["source"]


def upgrade_rule_payload() -> dict[str, Any]:
    """The old file's cover, NFO and name stay; only the video and its record change."""
    payload = default_rule_payload()
    payload.update(download_thumbnail=False, collect_nfo_info=False, record_to_history=True)
    return payload


class QualityUpgradeMixin:
    def upgradable_ids(self, video_ids: list[str] | None = None) -> list[str]:
        """Records below the source quality whose file is on this machine."""
        if video_ids is None:
            records = self.history.list_records()
        else:
            records = list(self.history.get_records(video_ids).values())
        ids = []
        for record in records:
            source = source_for(record.get("video_id"))
            if source and not (source.enabled() and source.upgradeable):
                continue
            path = str(record.get("file_path", "") or "")
            if (can_upgrade(str(record.get("quality", "") or "")) and not record_is_remote(record)
                    and path and os.path.isfile(path)):
                ids.append(str(record.get("video_id", "") or ""))
        return [video_id for video_id in ids if video_id]

    def upgrade_quality(self, video_ids: list[str], *, force: bool = False) -> dict[str, int]:
        """Queue upgrade tasks; ``force`` also tries records of unknown quality (a single chosen one).

        Returns ``{"queued", "best", "missing", "busy"}``.
        """
        summary = {"queued": 0, "best": 0, "missing": 0, "busy": 0}
        if remote_mode_enabled():
            summary["missing"] = len(video_ids)
            return summary
        records = self.history.get_records(list(video_ids))
        payload_json = json.dumps(upgrade_rule_payload(), ensure_ascii=False, separators=(",", ":"), sort_keys=True)
        added: list[dict[str, Any]] = []
        removed: list[str] = []
        with self._lock:
            for video_id in dict.fromkeys(str(v or "").strip() for v in video_ids):
                source = source_for(video_id)
                if source and not source.upgradeable:
                    summary["best"] += 1
                    continue
                if source and not source.enabled():
                    summary["disabled"] = summary.get("disabled", 0) + 1
                    continue
                record = records.get(video_id)
                path = str((record or {}).get("file_path", "") or "")
                if not record or record_is_remote(record) or not path or not os.path.isfile(path):
                    summary["missing"] += 1
                    continue
                quality = str(record.get("quality", "") or "")
                if not (can_upgrade(quality) or (force and quality_rank(quality) < _RANKS["source"])):
                    summary["best"] += 1
                    continue
                key = video_id.lower()
                existing = self._tasks.get(self._task_id_by_video_id.get(key, ""))
                if existing is not None:
                    if existing.status not in _FINISHED:
                        summary["busy"] += 1
                        continue
                    if self._forget_task_locked(existing.task_id):
                        removed.append(existing.task_id)
                task = DownloadTask(
                    task_id=str(uuid.uuid4()),
                    url=str(record.get("source_url") or "") or sites.video_url(video_id, sites.site_of_item(record)),
                    video_id=video_id,
                    title=str(record.get("title", "") or video_id),
                    author=str(record.get("author", "") or ""),
                    rule_payload_json=payload_json,
                    replace_path=path,
                    replace_quality=quality,
                )
                self._tasks[task.task_id] = task
                self._task_id_by_video_id[key] = task.task_id
                self._queued_meta_ids.append(task.task_id)
                added.append({"task_id": task.task_id, "video_id": video_id, "title": task.title,
                              "author": task.author, "status": TaskStatus.QUEUED_META.value, "priority": 0})
                summary["queued"] += 1
        if removed:
            signal_bus.tasks_removed.emit(removed)
        if added:
            signal_bus.tasks_added.emit(added)
            signal_bus.log_message.emit(tr(
                f"[Quality] {len(added)} video(s) queued to download again at a higher quality",
                f"[画质] 已将 {len(added)} 个视频加入更高画质重新下载",
                f"[画質] {len(added)} 件を高画質で再ダウンロードします",
            ))
            self._schedule_task_persist()
            self._try_activate()
        return summary

    def _upgrade_not_better(self, task: DownloadTask, quality: str) -> bool:
        """An upgrade task whose best offer is no better than the file it would replace."""
        if not task.replace_path:
            return False
        if is_foreign(task.video_id):
            # The site reports actual heights, including 1440/2160. Never trade down.
            return not (quality.isdecimal() and task.replace_quality.isdecimal()
                        and int(quality) > int(task.replace_quality))
        recorded = quality_rank(task.replace_quality)
        if recorded < 0:
            # The old file's quality is unknown, so only the source file is sure not to be worse.
            return quality_rank(quality) < _RANKS["source"]
        return quality_rank(quality) <= recorded
