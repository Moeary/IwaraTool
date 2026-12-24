"""aria2 RPC download backend and its global speed limit."""
from __future__ import annotations

import os
import time
import uuid

from ...config import app_config
from ...i18n import tr
from ...logging_setup import get_logger
from ...signal_bus import signal_bus
from ..net_errors import unreachable
from .integrity import BACKEND_ARIA2, BACKEND_NATIVE, partial_file_reusable, write_resume_meta
from .speed_format import _fmt_bytes, _fmt_speed
from .media import file_headers

logger = get_logger(__name__)


def _answer(resp) -> dict:
    """The JSON aria2 sent.  It explains a refusal in there too (with HTTP 400)."""
    try:
        data = resp.json()
    except ValueError:
        data = None
    if isinstance(data, dict) and ("result" in data or data.get("error")):
        return data
    return {"error": {"message": tr(
        f"this address does not answer like aria2's RPC (HTTP {resp.status_code}); it usually ends in /jsonrpc",
        f"这个地址的应答不像 aria2 的 RPC（HTTP {resp.status_code}），地址通常以 /jsonrpc 结尾",
        f"このアドレスは aria2 の RPC として応答していません（HTTP {resp.status_code}）。通常は /jsonrpc で終わります")}}


def _refused(error) -> str:
    said = str(error.get("message") or error) if isinstance(error, dict) else str(error)
    return tr("aria2 refused the RPC secret; check it in the settings", "aria2 拒绝了 RPC 密钥，请在设置中核对",
              "aria2 が RPC シークレットを拒否しました。設定を確認してください") if said == "Unauthorized" else said


