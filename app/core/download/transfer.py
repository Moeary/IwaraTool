"""Transfer a resolved task's file with the built-in downloader (or hand it to aria2)."""

from __future__ import annotations

import os
import threading
import time

from ...config import app_config
from ...i18n import tr
from ...logging_setup import get_logger
from ...signal_bus import signal_bus
from .integrity import (
    BACKEND_NATIVE,
    classify_416,
    partial_file_reusable,
    incomplete_reason,
    read_resume_meta,
    remove_resume_meta,
    parse_content_range,
    resume_offset_mismatch,
    resume_total_mismatch,
    write_resume_meta,
)
from .locations import STORAGE_REMOTE
from .segmented import SegmentedTransferMixin, use_segments
from .speed_format import _fmt_bytes, _fmt_speed


logger = get_logger(__name__)


class TransferMixin(SegmentedTransferMixin):
    """Transfer a resolved task's file with the built-in downloader (or hand it to aria2)."""
    _library_files_lock = threading.RLock()  # the manager sets its own (manager.py)


    def _download_task(self, task_id: str):
        with self._lock:
            self._aria2_jobs.discard(task_id)  # a new attempt; set again if it goes to aria2
        task = self._tasks.get(task_id)
        if not task:
            return
        if self._cancel_if_requested(task_id):
            return
        if task.storage == STORAGE_REMOTE:
            self._download_task_aria2_remote(task_id)
            return

        # Determine save path
        final_path = task.file_path.strip() if task.file_path else ""
        if not final_path:
            fallback_rel = self._build_output_relative_path(
                title=task.title or task.video_id,
                video_id=task.video_id,
                author=task.author,
                username=task.username,
                published_at=task.published_at,
                quality=task.quality,
                likes=task.likes,
                views=task.views,
                comments=task.comments,
                duration=task.duration,
                slug=task.slug,
                rating=task.rating,
                filename_template=self._task_rule_payload(task)["filename_template"],
            )
            final_path = os.path.join(app_config.download_dir, fallback_rel)
        save_dir = os.path.dirname(final_path)
        os.makedirs(save_dir, exist_ok=True)
        temp_path = f"{final_path}_temp"

        with self._lock:
            task.file_path = final_path

        signal_bus.log_message.emit(
            tr(
                f"[Download] \"{task.title}\" [quality:{task.quality}]",
                f"[下载] 《{task.title}》 [画质:{task.quality}]",
                f"[ダウンロード] 「{task.title}」 [画質:{task.quality}]",
            )
        )
        signal_bus.log_message.emit(
            tr(
                f"  Save to: {final_path}",
                f"  保存至: {final_path}",
                f"  保存先: {final_path}",
            )
        )
        signal_bus.log_message.emit(
            tr(
                f"  Temp file: {temp_path}",
                f"  临时文件: {temp_path}",
                f"  一時ファイル: {temp_path}",
            )
        )

        if self._cancel_if_requested(task_id):
            return

        if app_config.aria2_rpc_enabled:
            self._download_task_aria2(
                task_id,
                final_path=final_path,
                temp_path=temp_path,
            )
            return

        signal_bus.log_message.emit(
            tr(
                "  aria2 disabled, using built-in downloader",
                "  aria2 未启用，使用内置下载器",
                "  aria2 無効のため内蔵ダウンローダーを使用",
            )
        )
        self._download_task_native(task_id, final_path=final_path, temp_path=temp_path)

    def _download_task_native(self, task_id: str, final_path: str, temp_path: str, connections: int | None = None):
        task = self._tasks.get(task_id)
        if not task:
            return
        if self._cancel_if_requested(task_id):
            return

        resp = None
        connections = app_config.native_download_connections if connections is None else connections
        try:
            self._touch_task_activity(task_id)
            saved = self._saved_segments(task, temp_path) if connections > 1 else None
            if saved:
                total, segments = saved
                self._download_segmented(task, task_id, temp_path, final_path, total, segments)
                return
            resp, existing_size = self._open_download_response(task, task_id, temp_path)
            self._touch_task_activity(task_id)
            if self._cancel_if_requested(task_id):
                return
            signal_bus.log_message.emit(
                f"  HTTP {resp.status_code}  Content-Length: {resp.headers.get('Content-Length', '?')}"
            )
            if not self._accept_download_response(task_id, resp, existing_size, temp_path, final_path):
                return
            total = int(resp.headers.get("Content-Length", 0) or 0)
            if resp.status_code == 200 and use_segments(total, resp.headers, connections):
                resp.close()  # this stream only told us the size; each segment opens its own
                resp = None
                self._discard_temp_file(temp_path)
                self._download_segmented(task, task_id, temp_path, final_path, total, connections=connections)
                return
            total, existing_size = self._start_progress(task, task_id, resp, existing_size)
            downloaded = self._stream_to_temp(task, task_id, resp, temp_path, existing_size, total)
            if downloaded is None:
                return
            self._finish_native_download(task, task_id, resp, downloaded, total, temp_path, final_path)

        except Exception as exc:
            logger.exception("Native download failed for task %s", task_id)
            signal_bus.log_message.emit(
                tr(
                    f"[Download error] \"{task.title}\" -> {exc}",
                    f"[下载异常] 《{task.title}》 → {exc}",
                    f"[ダウンロードエラー] 「{task.title}」 -> {exc}",
                )
            )
            self._fail_task(task_id, str(exc))
        finally:
            if resp is not None:
                try:
                    resp.close()
                except Exception:
                    pass

    def _open_download_response(self, task, task_id: str, temp_path: str):
        """GET the file, resuming from a partial temp file; returns ``(response, existing_size)``."""

        headers: dict[str, str] = {}
        token = self._current_token()
        if token:
            headers["Authorization"] = f"Bearer {token}"

        # Resume support: only from a partial file this downloader recorded for
        # the same file and quality.
        existing_size = 0
        if os.path.exists(temp_path) and not partial_file_reusable(
            temp_path, self._resume_source(task), BACKEND_NATIVE
        ):
            self._discard_partial_or_raise(temp_path)
        if os.path.exists(temp_path):
            existing_size = os.path.getsize(temp_path)
            if existing_size > 0:
                headers["Range"] = f"bytes={existing_size}-"
                signal_bus.log_message.emit(
                    tr(
                        f"  Resume download: existing {_fmt_bytes(existing_size)}",
                        f"  断点续传: 已有 {_fmt_bytes(existing_size)}",
                        f"  レジューム: 既存 {_fmt_bytes(existing_size)}",
                    )
                )

        resp = self.api.scraper.get(
            task.download_url,
            headers=headers,
            stream=True,
            timeout=60,
            proxies=self._download_request_proxies(),
        )
        return resp, existing_size

    def _discard_partial_or_raise(self, temp_path: str) -> None:
        """Remove a partial file that cannot be continued; raise if it stays."""
        if not self._discard_temp_file(temp_path):
            raise OSError(
                tr(
                    f"Could not remove an unusable partial file: {temp_path}",
                    f"无法删除不可续传的缓存文件：{temp_path}",
                    f"再開できない一時ファイルを削除できません: {temp_path}",
                )
            )
        signal_bus.log_message.emit(
            tr(
                "  Partial file cannot be verified for this file; downloading again",
                "  已有缓存无法确认属于该文件，重新下载",
                "  一時ファイルがこのファイルのものか確認できないため最初から保存します",
            )
        )

    @staticmethod
    def _resume_source(task) -> str:
        """Which file and quality a partial download holds."""
        return f"{task.file_id}:{task.quality}" if task.file_id else ""

    def _accept_download_response(self, task_id: str, resp, existing_size: int, temp_path: str, final_path: str) -> bool:
        """True to stream the body; False once the status code has finished the task."""

        expected_total = int(read_resume_meta(temp_path).get("total", 0) or 0) if existing_size > 0 else 0
        if resp.status_code == 416 and classify_416(resp.headers, existing_size, expected_total) == "corrupt":
            self._discard_temp_file(temp_path)
            self._fail_task(
                task_id,
                tr(
                    "Local partial file does not match the server file; it was removed. Retry to download again.",
                    "本地缓存与服务器文件不一致，已清除；请重试以重新下载。",
                    "ローカルの一時ファイルがサーバー側と一致しないため削除しました。再試行してください。",
                ),
            )
            return False

        if resp.status_code == 416:
            signal_bus.log_message.emit(
                tr(
                    "  File already complete, mark as completed",
                    "  文件已完整，标记完成",
                    "  ファイルは既に完全です。完了扱いにします",
                )
            )
            if self._finalize_temp_file(
                task_id,
                temp_path=temp_path,
                final_path=final_path,
            ):
                self._complete_task(task_id)
            return False

        if resp.status_code not in (200, 206):
            self._fail_task(task_id, f"HTTP {resp.status_code}: {resp.text[:200]}")
            return False

        if resp.status_code == 206:
            mismatch = resume_offset_mismatch(resp.headers, existing_size) or resume_total_mismatch(
                resp.headers, existing_size, expected_total
            )
            if mismatch:
                self._discard_temp_file(temp_path)
                self._fail_task(
                    task_id,
                    tr(
                        f"Resume failed ({mismatch}); partial file removed. Retry to download again.",
                        f"断点续传失败（{mismatch}），已清除缓存；请重试以重新下载。",
                        f"レジュームに失敗しました（{mismatch}）。一時ファイルを削除しました。再試行してください。",
                    ),
                )
                return False
        return True

    def _start_progress(self, task, task_id: str, resp, existing_size: int) -> tuple[int, int]:
        """Record the total size; returns ``(total, bytes already on disk)``."""

        content_length = int(resp.headers.get("Content-Length", 0) or 0)
        if resp.status_code == 206:
            # The full size comes from Content-Range when given, so a reply that
            # stops early cannot make a short file look complete.
            _start, _end, range_total = parse_content_range(resp.headers.get("Content-Range"))
            total = range_total or existing_size + content_length
        else:
            total = content_length
            existing_size = 0  # Server ignored Range header

        with self._lock:
            task.total_bytes = total
            task.downloaded_bytes = existing_size
            self._touch_task_activity_locked(task_id)

        signal_bus.log_message.emit(
            tr(
                f"  Total size: {_fmt_bytes(total)}",
                f"  文件总大小: {_fmt_bytes(total)}",
                f"  合計サイズ: {_fmt_bytes(total)}",
            )
        )
        return total, existing_size

    def _stream_to_temp(self, task, task_id: str, resp, temp_path: str, existing_size: int, total: int) -> int | None:
        """Write the body to the temp file; returns the bytes on disk, or None if cancelled."""

        mode = "ab" if existing_size > 0 else "wb"
        downloaded = existing_size
        last_time = time.monotonic()
        last_bytes = downloaded

        with open(temp_path, mode) as fh:
            if mode == "wb":
                # Recorded only once the old bytes are gone, so the record never
                # labels data from another source.
                write_resume_meta(temp_path, self._resume_source(task), total, BACKEND_NATIVE)
            for chunk in resp.iter_content(chunk_size=65536):
                if self._cancel_if_requested(task_id):
                    return None
                if not chunk:
                    continue
                if not self._rate_limiter.throttle(
                    len(chunk),
                    cancelled=lambda: self._is_cancel_requested(task_id),
                    on_wait=lambda: self._touch_task_activity(task_id),
                ):
                    self._cancel_task_terminal(
                        task_id,
                        tr("Cancelled by user", "用户已中断", "ユーザーが中断しました"),
                    )
                    return None
                fh.write(chunk)
                downloaded += len(chunk)
                self._touch_task_activity(task_id)

                now = time.monotonic()
                if now - last_time >= 0.5:
                    elapsed = now - last_time
                    speed = (downloaded - last_bytes) / elapsed
                    speed_str = _fmt_speed(speed)
                    last_time = now
                    last_bytes = downloaded

                    with self._lock:
                        task.downloaded_bytes = downloaded
                        task.speed_str = speed_str

                    signal_bus.task_progress_updated.emit(
                        task_id, downloaded, total, speed_str
                    )
        return downloaded

    def _finish_native_download(
        self, task, task_id: str, resp, downloaded: int, total: int, temp_path: str, final_path: str,
    ):
        # Final progress update
        if self._cancel_if_requested(task_id):
            return
        with self._lock:
            task.downloaded_bytes = downloaded
        signal_bus.task_progress_updated.emit(task_id, downloaded, total, "")

        short = incomplete_reason(downloaded, total, resp.headers)
        if short:
            # Keep the temp file: a retry resumes from what we have.
            self._fail_task(
                task_id,
                tr(
                    f"Incomplete download ({short}). Retry to resume.",
                    f"下载不完整（{short}），重试可继续。",
                    f"ダウンロードが不完全です（{short}）。再試行で再開できます。",
                ),
            )
            return

        if not self._finalize_temp_file(task_id, temp_path=temp_path, final_path=final_path):
            return

        signal_bus.log_message.emit(
            tr(
                f"[Done] \"{task.title}\" total size {_fmt_bytes(downloaded)}",
                f"[完成] 《{task.title}》 总大小 {_fmt_bytes(downloaded)}",
                f"[完了] 「{task.title}」 合計サイズ {_fmt_bytes(downloaded)}",
            )
        )
        self._complete_task(task_id)

    @staticmethod
    def _discard_temp_file(temp_path: str) -> bool:
        """Remove a partial file with its sidecars; False if the file stayed."""
        try:
            if os.path.exists(temp_path):
                os.remove(temp_path)
        except OSError:
            logger.warning("Could not remove temp file %s", temp_path, exc_info=True)
            return False
        for sidecar in (f"{temp_path}.aria2",):
            try:
                os.remove(sidecar)
            except OSError:
                pass
        remove_resume_meta(temp_path)
        return True

    def _upgrade_target_moved(self, task_id: str, final_path: str) -> str:
        """For an upgrade, where the library now keeps the video if not at ``final_path``; else ""."""
        task = self._tasks.get(task_id)
        if task is None or not task.replace_path:
            return ""
        try:
            record = self.history.get_record(task.video_id) or {}
        except Exception as exc:
            return f"history unreadable: {exc}"
        current = str(record.get("file_path", "") or "")

        def same(a: str, b: str) -> bool:
            return bool(a and b) and os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))

        if not same(current, final_path) or not same(task.replace_path, final_path):
            return current or tr("no longer in the library", "已不在资料库中", "ライブラリにありません")
        if not os.path.isfile(final_path):
            return tr("the file is gone", "文件已不存在", "ファイルがありません")
        return ""

    def _finalize_temp_file(self, task_id: str, temp_path: str, final_path: str) -> bool:
        task = self._tasks.get(task_id)
        if task is not None and task.replace_path:
            with self._library_files_lock:
                done = self._finalize_temp_file_now(task_id, temp_path, final_path)
                if done and task.quality and task.quality != task.replace_quality:
                    # Recorded before a waiting rename can move the new file (_complete_task checks the path).
                    try:
                        self.history.update_details(task.video_id, {"quality": task.quality})
                    except Exception:
                        logger.exception("Failed to record the new quality of task %s", task_id)
                return done
        return self._finalize_temp_file_now(task_id, temp_path, final_path)

    def _keep_upgrade_download(self, task_id: str, temp_path: str, final_path: str) -> str:
        """Move a finished upgrade download out of the ``_temp`` name (a retry clears those) beside the old path.

        Never over an existing file; ``temp_path`` when no name could be used.
        """
        from ..repair.file_moves import RepairFileMovesMixin

        task = self._tasks.get(task_id)
        folder, (stem, ext) = os.path.dirname(final_path), os.path.splitext(final_path)
        label = (task.quality if task is not None else "") or "upgrade"
        video_id = (task.video_id if task is not None else "") or "video"
        names = [f"{stem} ({label}){ext}", *(f"{stem} ({label} {n}){ext}" for n in range(2, 10)),
                 *(os.path.join(folder, f"{video_id}_{label}_{n}{ext}") for n in range(1, 10))]  # short names last
        for target in names:
            if os.path.lexists(target):
                continue
            try:
                RepairFileMovesMixin._move_repair_file(temp_path, target)
            except OSError:
                continue
            remove_resume_meta(temp_path)
            if os.path.exists(f"{temp_path}.aria2"):
                try:
                    os.remove(f"{temp_path}.aria2")
                except OSError:
                    pass
            return target
        logger.warning("Could not keep the upgrade download %s under another name", temp_path)
        return temp_path

    def _finalize_temp_file_now(self, task_id: str, temp_path: str, final_path: str) -> bool:
        if self._is_cancel_requested(task_id):
            self._cancel_task_terminal(
                task_id,
                tr("Cancelled by user", "用户已中断", "ユーザーが中断しました"),
            )
            return False
        if not os.path.exists(temp_path):
            self._fail_task(
                task_id,
                tr(
                    "Temp file does not exist, cannot finalize",
                    "临时文件不存在，无法完成重命名",
                    "一時ファイルが存在しないため確定できません",
                ),
            )
            return False
        moved = self._upgrade_target_moved(task_id, final_path)
        if moved:
            # The repair center or the library moved / renamed the old file meanwhile: writing to the
            # old path would leave an unrecorded copy or overwrite whatever took its place.
            kept = self._keep_upgrade_download(task_id, temp_path, final_path)
            self._fail_task(task_id, tr(
                f"The original file was moved or renamed during the upgrade ({moved}); it was not replaced. "
                f"The new download is kept at {kept}; retrying upgrades the file where the library has it now",
                f"升级期间原文件已被移动或重命名（{moved}），未替换；新下载保留在 {kept}。重试会升级资料库当前记录的文件",
                f"アップグレード中に元のファイルが移動または名前変更されたため（{moved}）置き換えていません。"
                f"新しいダウンロードは {kept} に残しています。再試行するとライブラリの現在のファイルをアップグレードします",
            ))
            return False
        size = os.path.getsize(temp_path)
        if size <= 0:
            self._fail_task(
                task_id,
                tr(
                    "Temp file is empty, download is incomplete",
                    "临时文件为空，下载不完整",
                    "一時ファイルが空のためダウンロードが不完全です",
                ),
            )
            return False
        try:
            os.replace(temp_path, final_path)
            remove_resume_meta(temp_path)
            sidecar = f"{temp_path}.aria2"
            if os.path.exists(sidecar):
                os.remove(sidecar)
            return True
        except Exception as exc:
            self._fail_task(
                task_id,
                tr(
                    f"Failed to rename temp file: {exc}",
                    f"重命名临时文件失败: {exc}",
                    f"一時ファイルのリネームに失敗: {exc}",
                ),
            )
            return False
