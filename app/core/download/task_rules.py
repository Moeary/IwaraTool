"""The download rule a task runs under: its snapshot, filters and skipping."""

from __future__ import annotations

import json
import os
import re
import sys
from typing import Any

from ...config import app_config
from ...i18n import tr
from ...signal_bus import signal_bus
from ..models import DownloadTask, TaskStatus
from ..rules import (
    active_rule_id as _default_active_rule_id,
    current_rule_payload,
    normalize_rule_payload,
    rule_store,
)
from ..media_sources import source_for
from ..subscription.automation import matches_rule_metadata

_VIDEO_EXTENSIONS = frozenset({".mp4", ".mkv", ".webm", ".mov", ".m4v"})


def active_rule_id() -> str:
    """Resolve the manager-level hook lazily for test/integration overrides."""

    manager_module = sys.modules.get("app.core.download.manager")
    resolver = getattr(manager_module, "active_rule_id", _default_active_rule_id)
    return str(resolver())


class TaskRulesMixin:
    """The download rule a task runs under: its snapshot, filters and skipping."""

    @staticmethod
    def _normalize_rule_id(rule_id: str | None) -> str:
        return str(rule_id or active_rule_id()).strip() or active_rule_id()

    def _rule_payload_for_id(self, rule_id: str | None = "") -> dict[str, Any]:
        selected_id = str(rule_id or "").strip()
        if selected_id:
            rule = rule_store.find(selected_id)
            if rule:
                return normalize_rule_payload(rule.get("payload"))
        return normalize_rule_payload(current_rule_payload())

    def _task_rule_payload(self, task: DownloadTask) -> dict[str, Any]:
        payload = self._task_rule_snapshot(task)
        source = source_for(task.video_id)
        if source and source.always_recorded and not payload["record_to_history"]:
            # Audio works are kept in their work folders, not as temporary copies: a
            # temporary rule still records them, or they could not be found again.
            payload = {**payload, "record_to_history": True}
        return payload

    def _task_rule_snapshot(self, task: DownloadTask) -> dict[str, Any]:
        raw_snapshot = str(getattr(task, "rule_payload_json", "") or "").strip()
        if raw_snapshot:
            try:
                snapshot = json.loads(raw_snapshot)
            except (TypeError, ValueError, json.JSONDecodeError):
                snapshot = None
            if isinstance(snapshot, dict):
                return normalize_rule_payload(snapshot)
        return self._rule_payload_for_id(task.rule_id)

    def is_temporary_copy(self, task: DownloadTask) -> bool:
        """A finished download its rule kept out of history (a temporary copy).

        It must not block downloading the same video again under another rule.
        """

        return task.status == TaskStatus.COMPLETED and not self._task_rule_payload(task)["record_to_history"]

    def temporary_copy_path(self, video_id: str) -> str:
        """The file of ``video_id``'s finished temporary copy on this machine, or ``""``.

        Such a copy has no history row, so this is how a page finds it to play.
        """

        video_id = str(video_id or "").strip()
        if not video_id:
            return ""
        with self._lock:
            task = self._tasks.get(self._task_id_by_video_id.get(video_id.lower(), ""))
        if task is not None and self.is_temporary_copy(task):
            path = str(task.file_path or "")
            if path and os.path.isfile(path):
                return path
        # Finished tasks are not kept across restarts: look in the temporary folders by id.
        return self._find_in_temporary_folders(video_id)

    def _temporary_folders(self) -> list[str]:
        root = app_config.download_dir
        if not root or not os.path.isdir(root):
            return []
        base = os.path.abspath(root)
        # The folder set is normcased for comparing (lower case on Windows): rebuild each under
        # the real root so the path handed to the player keeps its case.
        return sorted(os.path.join(base, os.path.relpath(folder, os.path.normcase(base)))
                      for folder in self._temporary_output_dirs(root))

    def list_temporary_copies(self) -> list[dict[str, Any]]:
        """Every video file in the temporary rules' folders, newest first.

        ``{"path", "name", "title", "video_id", "size", "mtime"}``; the id and title come
        from the ``{title}_{id}`` file name the temporary rule writes (``""`` when unknown).
        """

        copies: list[dict[str, Any]] = []
        recorded = self._recorded_paths()  # a library file moved into (or saved to) the same folder is no copy
        for folder in self._temporary_folders():
            if not os.path.isdir(folder):
                continue
            for dirpath, _dirnames, filenames in os.walk(folder):
                for name in filenames:
                    stem, ext = os.path.splitext(name)
                    if ext.lower() not in _VIDEO_EXTENSIONS or name.endswith("_temp" + ext):
                        continue
                    full = os.path.join(dirpath, name)
                    if os.path.normcase(os.path.realpath(full)) in recorded:
                        continue
                    try:
                        info = os.stat(full)
                    except OSError:
                        continue
                    title, video_id = stem, ""
                    head, sep, tail = stem.rpartition("_")
                    if sep and re.fullmatch(r"[A-Za-z0-9-]{6,}", tail):
                        title, video_id = head.strip() or stem, tail
                    copies.append({"path": full, "name": name, "title": title, "video_id": video_id,
                                   "size": int(info.st_size), "mtime": float(info.st_mtime)})
        copies.sort(key=lambda copy: copy["mtime"], reverse=True)
        return copies

    def delete_temporary_copies(self, paths) -> tuple[int, list[str]]:
        """Delete files inside the temporary folders only; ``(deleted, errors)``."""

        roots = self._temporary_folders()
        folders = [os.path.normcase(os.path.abspath(folder)) for folder in roots]
        # A linked folder inside a temporary folder must not lead the deletion elsewhere: the file's
        # real folder has to be inside a temporary folder's real path too (a paired client sends paths).
        real_folders = [os.path.normcase(os.path.realpath(folder)) for folder in roots]
        recorded = self._recorded_paths()
        deleted, errors, ids = 0, [], []
        for path in map(str, paths):
            full = os.path.normcase(os.path.abspath(path))
            real_parent = os.path.normcase(os.path.realpath(os.path.dirname(os.path.abspath(path))))
            if not any(full.startswith(folder + os.sep) for folder in folders) \
                    or not any(real_parent == folder or real_parent.startswith(folder + os.sep) for folder in real_folders) \
                    or full in recorded or os.path.normcase(os.path.realpath(path)) in recorded:
                errors.append(f"{path}: not a temporary copy")
                continue
            try:
                os.remove(path)
            except FileNotFoundError:
                pass
            except OSError as exc:
                errors.append(f"{path}: {exc}")
                continue
            deleted += 1
            ids.append(os.path.splitext(os.path.basename(path))[0].rpartition("_")[2])
        if ids:
            self._release_temporary_copies(ids)  # the finished task pointed at the deleted file
        return deleted, errors

    def _recorded_paths(self) -> set[str]:
        """Library files; failing to read them stops a listing or deletion rather than risk one."""
        return self.history.recorded_file_paths()

    def _find_in_temporary_folders(self, video_id: str) -> str:
        wanted = video_id.lower()
        folders = self._temporary_folders()
        for folder in folders:
            if not os.path.isdir(folder):
                continue
            for dirpath, _dirnames, filenames in os.walk(folder):
                for name in filenames:
                    stem, ext = os.path.splitext(name)
                    if ext.lower() != ".mp4":
                        continue
                    if wanted in (token.lower() for token in re.findall(r"[A-Za-z0-9_-]{8,}", stem)) or \
                            stem.lower().endswith("_" + wanted):
                        full = os.path.join(dirpath, name)
                        if os.path.getsize(full) > 0:
                            return full
        return ""

    def _release_temporary_copies(self, video_ids) -> list[str]:
        """Forget finished temporary tasks of these videos; returns the removed task ids."""

        removed: list[str] = []
        with self._lock:
            for video_id in video_ids:
                task = self._tasks.get(self._task_id_by_video_id.get(str(video_id or "").strip().lower(), ""))
                if task is not None and self.is_temporary_copy(task) and self._forget_task_locked(task.task_id):
                    removed.append(task.task_id)
        if removed:
            signal_bus.tasks_removed.emit(removed)
            self._schedule_task_persist()
        return removed

    def _passes_filters(
        self,
        title: str,
        likes: int,
        views: int,
        published_at: str,
        tags: list[Any],
        payload: dict[str, Any] | None = None,
    ) -> tuple[bool, str]:
        return matches_rule_metadata(
            title=title,
            likes=likes,
            views=views,
            published_at=published_at,
            tags=tags,
            payload=payload or current_rule_payload(),
        )

    def _skip_task(self, task_id: str, reason: str):
        if self._is_cancel_requested(task_id):
            self._cancel_task_terminal(
                task_id,
                tr("Cancelled by user", "用户已中断", "ユーザーが中断しました"),
            )
            return
        with self._lock:
            task = self._tasks.get(task_id)
            if task:
                task.status = TaskStatus.SKIPPED
                task.error_msg = reason
                self._mark_terminal_locked(task)
        signal_bus.log_message.emit(
            tr(
                f"[Filtered] {task_id} -> {reason}",
                f"[筛选跳过] {task_id} → {reason}",
                f"[フィルター] {task_id} -> {reason}",
            )
        )
        signal_bus.task_status_changed.emit(task_id, TaskStatus.SKIPPED.value)
        self._prune_terminal_tasks()
        self._schedule_task_persist()
        self._try_activate()
