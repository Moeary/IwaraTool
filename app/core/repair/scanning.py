"""Scan a folder and match each video file to its Iwara video."""

from __future__ import annotations

import os
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Callable

from ...i18n import current_language, pin_language, pinned_language, tr
from ..api.client import IwaraAPI
from ..download.media import video_metadata
from .candidate_index import RepairCandidateIndex
from .matching import parse_manual_video_link, scan_video_files
from .file_identification import RepairFileIdentificationMixin
from .. import site as sites


class RepairScanningMixin(RepairFileIdentificationMixin):
    """Scan a folder and match each video file to its Iwara video."""

    @pin_language
    def scan_repair_folder(
        self,
        folder: str,
        *,
        filename_template: str = "",
        output_root: str = "",
        move_to_output: bool = False,
        max_workers: int = 6,
        preview_options: dict[str, Any] | None = None,
        progress_callback: Callable[[dict[str, Any], int, int], Any] | None = None,
        activity_callback: Callable[[int, int, int], Any] | None = None,
    ) -> list[dict[str, Any]]:
        """Scan a local folder and resolve files to Iwara metadata.

        The scan is read-only. It first uses durable local history/subscription
        metadata and explicit IDs in filenames, then falls back to a bounded
        Iwara title search. Metadata lookups use one API session per worker so
        network-bound files can resolve concurrently without sharing a
        ``cloudscraper`` session. Unmatched or ambiguous files are returned to
        the UI instead of being modified.

        ``preview_options`` (the page's repair options) let the closing target
        preview also plan cover/NFO sidecars, so the UI need not redo it.
        """

        root = os.path.abspath(os.path.expanduser(str(folder or "").strip()))
        if not os.path.isdir(root):
            return []
        files = scan_video_files(root)
        destination_root = os.path.abspath(
            os.path.expanduser(str(output_root or root).strip())
        )
        history_by_path, candidate_index = self._repair_scan_context()

        total = len(files)
        if not total:
            return []

        try:
            worker_count = max(1, min(8, int(max_workers)))
        except (TypeError, ValueError):
            worker_count = 6

        scan_clients: list[IwaraAPI] = []
        scan_one = self._repair_scan_one_factory(
            total,
            activity_callback,
            history_by_path,
            {
                "candidate_index": candidate_index,
                "filename_template": filename_template,
                "output_root": destination_root,
                "move_to_output": move_to_output,
                "api_call": self._repair_scan_api(scan_clients),
            },
        )
        result = self._run_repair_scan(files, scan_one, worker_count, progress_callback, scan_clients)
        result.sort(key=lambda item: str(item.get("path", "") or "").casefold())
        return self.preview_repair_files(
            result,
            options={
                **(preview_options or {}),
                "filename_template": filename_template,
                "output_root": destination_root,
                "move_to_output": move_to_output,
            },
        )

    @pin_language
    def resolve_repair_item(
        self,
        items: list[dict[str, Any]],
        path: str,
        video_id_text: str,
        *,
        options: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        """Re-identify one scanned file by a user-entered Iwara ID or URL.

        Returns the whole list re-planned, since a new target can conflict with
        another item's. Raises ``ValueError`` for input that is not an ID.
        """

        video_id, link_site = parse_manual_video_link(video_id_text)
        if not video_id:
            raise ValueError(tr(
                f"Not an Iwara video ID or URL: {video_id_text}",
                f"不是有效的 Iwara 视频 ID 或链接：{video_id_text}",
                f"Iwara 動画 ID または URL ではありません: {video_id_text}",
            ))
        options = dict(options or {})
        result = [dict(item) for item in items]
        key = self._repair_normalize_path(path)
        index = next(
            (i for i, item in enumerate(result) if self._repair_normalize_path(item.get("path", "")) == key),
            None,
        )
        if index is None:
            return result
        result[index] = self._resolve_repair_one(result[index], path, video_id, link_site, options)
        return self.preview_repair_files(result, options=options)

    def _resolve_repair_one(
        self, previous: dict[str, Any], path: str, video_id: str, link_site: str, options: dict[str, Any],
        *, api_call: Callable[..., Any] | None = None, video_info: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """``previous`` identified as ``video_id`` (its target is not yet checked against the other rows);
        ``video_info``: its details, when they were read already."""

        error = ""
        current_path = self._repair_current_file(previous, path)
        cached = previous.get("cached_meta") if isinstance(previous.get("cached_meta"), dict) else {}
        # The history row the scan found for this file, kept across repeated
        # manual lookups (each rebuilds the item) until a repair unlinks it.
        history_id = str(previous.get("history_video_id", "") or "").strip()
        if not history_id and previous.get("existing_history"):
            history_id = str(cached.get("video_id", "") or "").strip()
        # A history record found by path only describes this file while it
        # still names the same video.
        same_video = history_id.casefold() == video_id.casefold()
        record = cached if previous.get("existing_history") and same_video else None
        move_to_output = bool(options.get("move_to_output", previous.get("move_to_output", False)))
        output_root = str(options.get("output_root", "") or previous.get("output_root", "") or "")
        if move_to_output and not output_root:
            output_root = os.path.dirname(current_path)
        item = self._repair_scan_item(current_path, record, output_root, move_to_output)
        if video_info is None:
            with sites.site_scope(link_site):
                video_info, error = video_metadata(video_id, api_call or self._api_call)
        known = self._local_repair_record(video_id) if not video_info and record is None else None
        resolved = self._fill_repair_item(
            item, current_path, video_id, "manual-id", video_info, error, record, known,
            filename_template=str(options.get("filename_template", "") or ""),
            output_root=output_root,
            move_to_output=move_to_output,
            site_hint=link_site,
        )
        if history_id:
            resolved["history_video_id"] = history_id
        if resolved.get("status") == "ready":
            if history_id and not same_video:
                # The file's history row named another video; repair unlinks it
                # once the corrected row holds the path.
                resolved["replaces_video_id"] = history_id
        else:
            # Keep the cell empty so the same id can be entered again (after a
            # network fault or a new login); the detail names what was tried.
            resolved["video_id"] = ""
            resolved["message"] = f"ID {video_id}: {resolved.get('message', '')}"
            if previous.get("status") == "ambiguous" and previous.get("choices"):
                # A candidate that could not be fetched leaves the others to try.
                resolved["status"] = "ambiguous"
                resolved["choices"] = previous["choices"]
        return resolved

    def _local_repair_record(self, video_id: str) -> dict[str, Any] | None:
        """What this device holds about a video the site does not show: its history row, else a subscription's."""

        return (self.history.get_record(video_id, include_raw=True)
                or next(iter(self.subscriptions.get_items_by_video_ids([video_id])), None))

    @staticmethod
    def _repair_current_file(item: dict[str, Any], fallback: str) -> str:
        """Where a scanned file is now: a repair that moved it but then failed records ``file_path``."""

        original = str(item.get("path", "") or fallback)
        moved = str(item.get("file_path", "") or "")
        # The recorded move wins even if something new appeared at the old path.
        if moved and os.path.isfile(moved):
            return moved
        return original

    def _repair_scan_context(self):
        """``(history record by path, local candidate index)`` for a scan."""

        history_records = self.history.list_records(include_raw=True)
        history_by_path: dict[str, dict[str, Any]] = {}
        for record in history_records:
            if str(record.get("file_path", "") or "").strip():
                # Records come newest first: when two name the same file (an
                # older one left behind), the latest repair or download wins.
                history_by_path.setdefault(self._repair_normalize_path(record.get("file_path", "")), record)
        subscription_items = self.subscriptions.list_items()
        local_candidates = self._repair_local_candidates(history_records, subscription_items)
        return history_by_path, RepairCandidateIndex(local_candidates)

    def _repair_scan_api(self, scan_clients: list[IwaraAPI]):
        """An API caller giving each scan thread its own session (collected in ``scan_clients``)."""

        # The normal manager API is serialized because the shared scraper is
        # also used by downloads and login. Repair scanning is read-only, so it
        # gets short-lived per-thread sessions instead of contending on that
        # lock. Each thread can renew the current account's access through its own client.
        scan_api_state = threading.local()

        def scan_api_call(method_name: str, *args, **kwargs):
            client = getattr(scan_api_state, "client", None)
            if client is None:
                try:
                    client = self.create_worker_api_client()
                    scan_clients.append(client)
                except Exception:
                    # Keep scanning usable in reduced/test environments where
                    # a second scraper cannot be initialized.
                    client = False
                scan_api_state.client = client
            if client is False:
                return self._api_call(method_name, *args, **kwargs)
            return getattr(client, method_name)(*args, **kwargs)

        return scan_api_call

    def _repair_scan_one_factory(self, total: int, activity_callback, history_by_path, scan_kwargs: dict[str, Any]):
        """The per-file scan function, reporting started / finished counts as it goes."""

        activity_lock = threading.Lock()
        started_count = 0
        completed_count = 0
        language = current_language()

        def report_activity(completed: int, active: int):
            self._repair_report_activity(
                activity_callback,
                completed,
                total,
                active,
            )

        def scan_one(path: str) -> dict[str, Any]:
            nonlocal started_count, completed_count
            with activity_lock:
                started_count += 1
                completed = completed_count
                active = started_count - completed_count
            report_activity(completed, active)
            try:
                with pinned_language(language):
                    return self._scan_repair_file(
                        path,
                        record=history_by_path.get(self._repair_normalize_path(path)),
                        **scan_kwargs,
                    )
            finally:
                with activity_lock:
                    completed_count += 1
                    completed = completed_count
                    active = started_count - completed_count
                report_activity(completed, active)

        return scan_one

    def _run_repair_scan(
        self, files: list[str], scan_one, worker_count: int, progress_callback, scan_clients: list[IwaraAPI],
    ) -> list[dict[str, Any]]:
        total = len(files)
        result: list[dict[str, Any]] = []
        executor = ThreadPoolExecutor(
            max_workers=worker_count,
            thread_name_prefix="iwara-repair-scan",
        )
        futures = {
            executor.submit(scan_one, path): path
            for path in files
        }
        interrupted = False
        try:
            for index, future in enumerate(as_completed(futures), start=1):
                path = futures[future]
                try:
                    item = future.result()
                except Exception as exc:
                    item = self._repair_scan_error_item(path, exc)
                result.append(item)
                if not self._repair_report_progress(progress_callback, item, index, total):
                    interrupted = True
                    break
        finally:
            executor.shutdown(wait=True, cancel_futures=interrupted)
            for client in scan_clients:
                try:
                    client.scraper.close()
                except Exception:
                    pass
        return result

    @staticmethod
    def _repair_report_progress(callback, item: dict[str, Any], index: int, total: int) -> bool:
        if callback is None:
            return True
        value = callback(item, index, total)
        return value is not False

    @staticmethod
    def _repair_report_activity(
        callback,
        completed: int,
        total: int,
        active: int,
    ):
        if callback is None:
            return
        try:
            callback(completed, total, active)
        except Exception:
            # Progress feedback must never interrupt a scan worker.
            return

    @staticmethod
    def _repair_scan_error_item(path: str, error: Exception) -> dict[str, Any]:
        return {
            "path": path,
            "original_name": os.path.basename(path),
            "video_id": "",
            "title": "",
            "author": "",
            "published_at": "",
            "target_name": "",
            "target_relative_path": "",
            "target_path": "",
            "status": "failed",
            "source": "",
            "message": tr(
                f"Scan failed: {error}",
                f"扫描失败：{error}",
                f"検索に失敗しました: {error}",
            ),
            "metadata": {},
            "cached_meta": {},
            "existing_history": False,
        }

    @staticmethod
    def _repair_local_candidates(
        history_records: list[dict[str, Any]],
        subscription_items: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        candidates: dict[str, dict[str, Any]] = {}
        for source in (*history_records, *subscription_items):
            video_id = str(source.get("video_id", "") or source.get("id", "") or "").strip()
            if not video_id:
                continue
            key = video_id.casefold()
            candidate = dict(source)
            candidate["video_id"] = video_id
            candidate.setdefault("source_url", sites.video_url(video_id))
            candidates.setdefault(key, candidate)
        return list(candidates.values())
