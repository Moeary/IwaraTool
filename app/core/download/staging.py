"""Videos waiting on the download workbench for the user to confirm them.

Every way of adding downloads puts the videos in the task list as STAGED,
already pre-checked: ready to download, skipped (already here, or stopped by
the rule) or not downloadable (private and similar).  Nothing is fetched
until the user confirms a batch, or the videos picked from it; the rule can be
changed before that and the batch is re-checked at once, offline.
"""

from __future__ import annotations

import json
import os
import random
import uuid
from typing import Any

from ...config import app_config
from ...i18n import tr
from ...signal_bus import signal_bus
from ..models import DownloadTask, TaskStatus
from ..rules import rule_store
from .listing_preview import HAVE_FILE, HAVE_HISTORY, HAVE_QUEUED, HAVE_REMOTE
from .locations import remote_mode_enabled
from .. import site as sites
from ..media_sources import disabled_reason, source_for
from ..search.normalize import normalize_video


STAGE_READY = "ready"
STAGE_SKIP = "skip"  # stopped by the rule, or downloaded before and moved away: picking it lets it through
STAGE_HERE = "here"  # its file is here, or its task in the list: nothing to download
STAGE_UNAVAILABLE = "unavailable"
STAGE_PICKED = "picked"  # let through by hand: the rule's filters no longer apply to this task
_TO_DOWNLOAD = (STAGE_READY, STAGE_PICKED)


def _here_already(item: dict[str, Any]) -> str:
    """Where a pre-checked video already is, '' when it is nowhere."""

    have, detail = str(item.get("have", "") or ""), str(item.get("have_detail", "") or "")
    if have == HAVE_FILE:
        return tr(f"Already downloaded: {detail}", f"已有文件：{detail}", f"保存済み: {detail}")
    if have == HAVE_REMOTE:
        return tr(f"Already on the NAS: {detail}", f"已下载到远端：{detail}", f"リモートに保存済み: {detail}")
    if have == HAVE_QUEUED:
        return tr("Already in the task list", "已在任务列表中", "タスク一覧にあります")
    if have == HAVE_HISTORY:
        return tr(
            f"Downloaded before ({detail}); the file has moved",
            f"之前下载过（{detail}），文件已移走",
            f"以前に保存（{detail}）。ファイルは移動済み",
        )
    return ""


def _again(have: str) -> bool:
    """Picked, it downloads once more: the queue only leaves out a file that is where downloads go now."""

    if have == HAVE_QUEUED:
        return False
    return have == HAVE_HISTORY or not app_config.skip_existing_files or have == HAVE_REMOTE and not remote_mode_enabled()


def stage_verdict(item: dict[str, Any]) -> tuple[str, str]:
    """``(STAGE_*, reason)`` for one pre-checked video."""

    here = _here_already(item)
    if item.get("unavailable"):  # and downloaded before that, maybe: the reason says both (#56)
        return STAGE_UNAVAILABLE, " · ".join(filter(None, (str(item["unavailable"]), here)))
    if here:
        return STAGE_SKIP if _again(str(item["have"])) else STAGE_HERE, here
    reason = str(item.get("match_reason", "") or "")
    if item.get("matches") is False:
        return STAGE_SKIP, tr(f"Stopped by the rule: {reason}", f"被规则拦住：{reason}", f"ルールで除外: {reason}")
    return STAGE_READY, reason  # a None match is checked again when it downloads


