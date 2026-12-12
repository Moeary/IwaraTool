"""SQLite and paired imports must agree on the site of old and new records."""
from __future__ import annotations

import unittest
from unittest.mock import Mock, patch

from app.core import media_identity as identity
from app.core.remote import library_import


class MediaIdentityTests(unittest.TestCase):
    def test_legacy_ai_record_stays_on_ai_through_preview_and_transmission(self):
        row = {"video_id": "42", "raw_json": '{"siteId":"iwara_ai"}', "file_path": "/local/My Video.mp4"}
        self.assertEqual(identity.record_site(row), "ai")
        self.assertEqual(identity.normalize_record(row)["source_site"], "ai")
        remote = Mock()
        remote.client.call.return_value = {"added": 1}
        self.assertEqual(library_import.send(remote, [row])["added"], 1)
        remote.client.info.assert_not_called()
        sent, = remote.client.call.call_args.args[1]
        self.assertEqual((sent["source_site"], sent["file_path"]), ("ai", "my video.mp4"))

    def test_provider_keys_are_not_derived_from_the_active_window(self):
        bare = {"video_id": "42", "source_site": "hanime1"}
        link = {"video_id": "42", "source_url": "https://hanime1.me/watch?v=42&list=private"}
        for row in (bare, link, {"video_id": "hanime1-42"}):
            self.assertEqual(identity.record_site(row), "hanime1")
            normalized = identity.normalize_record(row)
            self.assertEqual(normalized["video_id"], "hanime1-42")
            self.assertEqual(normalized["native_id"], "42")
            self.assertEqual(normalized["source_url"], "https://hanime1.me/watch?v=42")
        self.assertEqual(identity.normalize_record({"video_id": "42"})["video_id"], "42")

    def test_conflicts_do_not_leave_the_device(self):
        remote = Mock()
        remote.client.info.return_value = {"library_sources": ["tv", "ai", "hanime1"]}
        bad = [
            {"video_id": "hanime1-42", "native_id": "41"},
            {"video_id": "hanime1-42", "source_site": "ai"},
            {"video_id": "42", "source_site": "tv", "source_url": "https://hanime1.me/watch?v=42"},
            {"video_id": "hanime1-42", "source_url": "https://www.iwara.tv/video/42"},
            {"video_id": "42", "source_site": "unsupported"},
        ]
        with patch("app.core.hanime1.enabled", return_value=True):
            self.assertEqual(library_import.send(remote, bad)["conflicts"], len(bad))
        remote.client.call.assert_not_called()
