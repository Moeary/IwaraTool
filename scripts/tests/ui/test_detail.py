"""The detail store against a fake manager (no window, no network)."""

from __future__ import annotations

import asyncio
import importlib.util
import unittest
from types import SimpleNamespace
from unittest import mock

from app.core.home.loading import FeedResult
from app.core.search.models import SearchVideo
from app.presentation.media.detail_text import link_segments

HAS_FLET = importlib.util.find_spec("flet") is not None


def info(video_id: str = "v1", **extra) -> dict:
    data = {
        "id": video_id, "title": "Title", "body": "see https://example.com/x", "numLikes": 10, "numViews": 100,
        "liked": False, "user": {"id": "u1", "username": "ann", "name": "Ann"},
        "file": {"id": "f1", "height": 1080}, "tags": [{"id": "dance"}, {"id": "uncategorized"}],
        "createdAt": "2026-01-02T00:00:00Z", "rating": "general",
    }
    data.update(extra)
    return data


class _Client:
    def __init__(self, owner):
        self.owner = owner

    def get_video_info(self, video_id):
        return self.owner.info, self.owner.info_error

    def set_liked(self, kind, item_id, wanted):
        self.owner.likes.append((kind, item_id, wanted))
        return self.owner.like_result


class _Manager:
    def __init__(self):
        self.info = info()
        self.info_error = ""
        self.related = [info("r1", title="Related")]
        self.comment_pages = {0: [{"id": "c1", "body": "hi", "numReplies": 2, "user": {"username": "bob"}}]}
        self.comment_total = 20
        self.comment_requests = []
        self.replies = {"c1": [{"id": "c2", "body": "reply", "user": {"username": "cy"}}]}
        self.likes = []
        self.like_result = (True, "")
        self.tag_dictionary = None
        self.history = SimpleNamespace()

    def create_worker_api_client(self):
        return _Client(self)

    def close_worker_api_client(self, client):
        pass

    def get_related_items(self, kind, item_id, api_client=None):
        return self.related, ""

    def get_item_comments(self, kind, item_id, page=0, parent="", limit=20, api_client=None):
        self.comment_requests.append((page, parent, limit))
        if parent:
            return self.replies.get(parent, []), len(self.replies.get(parent, [])), ""
        return self.comment_pages.get(page, [])[:limit], self.comment_total, ""


class _Page:
    def run_task(self, fn, *args):
        return asyncio.ensure_future(fn(*args))


class LinkSegmentTests(unittest.TestCase):
    def test_splits_urls_from_text(self):
        self.assertEqual(
            link_segments("a https://x.y/z b"),
            [("a ", ""), ("https://x.y/z", "https://x.y/z"), (" b", "")],
        )
        self.assertEqual(link_segments(""), [])


