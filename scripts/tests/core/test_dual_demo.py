"""Keep the interactive dual-site demo usable without a network or account."""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from app.config import app_config
from app.core.hanime1.account import Account


class DemoTests(unittest.TestCase):
    def setUp(self):
        with patch.object(sys, "path", [str(Path(__file__).resolve().parents[2] / "tools"), *sys.path]):
            import demo_dual
            import demo_fixture

        self.fixture = demo_fixture
        self.dual = demo_dual
        self.site = demo_dual.DemoSite()
        self.enterContext(patch.object(demo_fixture, "DUAL", self.site))
        self.enterContext(patch.object(demo_fixture, "LIKES", {}))
        self.enterContext(patch.object(demo_fixture, "LOG", []))

    def test_sign_in_save_follow_and_playlist_use_real_parsers(self):
        self.enterContext(patch("app.core.hanime1.account.enabled", return_value=True))
        self.enterContext(patch.object(app_config, "get_ui_value", return_value="all"))
        self.enterContext(patch.object(type(app_config), "api_proxy_enabled", False))
        user = Account(self.dual.SESSION)
        self.addCleanup(user.close)
        user._http.mount("https://", self.fixture.FakeAdapter())
        user.verify()
        self.assertEqual(user.name, "Hanime1 Demo")
        key = "hanime1-" + self.dual.IDS[0]
        actions = user.actions(key)
        self.assertTrue(actions.option("save").selected and actions.following)
        user.save(key, "save", False)
        self.assertNotIn(key, [v.video_id for v in user.feed("saves").videos])
        user.save(key, "save", True)
        self.assertEqual(user.feed("saves").videos[0].video_id, key)
        user.follow(key, actions.artist, False)
        self.assertNotIn(self.dual.CREATORS[0], user.feed("updates").creators)
        user.follow(key, actions.artist, True)
        self.assertIn(key, [v.video_id for v in user.feed("updates", self.dual.CREATORS[0]).videos])
        title = "Test & <local>"
        user.create_playlist(key, title)
        other = "hanime1-" + self.dual.IDS[1]
        user.create_playlist(other, title)
        targets = [k for k, label in user.feed("playlists").playlists if label == title]
        self.assertEqual(len(set(targets)), 2)
        self.assertEqual([[v.video_id for v in user.feed("playlists", target).videos] for target in targets],
                         [[key], [other]])

    def test_iwara_like_changes_are_visible_in_the_list_and_detail(self):
        self.enterContext(patch.dict(os.environ, {"IWARATOOL_DEMO_LOGIN": "1"}))
        api = self.fixture.api_answer
        root = "https://api.iwara.tv"
        for method, liked in (("DELETE", False), ("POST", True)):
            api(method, root + "/video/demo001/like", {})
            rows = api("GET", root + "/favorites/videos", {})[1]["results"]
            self.assertEqual(any(row["video"]["id"] == "demo001" for row in rows), liked)
            self.assertEqual(api("GET", root + "/video/demo001", {})[1]["liked"], liked)
            self.assertTrue(self.fixture.video(1, "iwara_ai")["liked"])

    def test_patterns_can_be_streamed_and_downloaded_without_ffmpeg_in_tests(self):
        self.site._files[720] = b"example"
        with self.fixture.fake_session() as client:
            for url in ("https://demo.hembed.com/720.mp4", "https://demo-cdn.iwara.tv/view/1/Source.mp4"):
                self.assertEqual(client.get(url).content, b"example")
                part = client.get(url, headers={"Range": "bytes=2-4"})
                self.assertEqual((part.status_code, part.content, part.headers["Content-Range"]),
                                 (206, b"amp", "bytes 2-4/7"))
                self.assertEqual(client.get(url, headers={"Range": "bytes=-2"}).content, b"le")
                self.assertEqual(client.get(url, headers={"Range": "bytes=10-"}).status_code, 416)
            self.site.ffmpeg = None
            self.assertEqual(client.get("https://demo.hembed.com/480.mp4").status_code, 503)
