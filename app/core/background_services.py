"""Long-lived subscription refresh, scheduler wake-up, and update checks."""
from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import Any

from ..config import app_config
from ..i18n import tr
from ..logging_setup import get_logger
from ..signal_bus import signal_bus
from .diagnostics import redact
from .download.manager import download_manager
from .subscription.automation import auto_enqueue_subscription_videos
from .update_checker import GitHubReleaseChecker

logger = get_logger(__name__)

STARTUP_REFRESH_SECONDS = 30.0  # what the app does first at its start goes before a refresh that is due
_LAST_REFRESH = "subscriptions_refreshed_at"  # a clock time, kept between starts


class BackgroundService:
    def __init__(self, manager, *, poll_seconds: float = 15.0, update_checker=None):
        self.manager = manager
        self.poll_seconds = max(0.1, float(poll_seconds))
        self.update_checker = update_checker or GitHubReleaseChecker()
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._state_lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._refresh_requested = False
        self._update_requested = False
        self._manual_update_requested = False
        self._refreshed: float | None = None  # when this run last refreshed the subscriptions
        self._startup_update_pending = True
        self._failures: dict[str, str] = {}  # job -> what it last failed with

    def start(self):
        with self._state_lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._run,
                name="iwara-background-service",
                daemon=True,
            )
            self._thread.start()

    def stop(self, *, wait: bool = False):
        self._stop_event.set()
        self._wake_event.set()
        thread = self._thread
        if wait and thread is not None and thread is not threading.current_thread():
            thread.join(timeout=5)

    def settings_changed(self):
        self._wake_event.set()

    def refresh_subscriptions_now(self):
        with self._state_lock:
            self._refresh_requested = True
        self._wake_event.set()

    def check_updates_now(self):
        with self._state_lock:
            self._update_requested = True
            self._manual_update_requested = True
        self._wake_event.set()

    def _take_requests(self) -> tuple[bool, bool]:
        with self._state_lock:
            refresh = self._refresh_requested
            manual_update = self._manual_update_requested
            update = self._update_requested
            self._refresh_requested = False
            self._update_requested = False
            self._manual_update_requested = False
        return refresh, update and manual_update

    def _run(self):
        # Give the main window time to connect notification/update slots.
        startup_update_at = time.monotonic() + 3.0
        refresh_from = time.monotonic() + STARTUP_REFRESH_SECONDS
        while not self._stop_event.is_set():
            now = time.monotonic()
            self._attempt("Applying the download policy", self.manager.apply_runtime_download_policy)
            refresh_requested, manual_update = self._take_requests()
            refresh_due = (
                app_config.subscription_auto_refresh_enabled
                and now >= refresh_from
                and self._since_refresh() >= app_config.subscription_refresh_interval_minutes * 60
            )
            if refresh_requested or refresh_due:
                error = self._attempt("The subscription refresh", self._perform_subscription_refresh)
                # After a failure too: the next one is due an interval later.
                self._refreshed = time.monotonic()
                self._attempt("Keeping the time of the refresh",
                              lambda: app_config.set_ui_value(_LAST_REFRESH, int(time.time())))
                if error is not None:
                    self._tell_failure(tr("Subscription refresh", "订阅刷新", "購読更新"), error)

            startup_update = (
                self._startup_update_pending
                and app_config.update_check_enabled
                and now >= startup_update_at
            )
            if manual_update or startup_update:
                self._startup_update_pending = False
                error = self._attempt("The update check", lambda: self._perform_update_check(manual=manual_update))
                if error is not None and manual_update:
                    self._tell_failure(tr("Update check", "检查更新", "更新確認"), error)

            self._wake_event.wait(self.poll_seconds)
            self._wake_event.clear()

    def _since_refresh(self) -> float:
        """Seconds since the last refresh, in this run or an earlier one: a phone's app is seldom open for a whole
        interval.  Endless when there was none, or when the clock has been put back since."""
        if self._refreshed is not None:
            return time.monotonic() - self._refreshed
        try:
            passed = time.time() - float(app_config.get_ui_value(_LAST_REFRESH, 0) or 0)
        except (TypeError, ValueError):
            return float("inf")
        return passed if passed >= 0 else float("inf")

    def _attempt(self, job: str, work: Callable[[], Any]) -> Exception | None:
        """Do one job.  An error in it ends that job, not the thread: the others, and the next time, still come.

        The log has it once, until the job succeeds or fails in another way: the policy is applied every few seconds.
        """
        try:
            work()
        except Exception as exc:
            said = f"{type(exc).__name__}: {exc}"
            if self._failures.get(job) != said:
                logger.exception("%s failed", job)
            self._failures[job] = said
            return exc
        self._failures.pop(job, None)
        return None

    def _tell_failure(self, title: str, error: Exception) -> None:
        if not self._stop_event.is_set():  # while the app closes, its parts are gone one by one
            said = " ".join(redact(f"{type(error).__name__}: {error}").split())[:200]
            signal_bus.desktop_notification_requested.emit(
                title, tr(f"Failed: {said}", f"失败：{said}", f"失敗しました：{said}"))

    def _perform_subscription_refresh(self) -> dict[str, Any]:
        signal_bus.log_message.emit(
            tr(
                "[Automation] refreshing subscriptions",
                "[自动化] 正在刷新订阅",
                "[自動化] 購読を更新しています",
            )
        )
        summary = self.manager.refresh_all_subscriptions()
        automation: dict[str, Any] | None = None
        new_ids = list(summary.get("new_video_ids", []) or [])
        errors = list(summary.get("errors", []) or [])
        if app_config.subscription_auto_enqueue_enabled and new_ids:
            try:
                automation = auto_enqueue_subscription_videos(
                    self.manager,
                    new_ids,
                    rule_id=app_config.subscription_auto_enqueue_rule_id,
                )
                summary["automation"] = automation
            except Exception as exc:  # what is new is stored already, and is told below
                logger.exception("Queueing new subscription videos failed")
                errors.append({"error": str(exc)})

        new_count = int(summary.get("new", 0) or 0)
        queued = int((automation or {}).get("queued", 0) or 0)
        if new_count or queued or errors:
            signal_bus.desktop_notification_requested.emit(
                tr("Subscription refresh", "订阅刷新", "購読更新"),
                tr(
                    f"New: {new_count}; auto queued: {queued}; errors: {len(errors)}",
                    f"新增：{new_count}；自动入队：{queued}；错误：{len(errors)}",
                    f"新着：{new_count}；自動追加：{queued}；エラー：{len(errors)}",
                ),
            )
        return summary

    def _perform_update_check(self, *, manual: bool) -> dict[str, Any]:
        result = self.update_checker.check().to_dict()
        result["manual"] = manual
        if result.get("available"):
            signal_bus.release_update_available.emit(result)
        elif manual:
            if result.get("ok"):
                message = tr(
                    f"Already up to date ({result.get('current_version', '')})",
                    f"已是最新版本（{result.get('current_version', '')}）",
                    f"最新版です（{result.get('current_version', '')}）",
                )
            else:
                message = tr(
                    f"Update check failed: {result.get('error', '')}",
                    f"检查更新失败：{result.get('error', '')}",
                    f"更新確認に失敗：{result.get('error', '')}",
                )
            signal_bus.desktop_notification_requested.emit(
                tr("Update check", "检查更新", "更新確認"),
                message,
            )
        return result


background_service = BackgroundService(download_manager)
signal_bus.background_settings_changed.connect(background_service.settings_changed)