@unittest.skipUnless(HAS_FLET, "Flet is not installed in this environment")
class DetailStoreTests(unittest.TestCase):
    def make(self, *, logged_in: bool = True):
        from app.ui.stores.detail import DetailStore

        self.manager = _Manager()
        self.shell = SimpleNamespace(page=_Page(), state=SimpleNamespace(logged_in=logged_in))
        return DetailStore(self.shell, self.manager)

    def test_loads_record_related_and_comments(self):
        store = self.make()
        model = store.model("video", "v1")
        asyncio.run(model.start())
        state = model.state
        self.assertFalse(state.loading)
        self.assertEqual(state.video.title, "Title")
        self.assertEqual(state.author.username, "ann")
        self.assertEqual([card.key for card in state.related], ["video:r1"])
        self.assertEqual([c.id for c in state.comments], ["c1"])
        self.assertEqual(model.tags(), [("dance", "#dance")])
        self.assertEqual(model.quality(), "1080p")
        self.assertIn("https://example.com/x", model.description())
        self.assertEqual(state.comment_total, 20)
        self.assertEqual(self.manager.comment_requests, [(0, "", 3)])

    def test_opening_and_paging_comments_keeps_the_preview(self):
        model = self.make().model("video", "v1")
        self.manager.comment_pages[1] = [{"id": "c13", "body": "on page two"}]
        asyncio.run(model.start())
        self.assertIsNone(model.state.comment_page)
        asyncio.run(model.open_comments())
        self.assertTrue(model.state.comment_page.has_next)
        asyncio.run(model.load_comment_page(1))
        self.assertEqual(model.state.comment_page.number, 1)
        self.assertEqual([row.id for row in model.state.comment_page.rows], ["c13"])
        self.assertFalse(model.state.comment_page.has_next)
        self.assertEqual([row.id for row in model.state.comments], ["c1"])
        self.assertEqual(self.manager.comment_requests, [(0, "", 3), (0, "", 12), (1, "", 12)])

    def test_failed_record_shows_error_and_retries_later(self):
        store = self.make()
        self.manager.info, self.manager.info_error = None, "gone"
        model = store.model("video", "v1")
        asyncio.run(model.start())
        self.assertIn("gone", model.state.error)
        self.assertFalse(model.started)

    def test_back_to_a_post_reuses_its_model(self):
        store = self.make()
        first = store.model("video", "v1")
        asyncio.run(first.start())
        self.assertIs(store.model("video", "v1"), first)
        with mock.patch("app.ui.stores.detail.load_detail") as loader:
            asyncio.run(first.start())
        loader.assert_not_called()

    def test_recent_videos_follow_the_post_site_and_omit_current_video(self):
        from app.core import site as sites

        model = self.make().model("video", "v1")
        model._on_info(info(siteId="iwara_ai"), "")
        result = FeedResult(items=[
            SearchVideo(video_id="v1", title="Current", rating="general"),
            SearchVideo(video_id="v2", title="Other", rating="general"),
            SearchVideo(video_id="v2", title="Duplicate", rating="general"),
            SearchVideo(video_id="v3", title="Filtered", rating="ecchi"),
        ])

        def load(*args, **_kwargs):
            self.assertEqual(sites.current_site(), model.site)
            self.assertEqual(args[2], {"sort": "date", "rating": "general", "user": "u1"})
            return result

        with mock.patch("app.ui.stores.detail.load_feed_page", side_effect=load) as loader:
            asyncio.run(model.load_recent("general"))
            asyncio.run(model.load_recent("general"))
        loader.assert_called_once()
        self.assertEqual([card.title for card in model.state.recent], ["Other"])

    def test_replies_load_once(self):
        store = self.make()
        model = store.model("video", "v1")
        asyncio.run(model.start())
        asyncio.run(model.load_replies("c1"))
        asyncio.run(model.load_replies("c1"))
        self.assertEqual([c.id for c in model.state.replies["c1"].rows], ["c2"])
        self.assertEqual(self.manager.comment_requests, [(0, "", 3), (0, "c1", 12)])

    def test_like_needs_sign_in(self):
        store = self.make(logged_in=False)
        model = store.model("video", "v1")
        asyncio.run(model.start())
        with mock.patch("app.ui.services.notify.notice") as shown:
            asyncio.run(model.toggle_like())
        shown.assert_called_once()
        self.assertEqual(self.manager.likes, [])

    def test_liked_preview_is_preserved_until_detail_knows_and_unlike_updates_list(self):
        from app.core.search.normalize import normalize_video

        store = self.make()
        model = store.model("video", "v1")
        self.shell.likes = SimpleNamespace(key=("likes", model.site, "all", 0), changed=mock.Mock())
        self.manager.info.pop("liked")
        load = model._load_iwara

        async def delayed_load():
            self.assertTrue(model.state.liked and model.state.loading)
            await model.toggle_like()
            self.assertFalse(self.manager.likes)
            await load()

        with mock.patch.object(model, "_load_iwara", delayed_load):
            asyncio.run(model.start(normalize_video(info(liked=True))))
        self.assertTrue(model.state.liked)
        asyncio.run(model.toggle_like())
        self.assertFalse(model.state.liked)
        self.shell.likes.changed.assert_called_once_with("v1", removed=True)
        self.assertEqual(model.state.video.likes, 9)
        model.discard()
        asyncio.run(model.toggle_like())
        self.assertEqual(self.manager.likes, [("video", "v1", False)])

    def test_tag_search_opens_results_and_back_returns_to_the_actual_caller(self):
        from app.ui import routes
        from app.ui.browsing import BrowsingActions
        from app.ui.navigation import ShellNavigator
        from app.ui.pages.detail.page import _find

        nav = ShellNavigator(lambda *_: None)
        nav.switch(routes.SEARCH)
        nav.open("/detail/video/old")
        nav.switch(routes.HOME)
        nav.open("/detail/video/current")
        class Owner(BrowsingActions):
            search, navigator, open = mock.Mock(), nav, staticmethod(nav.open)
            state = SimpleNamespace(path="/detail/video/current")

        owner = Owner()
        _find(owner, "iwara", "dance", "tags")
        owner.search.search_for.assert_called_once_with("iwara", "dance", "tags")
        self.assertEqual(nav.path, "/search")
        self.assertTrue(nav.back())
        self.assertEqual(nav.path, "/detail/video/current")

    def test_creator_insert_and_playback_keep_the_link_controls_identifiable(self):
        from app.ui import layout
        from app.ui.icons import AppIcon
        from app.ui.pages.detail import page

        model = self.make().model("video", "v1")
        shell = self.shell
        shell.state.layout = layout.LayoutState(1440, 900, "macos")
        shell.state.language = "en"
        shell.search = SimpleNamespace(hanime_available=lambda: True)
        shell.caps = SimpleNamespace(downloads=True)

        def toolbar(width=1060):
            buttons = page._actions(shell, model, mock.Mock(), width=width).controls
            self.assertTrue(all(button.key for button in buttons))
            self.assertEqual(len(set(button.key for button in buttons)), len(buttons))
            return {c.icon: c for c in buttons}

        loading = toolbar()
        self.assertNotIn(AppIcon.SEARCH, loading)
        model._on_info(info(), "")
        loaded = toolbar()
        narrow = toolbar(width=505)
        self.assertNotIn(AppIcon.LINK, narrow)
        self.assertEqual([item.icon for item in narrow[AppIcon.MORE].items],
                         [AppIcon.SEARCH, AppIcon.BROWSER, AppIcon.LINK])
        with mock.patch.object(page, "_find") as search:
            loaded[AppIcon.SEARCH].on_click(None)
        search.assert_called_once_with(shell, "hanime1", "Ann", "videos")
        model.state.playing = True
        playing = toolbar()
        self.assertNotIn(AppIcon.PLAY, playing)
        for icon in (AppIcon.LINK, AppIcon.BROWSER, AppIcon.DOWNLOAD):
            self.assertEqual(loading[icon].key, loaded[icon].key)
            self.assertEqual(loaded[icon].key, playing[icon].key)

    def test_like_updates_count(self):
        store = self.make()
        model = store.model("video", "v1")
        asyncio.run(model.start())
        asyncio.run(model.toggle_like())
        self.assertEqual(self.manager.likes, [("video", "v1", True)])
        self.assertTrue(model.state.liked)
        self.assertEqual(model.state.video.likes, 11)

    def test_keeps_only_recent_posts(self):
        from app.ui.stores.detail import KEEP_POSTS

        store = self.make()
        first = store.model("video", "v0")
        for index in range(1, KEEP_POSTS + 1):
            store.model("video", f"v{index}")
        self.assertIsNot(store.model("video", "v0"), first)


if __name__ == "__main__":
    unittest.main()
