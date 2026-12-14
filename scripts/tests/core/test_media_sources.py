"""The registry that keeps every prefixed media key off the Iwara path."""
from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from app.config import app_config
from app.core import media_sources
from app.core.download import media
from app.core.download.task_queue import TaskQueueStore
from app.core.hanime1 import HanimeError
from app.core.models import DownloadTask
from app.core.source_error import SourceError


class _Fake(media_sources.MediaSource):
    key = "fake"
    label = "Fake"
    transient_links = False

    def owns(self, key):
        return str(key).startswith("fake-")

    def enabled(self):
        return True

    def disabled_message(self):
        return "off"

    def metadata(self, key):
        return {"id": key, "title": "T"}

    def file_headers(self, key):
        return {"Referer": "https://fake.example/"}


class RegistryTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(media_sources, "SOURCES", (*media_sources.SOURCES, _Fake())))

    def test_iwara_ids_have_no_source(self):
        self.assertIsNone(media_sources.source_for("abcDEF123"))
        self.assertFalse(media_sources.is_foreign(""))

    def test_prefixed_keys_find_their_source(self):
        self.assertEqual(media_sources.source_for("hanime1-123").key, "hanime1")
        self.assertEqual(media_sources.source_for("fake-1").key, "fake")

    def test_hanime_errors_are_source_errors(self):
        self.assertTrue(issubclass(HanimeError, SourceError))

    def test_download_helpers_never_send_the_iwara_token_to_another_source(self):
        manager = SimpleNamespace(_current_token=lambda: "secret")
        self.assertEqual(media.file_headers(manager, "fake-1"), {"Referer": "https://fake.example/"})
        self.assertEqual(media.file_headers(manager, "abc"), {"Authorization": "Bearer secret"})
        self.assertEqual(media.video_metadata("fake-1", None), ({"id": "fake-1", "title": "T"}, ""))

    def test_disabled_reason_names_the_first_disabled_source(self):
        with patch.object(type(app_config), "hanime1_enabled", False):
            self.assertEqual(media_sources.disabled_reason(["abc", "fake-1"]), "")
            self.assertTrue(media_sources.disabled_reason(["fake-1", "hanime1-5"]))

    def test_stable_links_survive_the_saved_queue(self):
        task = DownloadTask(task_id="t", url="u", video_id="fake-1", download_url="https://fake.example/a.mp3",
                            thumbnail_url="https://fake.example/c.jpg")
        payload = TaskQueueStore._task_to_payload(task)
        self.assertEqual(payload["download_url"], "https://fake.example/a.mp3")
        hanime = DownloadTask(task_id="h", url="u", video_id="hanime1-5", download_url="https://x", thumbnail_url="y")
        self.assertEqual(TaskQueueStore._task_to_payload(hanime)["download_url"], "")


if __name__ == "__main__":
    unittest.main()