def _apply_item(task: DownloadTask, item: dict[str, Any], *, batch_id: str, label: str, rule_id: str):
    verdict, reason = stage_verdict(item)
    task.title = str(item.get("title", "") or task.title or task.video_id)
    task.author = str(item.get("author", "") or task.author)
    task.username = str(item.get("username", "") or task.username)
    task.published_at = str(item.get("published_at", "") or task.published_at)
    task.likes = int(item.get("likes", 0) or 0)
    task.views = int(item.get("views", 0) or 0)
    task.rule_id = rule_id
    task.batch_id = batch_id
    task.batch_label = label
    task.stage_verdict = verdict
    task.stage_reason = reason
    task.stage_path = str(item.get("relative_path", "") or "")
    task.stage_raw_json = json.dumps(item.get("raw") or {"id": task.video_id}, ensure_ascii=False)
    if not task.thumbnail_url:  # the row's cover before it resolves
        source, raw = source_for(task.video_id), item.get("raw")
        video = None if source else normalize_video(raw)
        task.thumbnail_url = source.preview_cover(raw) if source else video.thumbnail_url if video else ""


class StagingMixin:
    """Videos waiting on the download workbench for the user to confirm them."""

    # ── adding ───────────────────────────────────────────────────────────────

    def stage_preview(self, preview: dict[str, Any], *, direct_single: bool = False) -> dict[str, Any]:
        """Put a pre-checked preview on the workbench as one batch.

        With ``direct_single`` a lone downloadable video skips the wait and is
        queued (or marked, under a mark-only rule) straight away.
        """

        if preview.get("error"):
            return {"error": str(preview["error"]), "staged": 0}
        items = list(preview.get("items") or [])
        disabled = disabled_reason(item.get("video_id") for item in items)
        if disabled:
            return {"error": disabled, "staged": 0}
        rule_id = str(preview.get("rule_id", "") or "")
        label = str(preview.get("label", "") or "") or tr("Videos", "作品", "動画")
        if direct_single and len(items) == 1 and stage_verdict(items[0])[0] == STAGE_READY:
            return self._download_now(items[0], preview, label)
        batch_id = uuid.uuid4().hex[:12]
        self._release_temporary_copies(item.get("video_id", "") for item in items)
        added, updated, in_list = self._stage_items(items, batch_id=batch_id, label=label, rule_id=rule_id)
        if added:
            signal_bus.tasks_added.emit(added)
        for task_id in updated:
            signal_bus.task_status_changed.emit(task_id, TaskStatus.STAGED.value)
        if added or updated:
            self._schedule_task_persist()
            signal_bus.staging_changed.emit()
        counts = self.staged_counts(batch_id)
        return {"batch_id": batch_id, "label": label, "staged": len(added) + len(updated), "in_list": in_list, **counts}

    def _download_now(self, item: dict[str, Any], preview: dict[str, Any], label: str) -> dict[str, Any]:
        if preview.get("mark_only"):
            marked = self.mark_video_items_downloaded([item.get("raw") or {"id": item["video_id"]}])
            return {"direct": True, "marked": marked, "queued": 0, "staged": 0}
        queued = self.enqueue_video_ids([str(item["video_id"])], source_label=label, rule_id=str(preview.get("rule_id") or ""))
        return {"direct": True, "queued": queued, "marked": 0, "staged": 0}

    def _stage_items(self, items, *, batch_id: str, label: str, rule_id: str):
        """Create or refresh STAGED tasks; returns ``(added infos, updated ids, already in the list)``."""

        added: list[dict[str, Any]] = []
        updated: list[str] = []
        in_list = 0
        with self._lock:
            for item in items:
                video_id = str(item.get("video_id", "") or "").strip()
                if not video_id:
                    continue
                key = video_id.lower()
                existing = self._tasks.get(self._task_id_by_video_id.get(key, ""))
                if existing is not None and existing.status != TaskStatus.STAGED:
                    in_list += 1  # queued, running or finished already: leave it be
                    continue
                if existing is not None:
                    _apply_item(existing, item, batch_id=batch_id, label=label, rule_id=rule_id)
                    updated.append(existing.task_id)
                    continue
                task = DownloadTask(
                    task_id=str(uuid.uuid4()),
                    url=str(item.get("source_url") or "") or sites.video_url(video_id, sites.site_of_item(item.get("raw") or item)),
                    video_id=video_id,
                    status=TaskStatus.STAGED,
                )
                _apply_item(task, item, batch_id=batch_id, label=label, rule_id=rule_id)
                self._tasks[task.task_id] = task
                self._task_id_by_video_id[key] = task.task_id
                added.append({
                    "task_id": task.task_id, "video_id": video_id, "title": task.title,
                    "author": task.author, "status": TaskStatus.STAGED.value, "priority": 0,
                })
        return added, updated, in_list

    # ── reading ──────────────────────────────────────────────────────────────

    def _staged_locked(self, batch_id: str = "", task_ids=None) -> list[DownloadTask]:
        wanted = set(task_ids) if task_ids is not None else None
        return [
            task for task in self._tasks.values()
            if task.status == TaskStatus.STAGED
            and (not batch_id or task.batch_id == batch_id)
            and (wanted is None or task.task_id in wanted)
        ]

    def staged_counts(self, batch_id: str = "") -> dict[str, int]:
        with self._lock:
            tasks = self._staged_locked(batch_id)
        return {
            "total": len(tasks),
            "ready": sum(1 for t in tasks if t.stage_verdict in _TO_DOWNLOAD),
            "skip": sum(1 for t in tasks if t.stage_verdict in (STAGE_SKIP, STAGE_HERE)),
            "unavailable": sum(1 for t in tasks if t.stage_verdict == STAGE_UNAVAILABLE),
        }

    def staged_batches(self) -> list[dict[str, Any]]:
        """Batches in the order they arrived, each with its rule and counts."""

        with self._lock:
            tasks = self._staged_locked()
        batches: dict[str, dict[str, Any]] = {}
        for task in tasks:
            batch = batches.setdefault(task.batch_id, {
                "batch_id": task.batch_id, "label": task.batch_label, "rule_id": task.rule_id,
                "total": 0, "ready": 0, "skip": 0, "unavailable": 0,
            })
            batch["total"] += 1
            batch["ready" if task.stage_verdict in _TO_DOWNLOAD else
                  "unavailable" if task.stage_verdict == STAGE_UNAVAILABLE else "skip"] += 1
        return list(batches.values())

    def staged_example(self, batch_id: str = "") -> dict[str, str]:
        """A random video that would download: its title and where it would be saved."""

        with self._lock:
            ready = [t for t in self._staged_locked(batch_id) if t.stage_verdict == STAGE_READY and t.stage_path]
        if not ready:
            return {}
        task = random.choice(ready)
        return {"title": task.title or task.video_id, "relative_path": task.stage_path}

    # ── changing ─────────────────────────────────────────────────────────────

    def restage(self, rule_id: str, *, batch_id: str = "") -> int:
        """Re-check staged videos under ``rule_id`` (no network); returns how many."""

        with self._lock:
            tasks = self._staged_locked(batch_id)
        if not tasks:
            return 0
        payload = self._rule_payload_for_id(rule_id)
        videos = []
        for task in tasks:
            try:
                raw = json.loads(task.stage_raw_json or "{}")
            except ValueError:
                raw = {}
            videos.append(raw if isinstance(raw, dict) and raw.get("id") else {"id": task.video_id, "title": task.title})
        items = {str(item["video_id"]).lower(): item for item in self._preview_items(videos, payload)}
        rule_id = self._normalize_rule_id(rule_id)
        with self._lock:
            for task in tasks:
                item = items.get(task.video_id.lower())
                if item is not None and task.status == TaskStatus.STAGED:
                    _apply_item(task, item, batch_id=task.batch_id, label=task.batch_label, rule_id=rule_id)
        for task in tasks:
            signal_bus.task_status_changed.emit(task.task_id, TaskStatus.STAGED.value)
        self._schedule_task_persist()
        signal_bus.staging_changed.emit()
        return len(tasks)

    def download_anyway(self, task_id: str) -> bool:
        """Queue a task that its rule stopped after all: the rule's filters no longer apply to it."""

        with self._lock:
            task = self._tasks.get(task_id)
            if task is None or task.status != TaskStatus.SKIPPED or self._task_worker_alive_locked(task_id):
                return False
            task.stage_verdict = STAGE_PICKED
            self._restore_cancelled_task_locked(task)
        signal_bus.task_status_changed.emit(task_id, TaskStatus.QUEUED_META.value)
        self._schedule_task_persist()
        self._try_activate()
        return True

    def confirm_staged(self, *, batch_id: str = "", task_ids: list[str] | None = None) -> dict[str, int]:
        """Queue the ready videos (or mark them, under a mark-only rule).

        Confirming a whole batch (or everything) also clears its skipped and
        unavailable rows; confirming picked rows (``task_ids``) lets the
        skipped ones among them through and leaves the rest waiting.
        """

        with self._lock:
            scope = self._staged_locked(batch_id, task_ids)
            for task in scope if task_ids is not None else ():
                if task.stage_verdict == STAGE_SKIP:
                    task.stage_verdict = STAGE_PICKED
            ready = [t for t in scope if t.stage_verdict in _TO_DOWNLOAD]
        result = {"queued": 0, "marked": 0, "dropped": 0}
        by_rule: dict[str, list[DownloadTask]] = {}
        for task in ready:
            by_rule.setdefault(task.rule_id, []).append(task)
        for rule_id, tasks in by_rule.items():
            payload = self._rule_payload_for_id(rule_id)
            if payload.get("mark_submitted_as_downloaded") or not payload.get("download_video_file", True):
                result["marked"] += self._mark_staged(tasks)
                continue
            result["queued"] += self.enqueue_video_ids(
                [t.video_id for t in tasks], source_label=tasks[0].batch_label, rule_id=rule_id,
            )
        if task_ids is None:
            result["dropped"] = self.discard_staged(batch_id=batch_id)
        signal_bus.staging_changed.emit()
        return result

    def _mark_staged(self, tasks: list[DownloadTask]) -> int:
        """A mark-only rule: record them (cover / NFO / history as the rule says) in the background."""

        ids = [t.video_id for t in tasks]
        self.discard_staged(task_ids=[t.task_id for t in tasks])
        self._parse_executor.submit(self._process_subscription_items_metadata_only, ids, rule_id=tasks[0].rule_id)
        return len(ids)

    def discard_staged(self, *, batch_id: str = "", task_ids: list[str] | None = None) -> int:
        """Drop videos still waiting for confirmation; returns how many."""

        with self._lock:
            removed = [t.task_id for t in self._staged_locked(batch_id, task_ids) if self._forget_task_locked(t.task_id)]
        if removed:
            signal_bus.tasks_removed.emit(removed)
            self._schedule_task_persist()
            signal_bus.staging_changed.emit()
        return len(removed)

    def migrate_pending_stacks(self) -> int:
        """Batches put off with the old confirmation dialog become waiting batches (once)."""

        path = os.path.join(app_config.app_data_dir, "pending_downloads.json")
        if not os.path.isfile(path):
            return 0
        try:
            with open(path, "r", encoding="utf-8") as fh:
                stacks = json.load(fh)
        except (OSError, ValueError):
            stacks = []
        staged = 0
        for stack in stacks if isinstance(stacks, list) else []:
            items = [item for item in (stack.get("items") or []) if isinstance(item, dict) and item.get("checked")]
            raws = [item.get("raw") or {"id": item.get("video_id", "")} for item in items]
            if raws:
                preview = self.preview_videos(raws, rule_id=str(stack.get("rule_id", "") or ""), label=str(stack.get("label", "") or ""))
                staged += int(self.stage_preview(preview).get("staged", 0) or 0)
        try:
            os.replace(path, path + ".migrated")  # kept for reference, never read again
        except OSError:
            pass
        return staged

    def staged_rule_name(self, rule_id: str) -> str:
        rule = rule_store.find(self._normalize_rule_id(rule_id)) or {}
        return str(rule.get("name", "") or rule_id)
