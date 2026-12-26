"""The background thread serves until the app closes: a job that fails is logged and told, and the others still come."""
from __future__ import annotations

import threading
import unittest
from unittest.mock import Mock, patch

from app.config import app_config
from app.core import background_services
from app.core.background_services import BackgroundService
from app.signal_bus import signal_bus

LOG = "iwaratool"
WAIT = 5.0


class BackgroundServiceTests(unittest.TestCase):
    def setUp(self):
        self.told: list[tuple[str, str]] = []
        self.heard = threading.Event()
        signal_bus.desktop_notification_requested.connect(self._hear)
        self.addCleanup(signal_bus.desktop_notification_requested.disconnect, self._hear)
        for name, value in (("update_check_enabled", False), ("subscription_auto_refresh_enabled", False),
                            ("subscription_auto_enqueue_enabled", False),
                            ("ui_language", "en")):  # pinned_language() would hold for this thread alone
            self._set(name, value)
        self.manager = Mock()
        self.manager.refresh_all_subscriptions.return_value = {"new": 1, "new_video_ids": ["a"], "errors": []}

    def _set(self, name, value):
        self.addCleanup(setattr, app_config, name, getattr(app_config, name))
        setattr(app_config, name, value)

    def _hear(self, title, message):
        self.told.append((title, message))
        self.heard.set()

    def _service(self, **kwargs) -> BackgroundService:
        service = BackgroundService(self.manager, poll_seconds=0.1, **kwargs)
        self.addCleanup(service.stop, wait=True)
        return service

    def _next_notice(self) -> tuple[str, str]:
        self.assertTrue(self.heard.wait(WAIT), "nothing was told")
        self.heard.clear()
        return self.told[-1]

    def test_a_refresh_that_fails_is_told_and_the_next_one_works(self):
        works = self.manager.refresh_all_subscriptions.return_value
        self.manager.refresh_all_subscriptions.side_effect = [RuntimeError("database is locked"), works]
        service = self._service()
        with self.assertLogs(LOG, "ERROR") as log:
            service.start()
            service.refresh_subscriptions_now()
            title, message = self._next_notice()
        self.assertEqual(title, "Subscription refresh")
        self.assertIn("database is locked", message)
        self.assertIn("Traceback", log.output[0])
        self.assertTrue(service._thread.is_alive())

        service.refresh_subscriptions_now()
        self.assertIn("New: 1", self._next_notice()[1])

    def test_a_timed_refresh_that_fails_waits_for_its_next_time(self):
        self._set("subscription_auto_refresh_enabled", True)
        self.manager.refresh_all_subscriptions.side_effect = RuntimeError("no")
        service = self._service()
        service._last_refresh_at -= app_config.subscription_refresh_interval_minutes * 60 + 1
        applied = threading.Semaphore(0)
        self.manager.apply_runtime_download_policy.side_effect = applied.release
        with self.assertLogs(LOG, "ERROR"):
            service.start()
            self._next_notice()
            for _ in range(4):  # rounds of the thread
                self.assertTrue(applied.acquire(timeout=WAIT))
        self.assertEqual(self.manager.refresh_all_subscriptions.call_count, 1)

    def test_a_policy_that_cannot_be_applied_is_logged_once_and_holds_nothing_up(self):
        rounds = threading.Semaphore(0)

        def fail():
            rounds.release()
            raise OSError("disk I/O error")

        self.manager.apply_runtime_download_policy.side_effect = fail
        service = self._service()
        with self.assertLogs(LOG, "ERROR") as log:
            service.start()
            for _ in range(4):
                self.assertTrue(rounds.acquire(timeout=WAIT))
            service.refresh_subscriptions_now()
            self.assertIn("New: 1", self._next_notice()[1])
        self.assertEqual(len([line for line in log.output if "download policy" in line]), 1)

    def test_an_update_check_that_breaks_is_told_when_it_was_asked_for(self):
        checker = Mock()
        checker.check.side_effect = RuntimeError("odd answer")
        service = self._service(update_checker=checker)
        with self.assertLogs(LOG, "ERROR"):
            service.start()
            service.check_updates_now()
            title, message = self._next_notice()
        self.assertEqual(title, "Update check")
        self.assertIn("odd answer", message)
        self.assertTrue(service._thread.is_alive())

    def test_new_videos_are_told_even_when_they_cannot_be_queued(self):
        self._set("subscription_auto_enqueue_enabled", True)
        service = self._service()
        with patch.object(background_services, "auto_enqueue_subscription_videos", side_effect=RuntimeError("no rule")), \
                self.assertLogs(LOG, "ERROR"):
            service._perform_subscription_refresh()
        self.assertEqual(self.told[-1][1], "New: 1; auto queued: 0; errors: 1")

    def test_nothing_is_told_of_a_failure_while_the_app_closes(self):
        service = self._service()
        service.stop()
        service._tell_failure("Subscription refresh", RuntimeError("closed database"))
        self.assertEqual(self.told, [])


if __name__ == "__main__":
    unittest.main()
