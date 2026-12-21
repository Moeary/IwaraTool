"""Home browsing uses public and account requests independently, without mutating Search."""
from __future__ import annotations

import asyncio
import importlib.util
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from app.config import app_config
from app.core import hanime1
from app.core.search.models import SearchPageResult, SearchVideo
from app.core.search.personal import CollectionPage


def video(n: int):
    key = f"hanime1-{n}"
    return SearchVideo(key, f"Video {n}", source_kind=hanime1.SOURCE, source_url=hanime1.watch_url(key),
                       download_video_id=key, rating="ecchi")


@unittest.skipUnless(importlib.util.find_spec("flet"), "Flet is not installed")
class HanimeHomeTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        from app.ui.layout import LayoutState
        from app.ui.stores.hanime_home import HanimeHomeStore

        self.values = {}
        self.enterContext(patch.object(app_config, "get_ui_value", side_effect=self.values.get))
        self.enterContext(patch.object(app_config, "set_ui_value", side_effect=self.values.__setitem__))
        self.enterContext(patch.object(hanime1, "enabled", return_value=True))
        self.session = SimpleNamespace(state=SimpleNamespace(epoch=1), allowed=True, signed_in=True,
                                       call=AsyncMock(return_value=CollectionPage([video(1)])))
        self.tasks = []
        page = SimpleNamespace(run_task=lambda fn, *args: self.tasks.append(asyncio.create_task(fn(*args))))
        state = SimpleNamespace(hanime=True, layout=LayoutState(1300, 860), cover_size=224)
        self.shell = SimpleNamespace(state=state, page=page, caps=SimpleNamespace(desktop=True),
                                     hanime_account=self.session, search=Mock(), open=Mock())
        manager = SimpleNamespace(remote=False, history=SimpleNamespace(get_records=lambda ids: {}))
        self.client = self.enterContext(patch("app.core.hanime1.client.search",
            return_value=SearchPageResult("videos", videos=[video(i) for i in range(2, 24)])))
        self.store = HanimeHomeStore(self.shell, manager)
        self.private, self.latest, self.ranks = self.store.rows

    async def asyncTearDown(self):
        await asyncio.gather(*self.tasks)

    async def test_independent_cache_and_badges_leave_the_search_box_and_private_disk_cache_alone(self):
        from app.ui.pages.home.page import _queueable, _shown

        with patch("app.core.home.cache.HomeFeedCache.put") as store:
            await self.store.reload_all()
            await self.store.reload_all()
            store.assert_not_called()
        self.assertEqual(self.client.call_count, 2)
        self.session.call.assert_awaited_once()
        self.assertEqual(len(self.private.cards), 1)
        self.assertFalse(self.values)
        self.assertFalse(self.shell.search.mock_calls)
        shown = _shown(self.shell, self.latest)
        self.assertLess(len(shown), len(self.latest.cards))
        self.assertEqual([v.video_id for v in _queueable(self.shell, self.latest)], [c.history_id for c in shown])
        self.latest.toggle(shown[-1])
        self.assertEqual([v.video_id for v in _queueable(self.shell, self.latest)], [shown[-1].history_id])
        await self.store.reload_all(force=True)
        self.assertEqual(self.client.call_count, 4)
        self.assertEqual(self.session.call.await_count, 2)

    async def test_one_nas_query_for_all_visible_shelves_and_no_stale_reply_on_same_connection(self):
        from threading import Event
        from app.presentation.search.download_status import SearchDownloadStatus as Mark

        mark = {"hanime1-2": {"status": "downloaded"}}
        nas = SimpleNamespace(remote=True, download_states=Mock(return_value=mark))
        self.shell.downloads = SimpleNamespace(manager=nas)
        await self.store.reload_all()
        nas.download_states.assert_called_once()
        ids, = nas.download_states.call_args.args
        self.assertEqual(len(ids), len(set(ids)))
        for row in (self.latest, self.ranks):
            self.assertEqual(row.statuses["hanime1-2"], Mark.DOWNLOADED)
        started, release = Event(), Event()

        def slow(_ids):
            started.set()
            release.wait(3)
            return mark

        nas.download_states.side_effect = slow
        old = asyncio.create_task(self.store.refresh_statuses())
        try:
            self.assertTrue(await asyncio.to_thread(started.wait, 2))
            nas.download_states.side_effect = None
            nas.download_states.return_value = {}
            await self.store.refresh_statuses()
        finally:
            release.set()
            await old
        self.assertEqual(self.latest.statuses["hanime1-2"], Mark.NOT_DOWNLOADED)

    async def test_guest_gets_public_videos_even_with_only_the_private_row_enabled(self):
        from app.presentation.home import hanime as layout

        with patch.object(layout, "load_specs", return_value=[layout.RowSpec("only", layout.UPDATES)]):
            self.store.rebuild()
        private, = self.store.rows
        self.session.signed_in = False
        fallback, = self.store.visible_rows()
        await self.store.reload_all()
        self.session.call.assert_not_awaited()
        self.assertTrue(fallback.cards)
        self.assertFalse(self.values)
        self.session.signed_in = True
        self.assertEqual(self.store.visible_rows(), [private])
        self.store.close()
        self.assertFalse(fallback.cards)

    async def test_signed_out_and_failed_private_request_do_not_break_public_rows(self):
        self.session.signed_in = False
        await self.store.reload_all()
        self.session.call.assert_not_awaited()
        self.assertEqual(self.store.visible_rows(), [self.latest, self.ranks])
        self.assertFalse(self.private.state.login_required)
        self.assertTrue(self.latest.cards and self.ranks.cards)
        self.session.signed_in = True
        self.session.call.side_effect = hanime1.HanimeError("Offline")
        await self.store.reload_all()
        self.assertTrue(self.private.state.retry)
        self.session.call.side_effect = None
        await self.private.reload(True)
        self.assertTrue(self.private.cards)
        self.assertEqual(self.client.call_count, 2)

    async def test_logout_discards_private_response_and_pending_selection(self):
        started, release = asyncio.Event(), asyncio.Event()

        async def slow(*args):
            started.set()
            await release.wait()
            return CollectionPage([video(7)])

        await self.private.reload()
        self.private.toggle(self.private.cards[0])
        self.session.call.side_effect = slow
        task = asyncio.create_task(self.private.reload(force=True))
        await started.wait()
        self.session.state.epoch += 1
        self.session.signed_in = False
        self.store.clear_private()
        release.set()
        await task
        self.assertFalse(self.private.cards or self.private.videos or self.private.state.selected)
        self.assertFalse(self.private.state.busy or self.private.state.pending)

    async def test_old_chart_cannot_replace_newer_choice_or_leak_after_switch(self):
        started, release = asyncio.Event(), asyncio.Event()

        async def reply(_epoch):
            if self.ranks.feed.tab.sort == "daily":
                started.set()
                await release.wait()
                return [video(1)]
            return [video(2)]

        with patch.object(self.ranks, "_load", side_effect=reply):
            late = asyncio.create_task(self.ranks.reload())
            await started.wait()
            self.ranks.select_tab("weekly")
            await self.tasks[-1]
            release.set()
            await late
        self.assertEqual([c.history_id for c in self.ranks.cards], ["hanime1-2"])
        self.assertEqual(self.values["home_tab_hanime1_rankings_v1"], "weekly")
        self.store.pause()
        self.shell.state.hanime = False
        await self.store.reload_all(force=True)
        self.client.assert_not_called()
        self.session.call.assert_not_awaited()

    async def test_pending_refresh_is_delivered_after_selection_ends(self):
        await self.private.reload()
        self.private.toggle(self.private.cards[0])
        self.session.call.return_value = CollectionPage([video(9)])
        await self.private.reload(force=True)
        self.assertTrue(self.private.state.pending)
        self.assertEqual(self.private.cards[0].history_id, "hanime1-1")
        self.private.clear_selection()
        self.assertEqual(self.private.cards[0].history_id, "hanime1-9")
        self.assertFalse(self.private.state.pending)

    async def test_more_opens_correct_page_and_does_not_reuse_search_filters(self):
        from app.ui.pages.home.page import show_more

        updates = Mock(key=(1, "updates", "Studio"))
        self.shell.hanime_feeds = {"updates": updates}
        self.shell.open_search = lambda run, options_open=None: (run(), self.shell.open("/search"))
        show_more(self.shell, self.private)
        self.shell.open.assert_called_with("/subscriptions")
        updates.clear.assert_called_once()
        self.ranks.select_tab("monthly")
        show_more(self.shell, self.ranks)
        self.shell.search.browse_hanime.assert_called_once_with(keyword="", genre="", sort="monthly")
        self.shell.open.assert_called_with("/search")
