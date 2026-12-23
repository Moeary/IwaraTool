"""A downloaded copy plays even when the post itself cannot load (stores/detail.py)."""
from __future__ import annotations

import asyncio
import importlib.util
import unittest
from types import SimpleNamespace
from unittest import mock

HAS_FLET = importlib.util.find_spec("flet") is not None


@unittest.skipUnless(HAS_FLET, "Flet is not installed in this environment")
class LocalCopyTests(unittest.TestCase):
    def test_local_copy_makes_a_stub_playable(self):
        from app.core.search.models import SearchVideo
        from app.ui.stores import detail

        store = SimpleNamespace(manager=SimpleNamespace(history=object()), closed=False)
        model = detail.DetailModel(store, "video", "abc")
        model.state.video = SearchVideo(video_id="abc", title="t", downloadable=False)  # a stored record without file info
        self.assertFalse(model.can_play)
        with mock.patch.object(detail.video_player, "downloaded_copy", return_value="/x/abc.mp4"):
            asyncio.run(model.check_local())
        self.assertEqual(model.state.local, "/x/abc.mp4")
        self.assertTrue(model.can_play)

    def test_a_post_the_site_does_not_give_is_shown_from_its_record(self):
        """Opened by its link, without a card that knew its title: downloaded once, private now (#56)."""
        from app.ui.pages.detail.page import _only_local
        from app.ui.stores import detail

        records = {"abc": {"video_id": "abc", "title": "Kept", "author": "ann", "published_at": "2026-01-02"}}
        history = SimpleNamespace(get_record=lambda key, include_raw=False: records.get(key))
        store = SimpleNamespace(manager=SimpleNamespace(history=history), closed=False)

        def failed(item_id: str, copy: str):
            model = detail.DetailModel(store, "video", item_id)
            with mock.patch.object(detail.video_player, "downloaded_copy", return_value=copy):
                asyncio.run(model.check_local())
            self.assertFalse(_only_local(model.state))  # still loading
            model._on_info(None, "HTTP 403")
            return model

        model = failed("abc", "/x/abc.mp4")
        self.assertEqual((model.state.video.title, model.state.video.author_username), ("Kept", "ann"))
        self.assertTrue(model.can_play and _only_local(model.state))
        self.assertIn("HTTP 403", model.state.error)
        self.assertEqual(failed("temp", "/x/temp.mp4").state.video.title, "temp")  # a temporary copy: no record
        with mock.patch.object(history, "get_record", side_effect=OSError("the NAS does not answer")):
            unread = failed("abc", "http://nas/media/abc")
        self.assertEqual((unread.state.video.title, unread.can_play), ("abc", True))
        nothing = failed("abc", "")  # its file was moved away: nothing to play, the page says why
        self.assertIsNone(nothing.state.video)
        self.assertFalse(_only_local(nothing.state))

    def test_the_card_that_opened_it_knows_more(self):
        from app.core.search.models import SearchVideo
        from app.ui.pages.detail.page import _only_local
        from app.ui.stores import detail

        model = detail.DetailModel(SimpleNamespace(manager=None, closed=False), "video", "abc")
        model.state.video, model.state.local = SearchVideo(video_id="abc", title="Card"), "/x/abc.mp4"
        model._on_info(None, "HTTP 403")
        self.assertEqual(model.state.video.title, "Card")
        self.assertTrue(_only_local(model.state))
        model._on_info({"id": "abc", "title": "Public again", "file": {"id": "f"}, "fileUrl": "https://files/x"}, "")
        self.assertFalse(_only_local(model.state))
        model._on_info({"id": "abc", "title": "Embedded", "embedUrl": "https://youtu.be/x"}, "")
        self.assertTrue(_only_local(model.state))

    def test_images_never_look_for_a_copy(self):
        from app.ui.stores import detail

        model = detail.DetailModel(SimpleNamespace(manager=None, closed=False), "image", "i")
        with mock.patch.object(detail.video_player, "downloaded_copy") as look:
            asyncio.run(model.check_local())
        look.assert_not_called()


if __name__ == "__main__":
    unittest.main()