class Aria2DownloadMixin:
    def _download_task_aria2(
        self,
        task_id: str,
        final_path: str,
        temp_path: str,
    ):
        task = self._tasks.get(task_id)
        if not task:
            return

        rpc_url = app_config.aria2_rpc_url.strip()
        if not rpc_url:
            signal_bus.log_message.emit(
                tr(
                    "  aria2 RPC URL is empty, fallback to built-in downloader",
                    "  aria2 RPC 地址为空，回退到内置下载器",
                    "  aria2 RPC URL が空のため内蔵ダウンローダーへフォールバック",
                )
            )
            self._download_task_native(task_id, final_path=final_path, temp_path=temp_path)
            return

        source = self._resume_source(task)
        if os.path.exists(temp_path) and partial_file_reusable(temp_path, source, BACKEND_NATIVE):
            # an earlier attempt fell back to the built-in downloader: keep its progress
            signal_bus.log_message.emit(
                tr(
                    "  Continuing the built-in downloader's partial file",
                    "  继续内置下载器已下载的部分",
                    "  内蔵ダウンローダーの途中ファイルから再開します",
                )
            )
            self._download_task_native(task_id, final_path=final_path, temp_path=temp_path)
            return
        # aria2 continues only its own partial file for the same source.
        try:
            if os.path.exists(temp_path) and not partial_file_reusable(temp_path, source, BACKEND_ARIA2):
                self._discard_partial_or_raise(temp_path)
            elif not os.path.exists(temp_path) and os.path.exists(f"{temp_path}.aria2"):
                os.remove(f"{temp_path}.aria2")
        except OSError as exc:
            self._fail_task(task_id, str(exc))
            return
        write_resume_meta(temp_path, source, 0, BACKEND_ARIA2)
        with self._lock:
            self._aria2_jobs.add(task_id)  # before addUri: a GID may arrive after an idle-cancel

        options = self._aria2_options(temp_path, video_id=task.video_id)
        self._apply_aria2_global_speed_limit()

        signal_bus.log_message.emit(
            tr(
                f"  Download via aria2 RPC: {rpc_url}",
                f"  使用 aria2 RPC 下载: {rpc_url}",
                f"  aria2 RPC でダウンロード: {rpc_url}",
            )
        )
        gid, add_err = self._aria2_rpc_add_uri(task.download_url, options)
        if not gid:
            signal_bus.log_message.emit(
                tr(
                    f"  aria2 RPC submit failed, fallback to built-in downloader: {add_err}",
                    f"  aria2 RPC 提交失败，回退到内置下载器: {add_err}",
                    f"  aria2 RPC 送信失敗、内蔵ダウンローダーへフォールバック: {add_err}",
                )
            )
            self._download_task_native(task_id, final_path=final_path, temp_path=temp_path)
            return

        with self._lock:
            task.aria2_gid = gid
            self._touch_task_activity_locked(task_id)
        if self._aria2_cancel_if_requested(task_id, gid):
            return
        self._follow_aria2_download(task, task_id, gid, temp_path, final_path)

    def _aria2_options(self, temp_path: str, *, save_dir: str = "", filename: str = "",
                       video_id: str = "") -> dict[str, str | list[str]]:
        """Options for ``aria2.addUri``; ``save_dir`` / ``filename`` name a path on a remote host."""

        save_dir = save_dir or os.path.dirname(temp_path)
        filename = filename or os.path.basename(temp_path)
        headers = [f"{k}: {v}" for k, v in file_headers(self, video_id).items()]

        options: dict[str, str | list[str]] = {
            "dir": save_dir,
            "out": filename,
            "continue": "true",
            "max-connection-per-server": "16",
            "split": "16",
            "min-split-size": "1M",
            "timeout": "60",
            "max-tries": "5",
            "retry-wait": "2",
            "auto-file-renaming": "false",
            "allow-overwrite": "false",
            "file-allocation": "none",
        }
        if headers:
            options["header"] = headers
        if app_config.download_proxy_enabled and app_config.download_proxy_url:
            options["all-proxy"] = app_config.download_proxy_url
        return options

    def _aria2_cancel_if_requested(self, task_id: str, gid: str) -> bool:
        """Cancel the aria2 download and end the task when the user asked; True if so."""

        if not self._is_cancel_requested(task_id):
            return False
        self._aria2_rpc_cancel(gid)
        self._cancel_task_terminal(
            task_id,
            tr("Cancelled by user", "用户已中断", "ユーザーが中断しました"),
        )
        return True

    def _follow_aria2_download(
        self, task, task_id: str, gid: str, temp_path: str, final_path: str, *, remote: bool = False,
    ):
        """Poll aria2 until the download completes, fails or is cancelled."""

        last_emit = 0.0
        last_done = -1
        last_status = ""
        while True:
            if self._aria2_cancel_if_requested(task_id, gid):
                return
            status_info, err = self._aria2_rpc_tell_status(gid)
            if not status_info:
                # aria2 may still be writing this file, so the retry policy
                # never retries this message automatically.
                self._fail_task(
                    task_id,
                    tr(
                        f"aria2 RPC query failed: {err}",
                        f"aria2 RPC 查询失败: {err}",
                        f"aria2 RPC 問い合わせ失敗: {err}",
                    ),
                )
                return

            status = str(status_info.get("status", ""))
            done = int(status_info.get("completedLength", "0") or 0)
            total = int(status_info.get("totalLength", "0") or 0)
            speed = int(status_info.get("downloadSpeed", "0") or 0)
            speed_str = _fmt_speed(float(speed)) if speed > 0 else ""
            if status != last_status or done > last_done or speed > 0:
                self._touch_task_activity(task_id)
                last_status = status
                last_done = max(last_done, done)

            now = time.monotonic()
            if now - last_emit >= 0.5:
                with self._lock:
                    task.downloaded_bytes = done
                    task.total_bytes = total
                    task.speed_str = speed_str
                signal_bus.task_progress_updated.emit(task_id, done, total, speed_str)
                last_emit = now

            if status == "complete":
                if remote:
                    self._finish_aria2_remote_download(task, task_id, gid, done, total)
                else:
                    self._finish_aria2_download(task, task_id, gid, done, total, temp_path, final_path)
                return
            if status in ("error", "removed"):
                self._end_failed_aria2_download(task_id, gid, status, status_info)
                return

            time.sleep(0.5)

    def _finish_aria2_download(
        self, task, task_id: str, gid: str, done: int, total: int, temp_path: str, final_path: str,
    ):
        if self._aria2_cancel_if_requested(task_id, gid):
            return
        downloaded = os.path.getsize(temp_path) if os.path.exists(temp_path) else done
        if not self._finalize_temp_file(task_id, temp_path=temp_path, final_path=final_path):
            return
        with self._lock:
            task.downloaded_bytes = downloaded
            task.total_bytes = max(total, downloaded)
            task.speed_str = ""
        signal_bus.task_progress_updated.emit(task_id, downloaded, max(total, downloaded), "")
        signal_bus.log_message.emit(
            tr(
                f"[Done] \"{task.title}\" total size {_fmt_bytes(downloaded)}",
                f"[完成] 《{task.title}》 总大小 {_fmt_bytes(downloaded)}",
                f"[完了] 「{task.title}」 合計サイズ {_fmt_bytes(downloaded)}",
            )
        )
        self._complete_task(task_id)
        self._aria2_rpc_remove_result(gid)

    def _end_failed_aria2_download(self, task_id: str, gid: str, status: str, status_info: dict):
        """aria2 reported ``error`` / ``removed``: cancelled by the user, or a failure."""

        if self._is_cancel_requested(task_id):
            self._cancel_task_terminal(
                task_id,
                tr("Cancelled by user", "用户已中断", "ユーザーが中断しました"),
            )
            self._aria2_rpc_remove_result(gid)
            return
        err_msg = str(
            status_info.get(
                "errorMessage",
                tr("aria2 unknown error", "aria2 未知错误", "aria2 不明エラー"),
            )
            or tr("aria2 unknown error", "aria2 未知错误", "aria2 不明エラー")
        )
        self._fail_task(task_id, f"aria2 {status}: {err_msg}")
        self._aria2_rpc_remove_result(gid)

    def _apply_aria2_global_speed_limit(self):
        limit = (
            f"{max(0, int(app_config.global_speed_limit_kib))}K"
            if app_config.global_speed_limit_enabled and app_config.global_speed_limit_kib > 0
            else "0"
        )
        if limit == self._last_aria2_global_limit:
            return
        now = time.monotonic()
        if (
            limit == self._last_aria2_limit_attempted
            and now - self._last_aria2_limit_attempt_at < 60
        ):
            return
        self._last_aria2_limit_attempted = limit
        self._last_aria2_limit_attempt_at = now
        data, error = self._aria2_rpc_call(
            "aria2.changeGlobalOption",
            [{"max-overall-download-limit": limit}],
        )
        if data:
            self._last_aria2_global_limit = limit
        elif error:
            signal_bus.log_message.emit(
                tr(
                    f"[Speed limit] aria2 global limit failed: {error}",
                    f"[限速] aria2 全局限速应用失败：{error}",
                    f"[速度制限] aria2 の全体制限に失敗：{error}",
                )
            )

    def _aria2_rpc_call(self, method: str, params: list) -> tuple[dict | None, str]:
        rpc_url = app_config.aria2_rpc_url.strip()
        if not rpc_url:
            return None, tr(
                "aria2 RPC URL is empty",
                "aria2 RPC URL 为空",
                "aria2 RPC URL が空です",
            )

        payload_params = list(params)
        token = app_config.aria2_rpc_token.strip()
        if token:
            payload_params.insert(0, f"token:{token}")

        payload = {
            "jsonrpc": "2.0",
            "id": str(uuid.uuid4()),
            "method": method,
            "params": payload_params,
        }

        resp = None
        try:
            resp = self.api.scraper.post(
                rpc_url,
                json=payload,
                timeout=15,
                proxies={"http": None, "https": None},
            )
            data = _answer(resp)
        except Exception as exc:
            logger.warning("aria2 could not be reached: %s", exc)
            return None, unreachable("aria2", exc, hint=tr(
                "Check that aria2 runs with its RPC on, and the address.", "请确认 aria2 已启动并开启 RPC，且地址正确。",
                "aria2 が RPC を有効にして動作しているか、アドレスが正しいかを確認してください。"))
        finally:
            if resp is not None:
                try:
                    resp.close()
                except Exception:
                    pass

        if data.get("error"):
            return None, _refused(data["error"])
        return data, ""

    def _aria2_rpc_add_uri(self, uri: str, options: dict) -> tuple[str | None, str]:
        data, err = self._aria2_rpc_call("aria2.addUri", [[uri], options])
        if not data:
            return None, err
        gid = str(data.get("result", "") or "")
        if not gid:
            return None, tr(
                "aria2 did not return gid",
                "aria2 未返回 gid",
                "aria2 が gid を返しませんでした",
            )
        return gid, ""

    def _aria2_rpc_tell_status(self, gid: str) -> tuple[dict | None, str]:
        keys = ["status", "completedLength", "totalLength", "downloadSpeed", "errorMessage"]
        data, err = self._aria2_rpc_call("aria2.tellStatus", [gid, keys])
        if not data:
            return None, err
        result = data.get("result")
        if not isinstance(result, dict):
            return None, tr(
                f"Unexpected aria2 tellStatus result: {result!r}",
                f"aria2 tellStatus 返回异常: {result!r}",
                f"aria2 tellStatus の戻り値が不正です: {result!r}",
            )
        return result, ""

    def _aria2_rpc_remove_result(self, gid: str):
        self._aria2_rpc_call("aria2.removeDownloadResult", [gid])

    def _aria2_rpc_cancel(self, gid: str) -> bool:
        """Stop an aria2 download; True only when aria2 confirmed removing ``gid``."""
        if not gid:
            return True
        data, err = self._aria2_rpc_call("aria2.remove", [gid])
        if not (data and data.get("result") == gid):
            data, _err = self._aria2_rpc_call("aria2.forceRemove", [gid])
        self._aria2_rpc_remove_result(gid)
        return bool(data and data.get("result") == gid)
