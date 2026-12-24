"""Downloads for the Flet pages: staging, typed links and task controls.

Every manager call that may block (a pre-check lists an author's videos, a
task control saves the queue) runs with ``asyncio.to_thread``.  The wording
and the rules come from ``presentation``; this module only sequences them and
shows the notices.
"""
from __future__ import annotations

import asyncio
import copy
from collections.abc import Callable
from typing import Any

from ...config import app_config
from ...core import asmr, hanime1
from ...core.download.manager import download_manager
from ...core.download.url_intake import normalized_link
from ...core.models import DownloadTask, TaskStatus
from ...core.remote.client import NotAvailable, RemoteError
from ...core.rules import PAGE_RULE_FOLLOW_DEFAULT, active_rule_id, normalize_rule_payload, page_rule_choice, page_rule_id, rule_store
from ...presentation import preferences, rule_editing
from ...i18n import tr
from ...core.search.resolution import resolve_queue_ids
from ...core.search.limits import configured_resolution_concurrency
from ...logging_setup import get_logger
from ...presentation import rules as rule_text
from ...presentation.downloads import submission
from ...presentation.downloads.staging import checking_text, review_label, stage, staging_notice, video_payload
from ...presentation.search.queueing import clean_ids, no_link_message, queue_label, queue_payloads, queue_selection, resolve_failed_message, skipped_message
from .. import routes
from .notify import notice

logger = get_logger(__name__)


