"""Home rows against a fake ``load_feed_page`` and an in-memory cache (no window, no network)."""

from __future__ import annotations

import asyncio
import importlib.util
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from app.config import app_config
from app.core.home.cache import HomeFeedCache
from app.core.home.loading import FeedResult
from app.core.search.models import SearchVideo

HAS_FLET = importlib.util.find_spec("flet") is not None


def rows(prefix: str, count: int) -> list[dict]:
    return [{"id": f"{prefix}{i}", "title": f"{prefix} {i}", "file": {"id": f"f{i}"}} for i in range(count)]


def feed_result(token: int, prefix: str = "v", count: int = 3, error: str = "") -> FeedResult:
    data = rows(prefix, count)
    items = [SearchVideo(video_id=row["id"], title=row["title"]) for row in data]
    return FeedResult(token=token, items=items, rows=data, error=error)


class _Page:
    def __init__(self):
        self.tasks = []

    def run_task(self, fn, *args):
        self.tasks.append(asyncio.ensure_future(fn(*args)))


@unittest.skipUnless(HAS_FLET, "Flet is not installed in this environment")
class HomeStoreTests(unittest.TestCase):
    def setUp(self):
        self.ui: dict[str, object] = {}
        tmp = tempfile.mkdtemp()
        self.cache = HomeFeedCache(os.path.join(tmp, "home_cache.json"))
        patches = [
            mock.patch.object(app_config, "get_ui_value", lambda key, default=None: self.ui.get(key, default)),
            mock.patch.object(app_config, "set_ui_value", lambda key, value: self.ui.__setitem__(key, value)),
            mock.patch("app.ui.stores.home.shared_cache", lambda: self.cache),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def make(self, *, logged_in: bool = False):
        from app.ui.stores.home import HomeStore

        shell = SimpleNamespace(page=_Page(), state=SimpleNamespace(logged_in=logged_in))
        manager = SimpleNamespace(history=SimpleNamespace(get_records=mock.Mock(return_value={})))
        return HomeStore(shell, manager)

    def test_rows_follow_the_saved_layout(self):
        store = self.make()
        self.assertEqual([row.section.id for row in store.rows], ["subscriptions", "hot_videos", "hot_images"])

    def test_layout_update_is_applied_in_the_current_window_without_restarting(self):
        from app.core.home.feed import load_specs, save_specs

        store = self.make()
        before = store.revision
        store.sync_layout()
        self.assertEqual(store.revision, before)
        save_specs(list(reversed(load_specs())))
        store.sync_layout()
        self.assertEqual(store.revision, before + 1)
        self.assertEqual([row.section.id for row in store.rows], ["hot_images", "hot_videos", "subscriptions"])

    def test_account_row_asks_to_sign_in(self):
        store = self.make(logged_in=False)
        row = store.row("subscriptions")
        asyncio.run(row.reload())
        self.assertTrue(row.state.login_required)
        self.assertTrue(row.state.message)
        self.assertEqual(row.state.cards, [])

    def test_guest_browses_public_rows_without_overwriting_the_signed_in_layout(self):
        from app.core.home.feed import load_specs, save_specs

        store = self.make()
        self.assertEqual([r.section.id for r in store.visible_rows()], ["hot_videos", "hot_images"])
        save_specs([load_specs()[0]])
        store.sync_layout()
        saved = load_specs()
        private, = store.rows
        fallback, = store.visible_rows()
        self.assertTrue(private.feed.tab.needs_login)
        self.assertEqual(fallback.section.id, "hot_videos")
        with mock.patch("app.ui.stores.home.load_feed_page", return_value=feed_result(1)) as load:
            asyncio.run(store.reload_all())
            load.assert_called_once()
            self.assertTrue(fallback.state.cards)
            self.assertFalse(private.state.cards)
        store.shell.state.logged_in = True
        self.assertEqual(store.visible_rows(), [private])
        self.assertEqual(load_specs(), saved)

    def test_cache_miss_fetches_and_shows_cards(self):
        store = self.make()
        row = store.row("hot_videos")

        def fake(manager, kind, params, page, limit, **kwargs):
            return feed_result(kwargs["token"])

        with mock.patch("app.ui.stores.home.load_feed_page", side_effect=fake) as loader:
            asyncio.run(row.reload())
        loader.assert_called_once()
        self.assertEqual([card.key for card in row.state.cards], ["video:v0", "video:v1", "video:v2"])
        self.assertFalse(row.state.loading)
        self.assertEqual(row.state.message, "")
        self.assertIsNotNone(self.cache.get(row.feed.cache_key()))

    def test_fresh_cache_paints_without_the_network(self):
        store = self.make()
        row = store.row("hot_videos")
        self.cache.put(row.feed.cache_key(), rows("c", 2))
        with mock.patch("app.ui.stores.home.load_feed_page") as loader:
            asyncio.run(row.reload())
        loader.assert_not_called()
        self.assertEqual(len(row.state.cards), 2)

    def test_failure_without_cards_offers_retry(self):
        store = self.make()
        row = store.row("hot_videos")

        def fake(manager, kind, params, page, limit, **kwargs):
            return FeedResult(token=kwargs["token"], error="boom")

        with mock.patch("app.ui.stores.home.load_feed_page", side_effect=fake):
            asyncio.run(row.reload())
        self.assertTrue(row.state.retry)
        self.assertIn("boom", row.state.message)

    def test_new_posts_wait_while_cards_are_selected(self):
        store = self.make()
        row = store.row("hot_videos")
        with mock.patch("app.ui.stores.home.load_feed_page", side_effect=lambda *a, **k: feed_result(k["token"])):
            asyncio.run(row.reload())
        row.toggle(row.state.cards[0])
        with mock.patch("app.ui.stores.home.load_feed_page",
                        side_effect=lambda *a, **k: feed_result(k["token"], prefix="n")):
            asyncio.run(row.reload(force=True))
        self.assertTrue(row.state.pending)
        self.assertEqual(row.state.cards[0].key, "video:v0")
        async def finish():
            row.clear_selection()
            await asyncio.gather(*store.shell.page.tasks)

        asyncio.run(finish())
        self.assertFalse(row.state.pending)
        self.assertEqual(set(row.statuses), {"n0", "n1", "n2"})
        self.assertEqual(row.state.cards[0].key, "video:n0")

    def test_folding_is_remembered(self):
        store = self.make()
        row = store.row("hot_images")
        row.set_folded(True)
        self.assertTrue(row.state.collapsed)
        self.assertTrue(self.make().row("hot_images").state.collapsed)

    def test_refresh_reads_visible_iwara_rows_from_one_backend_and_rejects_late_replies(self):
        from threading import Event
        from app.presentation.search.download_status import SearchDownloadStatus as Mark

        store = self.make(logged_in=True)
        first, second = store.row("subscriptions"), store.row("hot_videos")
        first._show(rows("v", 2), 1, "one")
        second._show(rows("v", 3), 1, "two")
        started, release = Event(), Event()

        def delayed(ids):
            started.set()
            release.wait(3)
            return {"v0": {"status": "downloaded"}}

        async def check():
            remote = SimpleNamespace(remote=True, download_states=mock.Mock(return_value={"v1": {"status": "moved"}}))
            store.shell.downloads = SimpleNamespace(manager=remote)
            await store.refresh_statuses()
            remote.download_states.assert_called_once_with(["v0", "v1", "v2"])
            self.assertEqual(first.statuses["v1"], Mark.MOVED)
            self.assertEqual(second.statuses["v1"], Mark.MOVED)
            self.assertNotIn("v2", first.statuses)
            store.manager.history.get_records.assert_not_called()
            remote.download_states.side_effect = delayed
            task = asyncio.create_task(store.refresh_statuses())
            try:
                self.assertTrue(await asyncio.to_thread(started.wait, 2))
                store.shell.downloads.manager = store.manager
                await store.refresh_statuses()
            finally:
                release.set()
                await task
            self.assertEqual(first.statuses["v0"], Mark.NOT_DOWNLOADED)
            self.assertEqual(second.statuses["v1"], Mark.NOT_DOWNLOADED)
            store.manager.history.get_records.assert_called_once_with(["v0", "v1", "v2"])

        asyncio.run(check())

    def test_queueable_uses_selection_first(self):
        store = self.make()
        row = store.row("hot_videos")
        with mock.patch("app.ui.stores.home.load_feed_page", side_effect=lambda *a, **k: feed_result(k["token"])):
            asyncio.run(row.reload())
        self.assertEqual(len(row.queueable()), 3)
        row.toggle(row.state.cards[1])
        self.assertEqual([video.video_id for video in row.queueable()], ["v1"])

    def test_select_all_only_uses_visible_cards_and_keeps_grid_order(self):
        store = self.make()
        row = store.row("hot_videos")
        with mock.patch("app.ui.stores.home.load_feed_page", side_effect=lambda *a, **k: feed_result(k["token"])):
            asyncio.run(row.reload())
        row.select_shown(row.cards[:2])
        self.assertEqual([v.video_id for v in row.queueable()], ["v0", "v1"])
        self.assertNotIn(row.cards[2].key, row.state.selected)
        row._clear()
        self.assertFalse(row.state.selected or row.cards)

    def test_another_account_never_sees_the_old_subscriptions(self):
        store = self.make(logged_in=True)
        row = store.row("subscriptions")
        calls = []

        def fake(manager, kind, params, page, limit, **kwargs):
            calls.append(kind)
            return feed_result(kwargs["token"], prefix="a" if len(calls) == 1 else "b")

        async def scenario():
            with mock.patch("app.ui.stores.home.load_feed_page", side_effect=fake), \
                    mock.patch.object(type(app_config), "username", "alice"):
                store.on_login_changed()  # start-up restores alice
                await asyncio.gather(*store.shell.page.tasks)
                self.assertEqual(row.state.cards[0].key, "video:a0")
                store.on_login_changed()  # alice again (restore): the fresh cache is reused
                await asyncio.gather(*store.shell.page.tasks)
                self.assertEqual(len(calls), 1)
            with mock.patch("app.ui.stores.home.load_feed_page", side_effect=fake), \
                    mock.patch.object(type(app_config), "username", "bob"):
                store.on_login_changed()  # bob signs in
                self.assertEqual(row.state.cards, [])
                await asyncio.gather(*store.shell.page.tasks)

        asyncio.run(scenario())
        self.assertEqual(len(calls), 2)
        self.assertEqual([card.key for card in row.state.cards], ["video:b0", "video:b1", "video:b2"])

    def test_a_fetch_from_before_sign_out_is_dropped(self):
        store = self.make(logged_in=True)
        row = store.row("subscriptions")
        token, _tab, _params = row.feed.begin_fetch()

        async def scenario():
            store.shell.state.logged_in = False
            store.on_login_changed()
            await asyncio.gather(*store.shell.page.tasks)
            row._apply(feed_result(token, prefix="old"))  # the request alice started before signing out

        asyncio.run(scenario())
        self.assertEqual(row.state.cards, [])
        self.assertTrue(row.state.login_required)

    def test_the_address_of_a_row_that_was_taken_off_says_so(self):
        from app.ui.pages.home import media, page

        store = self.make()
        account = SimpleNamespace(state=SimpleNamespace(epoch=0), signed_in=True)
        shell = SimpleNamespace(home=store, media_homes={"jellyfin": store}, media_accounts={"jellyfin": account},
                                state=SimpleNamespace(media_server="jellyfin"))
        with (mock.patch.object(page, "use_shell", lambda: shell), mock.patch.object(media, "use_shell", lambda: shell),
              mock.patch.object(media, "subscribe"), mock.patch.object(media.ft, "use_state", lambda _start: (None, None)),
              mock.patch.object(media.ft, "use_effect"), mock.patch.object(page, "PageFrame") as frame):
            page.HomeBrowse.__wrapped__("gone", "videos")
            media.ShelfPage.__wrapped__("jellyfin_library-gone", "items")
        self.assertEqual(frame.call_count, 2)
        for call in frame.call_args_list:
            note = call.kwargs["body"].content.controls[1].value
            self.assertIn(note, ("This row is no longer on the home page.", "首页已没有这个栏目。",
                                 "この欄はもうホームにありません。"))


class CacheOwnerTests(unittest.TestCase):
    def test_account_entries_follow_their_login(self):
        from app.core.home.cache import OWNER_KEY, owner_id

        cache = HomeFeedCache(os.path.join(tempfile.mkdtemp(), "home_cache.json"))
        cache.put("acct:subscriptions|videos|all", rows("a", 2))
        cache.put("hot_videos|trending|all", rows("h", 2))
        self.assertTrue(cache.claim_account(owner_id("Alice@example.com")))  # unknown owner: not trusted
        cache.put("acct:subscriptions|videos|all", rows("a", 2))
        self.assertFalse(cache.claim_account(owner_id("alice@example.com")))  # same login
        self.assertIsNotNone(cache.get("acct:subscriptions|videos|all"))
        self.assertTrue(cache.claim_account(owner_id("bob")))
        self.assertIsNone(cache.get("acct:subscriptions|videos|all"))
        self.assertIsNotNone(cache.get("hot_videos|trending|all"))
        stored = HomeFeedCache(cache._resolve_path())._load()[OWNER_KEY]["owner"]
        self.assertNotIn("bob", stored)  # a hash, never the login itself
        cache.put("acct:subscriptions|videos|all", rows("b", 1))
        self.assertEqual(cache.clear(), 2)  # Settings → clear: rows only, the owner stays
        self.assertFalse(cache.claim_account(owner_id("bob")))


if __name__ == "__main__":
    unittest.main()