class DownloadService:
    """One per window; pages reach it as ``shell.downloads``."""

    def __init__(self, shell, manager: Any = None):
        self.shell = shell
        self.manager = manager if manager is not None else download_manager
        self.staging_busy = False
        self.remote_rules: dict[str, Any] = {}  # a NAS's rules (core/remote): {"rules": [...], "active": id}

    @property
    def remote(self) -> bool:
        return bool(getattr(self.manager, "remote", False))

    async def load_remote_rules(self) -> None:
        """Read the NAS's rules for the rule pickers (the NAS downloads with its own rules)."""
        manager = self.manager
        self.remote_rules = {}
        if not self.remote:
            return
        try:
            rules = await asyncio.to_thread(manager.rules)
        except Exception as exc:
            logger.warning("Could not read the NAS's rules (%s)", type(exc).__name__)
            return
        if self.manager is manager:
            self.remote_rules = rules
            self.shell.state.download_rules_revision += 1

    def _remote_rule(self, rule_id: str) -> dict[str, Any] | None:
        return next((r for r in self.remote_rules.get("rules") or [] if r.get("id") == rule_id), None)

    def _notice(self, kind: str, title: str, content: str = "", **kwargs) -> None:
        notice(self.shell.page, kind, title, content, **kwargs)

    # ── rules ────────────────────────────────────────────────────────────────

    def rule_choices(self) -> list[tuple[str, str]]:
        if self.remote:
            return rule_text.rule_choices(list(self.remote_rules.get("rules") or []), str(self.remote_rules.get("active", "") or ""))
        return rule_text.rule_choices(rule_store.list_available(), active_rule_id())

    @staticmethod
    def page_choice(scope: str) -> str:
        return page_rule_choice(scope)

    def resolve_rule(self, choice: str) -> str:
        if self.remote:
            if choice and choice != PAGE_RULE_FOLLOW_DEFAULT and self._remote_rule(choice):
                return choice
            return str(self.remote_rules.get("active", "") or "")
        if choice and choice != PAGE_RULE_FOLLOW_DEFAULT and rule_store.find(choice):
            return choice
        return active_rule_id()

    @staticmethod
    def remember_page_rule(scope: str, choice: str) -> None:
        rule_editing.choose_page_rule(scope, choice)

    def page_rule(self, scope: str) -> str:
        if self.remote:
            return self.resolve_rule(page_rule_choice(scope))
        return page_rule_id(scope)

    def rule_payload(self, rule_id: str) -> dict[str, Any]:
        rule = self._remote_rule(rule_id) if self.remote else rule_store.find(rule_id)
        return normalize_rule_payload(rule.get("payload") if rule else None)

    def page_action(self, scope: str, *, compact: bool = False) -> tuple[str, str]:
        rule_id = self.page_rule(scope)
        # Don't claim the NAS will record a file before its rule list arrives.
        known = not self.remote or self._remote_rule(rule_id) is not None
        return submission.download_action(self.rule_payload(rule_id) if known else None, compact=compact,
                                          always_recorded=bool(getattr(self.shell.state, "asmr", False)))

    def preview_subscription_items(self, local_manager: Any, video_ids: list[str], *, rule_id: str, label: str):
        """Subscription videos (listed on this device) as a waiting-list preview: on the NAS when connected."""
        if self.remote:
            return self.manager.preview_videos(local_manager.subscription_videos(video_ids), rule_id=rule_id, label=label)
        return local_manager.preview_subscription_items(video_ids, rule_id=rule_id, label=label)

    # ── staging (the waiting list on the Downloads page) ─────────────────────

    async def _can_submit_hanime(self, manager, keys=()) -> bool:
        """An older NAS interprets unknown links and bare keys as Iwara IDs, and does not know the versions
        of a film (``keys``: what is about to go there)."""
        if not hanime1.enabled():
            self._notice("warning", hanime1.disabled_message())
            return False
        if not getattr(self.shell.state, "hanime", False) and preferences.current_rating() == "general":
            self._notice("warning", tr("Hanime1 is hidden in SFW mode.", "SFW 模式已隐藏 Hanime1。",
                                       "SFW モードでは Hanime1 を表示できません。"))
            return False
        if getattr(manager, "remote", False):
            try:
                info = await asyncio.to_thread(manager.client.info)
            except RemoteError:
                self._notice("warning", tr("Could not check the NAS connection.", "无法检查 NAS 连接。",
                                           "NAS の接続を確認できません。"))
                return False
            if info.get(hanime1.SOURCE) is not True:
                self._notice("warning", tr("Update the NAS and enable Hanime1 there first.",
                                           "请先更新 NAS 端并在该端启用 Hanime1。",
                                           "NAS を更新し、NAS 側でも Hanime1 を有効にしてください。"))
                return False
            if any(map(hanime1.version, keys)) and info.get(hanime1.VERSIONS_SUPPORT) is not True:
                self._notice("warning", tr("Update the NAS first: it only knows the main version of a film.",
                                           "请先更新 NAS 端：该端目前只认识影片的主版本。",
                                           "先に NAS を更新してください。動画のメインバージョンしか扱えません。"))
                return False
        return self.manager is manager

    async def _can_submit_asmr(self, manager) -> bool:
        """A NAS has to know ASMR.one (a newer version with it enabled) to take its files."""
        if not asmr.enabled():
            self._notice("warning", asmr.disabled_message())
            return False
        if getattr(manager, "remote", False):
            try:
                info = await asyncio.to_thread(manager.client.info)
            except RemoteError:
                self._notice("warning", tr("Could not check the NAS connection.", "无法检查 NAS 连接。",
                                           "NAS の接続を確認できません。"))
                return False
            if info.get(asmr.SOURCE) is not True:
                self._notice("warning", tr("Update the NAS and enable ASMR.one there first.",
                                           "请先更新 NAS 端并在该端启用 ASMR.one。",
                                           "NAS を更新し、NAS 側でも ASMR.one を有効にしてください。"))
                return False
        return self.manager is manager

    async def stage_work(self, work, nodes, *, rule_id: str) -> dict[str, Any]:
        """Chosen files of an ASMR.one work as one batch on the waiting list."""
        from ...core.asmr import files as asmr_files

        payloads = asmr_files.payloads(work, nodes)
        if not payloads:
            self._notice("warning", tr("Choose files to download first.", "请先勾选要下载的文件。",
                                       "ダウンロードするファイルを選んでください。"))
            return {"staged": 0}
        manager = self.manager
        if not await self._can_submit_asmr(manager):
            return {"staged": 0}
        rule_id = self.resolve_rule(rule_id) if self.remote else rule_id
        label = f"{work.code} {work.title}".strip()
        return await self.stage_job(lambda: manager.preview_videos(payloads, rule_id=rule_id, label=label))

    async def stage_job(self, job: Callable[[], dict[str, Any]], *, allow_direct: bool = True, busy_text: str = "") -> dict[str, Any]:
        """Pre-check what ``job`` lists and put it on the waiting list; one at a time."""

        if self.staging_busy:
            return {"error": "busy", "staged": 0}
        self.staging_busy = True
        title, default_text = checking_text()
        self._notice("info", title, busy_text or default_text, duration_ms=60_000)
        direct = allow_direct and bool(app_config.direct_download_single)
        try:
            result = await asyncio.to_thread(stage, self.manager, job, direct_single=direct)
        finally:
            self.staging_busy = False
        result_notice = staging_notice(result)
        on_downloads = self.shell.state.destination == routes.DOWNLOADS
        review = result_notice.review and not on_downloads
        self._notice(
            result_notice.kind,
            result_notice.title,
            result_notice.content,
            action=review_label() if review else "",
            on_action=(lambda: self.shell.open(routes.waiting(str(result.get("batch_id") or "")))) if review else None,
            duration_ms=6000 if review else 3500,
        )
        await self.shell.refresh_badges()
        return result

    async def stage_videos(self, videos: list, *, rule_id: str, label: str) -> dict[str, Any]:
        payloads = [video_payload(video) for video in videos]
        if not payloads:
            return {"staged": 0}
        manager = self.manager
        keys = [item["id"] for item in payloads if hanime1.native_id(item["id"])]
        if keys and not await self._can_submit_hanime(manager, keys):
            return {"staged": 0}
        if any(asmr.native_id(item["id"]) for item in payloads) and not await self._can_submit_asmr(manager):
            return {"staged": 0}
        rule_id = self.resolve_rule(rule_id) if self.remote else rule_id
        return await self.stage_job(lambda: manager.preview_videos(payloads, rule_id=rule_id, label=label))

    async def stage_search_selection(self, values: list[dict[str, Any]], *, rule_id: str) -> dict[str, Any]:
        """Selected search results: resolve Oreno3D links when needed, then stage videos and playlists."""

        rule_id = self.resolve_rule(rule_id) if self.remote else rule_id
        selection = queue_selection(values)
        if selection.warning:
            self._notice("warning", selection.warning)
            return {"staged": 0}
        manager = self.manager
        known = selection.known_videos()
        ids, skipped, errors = selection.video_ids(), 0, []
        if selection.needs_resolution:
            try:
                result = await asyncio.to_thread(
                    # Resolved here (the search runs on this device); only the Iwara IDs go to a NAS.
                    resolve_queue_ids, download_manager if self.remote else self.manager, selection.videos, concurrency=configured_resolution_concurrency()
                )
            except Exception:
                logger.exception("Resolving queued search results failed")
                result = None
            if not isinstance(result, dict):
                self._notice("warning", resolve_failed_message())
                return {"staged": 0}
            ids = list(result.get("ids") or [])
            skipped = int(result.get("skipped") or 0)
            errors = [str(error) for error in result.get("errors") or []]
        ids = clean_ids(ids)
        playlists = list(selection.playlist_urls)
        if not ids and not playlists:
            self._notice("warning", no_link_message(errors))
            return {"staged": 0}
        if any(map(hanime1.native_id, ids)) and not await self._can_submit_hanime(manager, ids):
            return {"staged": 0}
        if any(map(asmr.native_id, ids)) and not await self._can_submit_asmr(manager):
            return {"staged": 0}
        if self.manager is not manager:
            return {"staged": 0}
        payloads = queue_payloads(ids, known)
        label = queue_label()
        outcome = await self.stage_job(
            lambda: manager.preview_selection(payloads, playlists, rule_id=rule_id, label=label),
            allow_direct=not playlists,
        )
        if skipped:
            self._notice("warning", skipped_message(skipped))
        if errors:
            self._notice("warning", errors[0])
        return outcome

    async def submit_links(self, text: str, *, rule_id: str) -> bool:
        """Typed or pasted links; True when they were taken (the field can be cleared)."""

        rule_id = self.resolve_rule(rule_id) if self.remote else rule_id
        manager = self.manager
        try:
            urls = list(dict.fromkeys(normalized_link(url) for url in submission.split_submitted_urls(text)))
        except ValueError as exc:
            self._notice("warning", str(exc))
            return False
        if not urls:
            self._notice("warning", submission.no_links_message())
            return False
        if any(map(hanime1.is_site_url, urls)) and not await self._can_submit_hanime(
                manager, map(hanime1.key_from_url, urls)):
            return False
        works = [key for key in map(asmr.key_from_url, urls) if asmr.is_work_key(key)]
        if works:
            # A work stands for its files: they are listed (and checked) on the waiting list first.
            if not await self._can_submit_asmr(manager):
                return False
            urls = [url for url in urls if not asmr.is_work_key(asmr.key_from_url(url))]
            items = [{"id": key, "title": asmr.rj_code(asmr.native_id(key))} for key in works]
            label = " · ".join(item["title"] for item in items[:3]) + (" …" if len(items) > 3 else "")
            result = await self.stage_job(lambda: manager.preview_videos(items, rule_id=rule_id, label=label),
                                          allow_direct=False)
            # Works already on the waiting list are no failure; a real one keeps every link in the field.
            ok = bool(result.get("staged") or result.get("in_list"))
            if not ok or not urls or self.manager is not manager:
                return ok and not urls
        listing = await asyncio.to_thread(submission.needs_listing_preview, manager, urls)
        if self.manager is not manager:
            return False
        if listing:
            url = urls[0]
            result = await self.stage_job(
                lambda: manager.preview_listing(url, rule_id=rule_id),
                allow_direct=False,
                busy_text=submission.listing_busy_text(),
            )
            return bool(result.get("staged") or result.get("direct"))
        mark_only = submission.is_mark_only(self.rule_payload(rule_id))
        await asyncio.to_thread(submission.queue_links, manager, urls, rule_id=rule_id, mark_only=mark_only)
        self._notice("success", submission.submitted_title(), submission.submitted_text(urls, mark_only=mark_only))
        return True

    async def confirm_staged(self, batch_id: str = "") -> dict[str, int]:
        return await asyncio.to_thread(self.manager.confirm_staged, batch_id=batch_id)

    async def discard_staged(self, batch_id: str = "") -> int:
        return await asyncio.to_thread(self.manager.discard_staged, batch_id=batch_id)

    async def staged_tasks(self, batch_id: str) -> list[DownloadTask]:
        """The videos of a waiting batch, with what their check found (``stage_verdict``, ``stage_reason``)."""
        tasks = await asyncio.to_thread(self.manager.get_tasks)
        return [copy.copy(task) for task in tasks if task.status == TaskStatus.STAGED and task.batch_id == batch_id]

    async def confirm_picked(self, batch_id: str, task_ids: list[str]) -> dict[str, int]:
        """Download these videos of a waiting batch, also those its rule stopped; the rest leaves the list."""
        manager = self.manager

        def run() -> dict[str, int]:
            result = manager.confirm_staged(batch_id=batch_id, task_ids=task_ids)
            return {**result, "dropped": manager.discard_staged(batch_id=batch_id)}

        return await asyncio.to_thread(run)

    async def staged_batches(self) -> list[dict[str, Any]]:
        return await asyncio.to_thread(self.manager.staged_batches)

    async def staged_example(self, batch_id: str) -> dict[str, str]:
        return await asyncio.to_thread(self.manager.staged_example, batch_id)

    def staged_rule_name(self, rule_id: str) -> str:
        """Read while rendering: a NAS's rule names come from the rules read when it connected, never a request."""
        if not rule_id:
            return ""
        if self.remote:
            rule = self._remote_rule(rule_id)
            return str((rule or {}).get("name", "") or rule_id)
        return self.manager.staged_rule_name(rule_id)

    async def restage(self, rule_id: str, batch_id: str) -> int:
        return await asyncio.to_thread(self.manager.restage, rule_id, batch_id=batch_id)

    # ── task controls ────────────────────────────────────────────────────────

    async def run(self, method: str, *args, **kwargs):
        """Call a manager task control off the loop (``cancel_task``, ``retry_task``…)."""

        return await asyncio.to_thread(getattr(self.manager, method), *args, **kwargs)

    async def download_anyway(self, task_id: str) -> None:
        """A task that its rule stopped, let through by hand."""
        try:
            await self.run("download_anyway", task_id)
        except NotAvailable:
            self._notice("warning", tr("Update IwaraTool on the NAS first.", "请先更新 NAS 上的 IwaraTool。",
                                       "先に NAS の IwaraTool を更新してください。"))
