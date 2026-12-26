"""Source isolation, explicit cross-site searches, and paired NAS compatibility."""
from __future__ import annotations

import asyncio
import importlib.util
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch
from urllib.parse import urlencode

from app.config import app_config
from app.core import hanime1 as h
from app.core.hanime1.catalog import Refinements
from app.core.hanime1.parsing import Detail
from app.core.remote.client import RemoteError
from app.core.search.models import SearchPageResult, SearchVideo
from app.presentation.search import history_entries, options
from app.presentation.search.hanime import match_tag
from app.presentation.settings import groups

HAS_FLET = importlib.util.find_spec("flet") is not None
KEY = "hanime1-42"
URL = h.watch_url(KEY)


def video(key=KEY):
    return SearchVideo(key, "Sample", author_name="Studio", author_username="Studio",
                       source_kind=h.SOURCE, source_url=h.watch_url(key), download_video_id=key,
                       tags=("MMD",), rating="ecchi")


class LinksAndHistory(unittest.TestCase):
    def test_tag_matching_keeps_site_spellings_and_history_collapses_reordered_tags(self):
        self.assertTrue(match_tag("音樂", "音乐"))
        self.assertTrue(match_tag("Motion Anime", " anime"))
        filters = Refinements(("音樂", "中文字幕"), True, "2025 年 2 月", "10 分鐘 +")
        entry = {"scope": "videos", "source": h.SOURCE, "keyword": "", "sort": "daily", "genre": "MMD",
                 **filters.history()}
        reordered = dict(entry, tags="中文字幕\n音樂")
        other = dict(entry, duration="5 分鐘 +")
        iwara = dict(entry, source="iwara")
        rows = history_entries._upsert_search_history([reordered, other, iwara], entry)
        self.assertEqual(len(rows), 3)
        self.assertEqual(Refinements.from_history(rows[0]), filters)
        self.assertEqual(set(rows[2]), {"source", "scope", "keyword", "sort"})
        self.assertIn("音樂 / 中文字幕", history_entries.search_history_label(rows[0]))

    def test_automatic_language_routing_never_crosses_into_hanime(self):
        with patch.object(type(app_config), "search_default_source", h.SOURCE):
            route = options.keyword_route("example", "videos", "oreno3d", pinned=False, auto_routed=True)
        self.assertNotEqual(route[0], h.SOURCE)
        self.assertEqual(options.keyword_route("中文", "videos", h.SOURCE, pinned=False, auto_routed=False), (None, False))
        self.assertEqual(set(k for _, k in options.sort_choices(h.SOURCE, "videos", "")), set(h.SORTS))

    def test_registry_resolves_hosts_without_confusing_search_backends_and_sites(self):
        from app.core import providers

        sample = providers.BrowseSite("example", "Example", "EX", "example")
        hidden = providers.BrowseSite("platform-only", "Hidden", "H", "other", available=lambda: False)
        with patch.dict(providers.BROWSE_SITES, {sample.key: sample, hidden.key: hidden}):
            self.assertIn(sample, providers.choices(enabled_only=True))
            self.assertNotIn(hidden, providers.choices())
            self.assertIs(providers.for_provider(providers.search_provider(sample.key), "ai"), sample)
            self.assertEqual(providers.for_provider("oreno3d", "ai").key, "ai")
            self.assertEqual(providers.for_provider("iwara", "tv").key, "tv")

    def test_settings_and_history_search(self):
        group = groups.find("sites")
        self.assertEqual(groups.search("Hanime1", [(group, "sites")]), [(group, "sites")])
        entry = {"keyword": "Sample", "source": h.SOURCE, "scope": "videos", "sort": "weekly", "genre": "MMD"}
        other = dict(entry, genre="3DCG")
        history = history_entries._upsert_search_history([entry, other], entry)
        self.assertEqual(history_entries._decode_search_history(history), [entry, other])
        self.assertIn("MMD", history_entries.search_history_label(entry))


@unittest.skipUnless(HAS_FLET, "Flet is not installed in this environment")
class SourceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        from app.ui.stores.search import SearchStore

        self.enterContext(patch.multiple(type(app_config), hanime1_enabled=True, search_default_source="iwara",
                                         search_auto_search_enabled=False))
        self.rating = self.enterContext(patch("app.presentation.preferences.current_rating", return_value="all"))
        from app.core.hanime1.parsing import CommentBatch

        # A video page also reads its comments: never from the network here.
        self.enterContext(patch("app.core.hanime1.client.comments", return_value=CommentBatch((), None)))
        self.tasks = []
        page = SimpleNamespace(run_task=lambda fn, *args: self.tasks.append(asyncio.create_task(fn(*args))))
        self.shell = SimpleNamespace(page=page, state=SimpleNamespace(logged_in=True, destination="search"),
                                     refresh_badges=AsyncMock())
        self.manager = SimpleNamespace(history=SimpleNamespace(get_records=lambda ids: {}))
        self.store = SearchStore(self.shell, self.manager)

    async def asyncTearDown(self):
        await asyncio.gather(*self.tasks)

    async def test_nas_import_only_sends_the_checked_sites_and_blocks_an_unsupported_source(self):
        from app.ui.pages.settings.library_import import choose_records

        rows = [{"video_id": "42"}, {"video_id": "ai003", "source_site": "ai"}, {"video_id": KEY}]
        nas = Mock()
        nas.client.info.return_value = {"library_sources": ["tv", "ai", h.SOURCE]}
        page = SimpleNamespace(platform="macos", pop_dialog=Mock())

        def select_hanime(dialog):
            tv, ai, hanime = dialog.content.content.controls[2:5]
            submit = dialog.actions[-1]
            self.assertEqual((tv.value, ai.value, hanime.value), (True, True, False))
            self.assertFalse(hanime.disabled)
            with patch.object(submit, "update") as redraw:
                tv.value = ai.value = False
                ai.on_change(SimpleNamespace(control=ai))
                self.assertTrue(submit.disabled)
                self.assertIn("0", submit.content)
                hanime.value = True
                hanime.on_change(SimpleNamespace(control=hanime))
                self.assertFalse(submit.disabled)
                self.assertIn("1", submit.content)
                self.assertEqual(redraw.call_count, 2)
            submit.on_click(None)

        def select_iwara(dialog):
            hanime = dialog.content.content.controls[4]
            self.assertTrue(hanime.disabled)
            hanime.value = True
            dialog.actions[-1].on_click(None)

        with patch("app.ui.pages.settings.library_import.palette_for", return_value=SimpleNamespace(on_surface_variant="grey")):
            page.show_dialog = select_hanime
            self.assertEqual(await choose_records(page, nas, "NAS", rows), [rows[-1]])
            nas.client.info.return_value = {"downloads": True}
            page.show_dialog = select_iwara
            self.assertEqual(await choose_records(page, nas, "NAS", rows), rows[:2])
            page.show_dialog = lambda dialog: dialog.on_dismiss(None)
            self.assertEqual(await choose_records(page, nas, "NAS", rows), [])
        nas.client.call.assert_not_called()

    async def test_explicit_choice_preserves_iwara_filter_and_resets_browsing_only(self):
        from app.ui import routes
        from app.ui.navigation import ShellNavigator
        from app.ui.shell import Shell
        from app.ui.stores.app_state import AppState

        shell = Shell.__new__(Shell)
        shell.state = AppState()
        shell.page = self.shell.page
        shell.hanime_account = Mock(restore=AsyncMock())
        shell.search = self.store
        shell.search.shell = shell
        shell._return_to = routes.HOME
        shell.navigator = ShellNavigator(shell._on_navigated)
        shell.navigator.switch(routes.LIBRARY)
        shell.navigator.open("/library/entry")
        shell.navigator.switch(routes.HOME)
        shell.navigator.open("/detail/video/42")
        from app.core import providers
        from app.ui.components.site_switcher import _ratings, _sites
        from app.ui.services.site_switches import turn

        shell.details = Mock()
        shell.hanime_home = Mock()
        shell.home = Mock()
        shell.homes = {"iwara": shell.home, h.SOURCE: shell.hanime_home}
        shell.asmr_account = shell.dlsite_account = Mock()
        shell.media_accounts = {}
        shell.state.rating = self.rating.return_value = "general"
        # The class-level setting is a plain attribute in this test, never persisted.
        with patch.dict(app_config.__dict__), patch.object(type(app_config), "hanime1_enabled", False), \
                patch("app.presentation.preferences.set_site"), \
                patch("app.presentation.preferences.current_site", return_value="tv"), \
                patch.object(app_config, "set_ui_value") as save:
            self.assertEqual([item.key for item in _sites(shell, shell.pick_site)], ["site-tv", "site-ai"])
            shell.pick_site(h.SOURCE)
            self.assertFalse(shell.state.hanime or h.enabled())  # only Settings turns a site on
            await turn(shell, providers.BROWSE_SITES[h.SOURCE], True)
            self.assertTrue(h.enabled() and not shell.state.hanime)
            sites, ratings = _sites(shell, shell.pick_site), _ratings(shell)
            self.assertEqual([item.key for item in ratings], ["rating-all", "rating-general", "rating-ecchi"])
            shell.hanime_account.restore.reset_mock()
            next(item for item in sites if item.key == "site-hanime1").on_click(None)
            self.assertTrue(shell.state.hanime)
            self.assertEqual((shell.state.rating, shell.search._filters().rating), ("ecchi", "ecchi"))
            self.assertTrue(shell.search.hanime_available())
            self.assertEqual(_ratings(shell), [])  # always 18+: there is nothing to choose
            shell.hanime_account.restore.assert_called_once()
            self.assertEqual((shell.state.site, shell.state.path, shell.state.can_back), ("tv", "/home", False))
            save.assert_called_once_with("browse_source", h.SOURCE)
            self.assertEqual(shell.navigator.destinations[routes.LIBRARY].path, "/library/entry")
            self.assertEqual(shell.visible_destinations()[:5], routes.PRIMARY)
            shell.navigator.switch(routes.SUBSCRIPTIONS)
            shell.navigator.open("/subscriptions/saves")
            shell.pick_site("tv")
            self.assertFalse(shell.state.hanime)
            self.assertEqual(shell.state.path, "/subscriptions")
            self.assertFalse(shell.state.can_back)
            self.assertEqual((shell.state.rating, shell.search._filters().rating), ("general", "general"))
            self.assertFalse(shell.search.hanime_available())
            shell.details.clear_site.assert_called_once_with(hanime=True)

    async def test_apply_submits_once_and_preserves_the_filter_set_through_paging_and_iwara_site_changes(self):
        store = self.store
        filters = Refinements(("音樂", "中文字幕"), True, "2025 年 2 月", "10 分鐘 +")
        entry = {"source": h.SOURCE, "scope": "videos", "keyword": "name", "sort": "weekly", "genre": "MMD",
                 **filters.history()}
        iwara = {"source": "iwara", "keyword": "other"}

        def search(params, scope, page, *, source, **kwargs):
            self.assertEqual((params.hanime, params.sort, params.genre, source), (filters, "weekly", "MMD", h.SOURCE))
            return SearchPageResult(scope, videos=[video()], current_page=page, next_page=page + 1, last_page=3)

        with patch("app.ui.stores.search.run_search", side_effect=search) as run, \
                patch("app.ui.stores.search_history.record_search", return_value=[entry, iwara]) as remember:
            store.set_options_open(False)
            store.browse_hanime(keyword="name", genre="MMD", sort="weekly", filters=filters)
            await asyncio.gather(*self.tasks)
            remember.assert_called_once_with("name", h.SOURCE, "videos", "weekly", "MMD", filters)
            self.assertEqual(run.call_count, 1)
            self.assertTrue(store.state.options_open)
            self.assertEqual(store.recent(), [entry])
            await store.next_page()
            scroll = store.scroll_key
            store.set_source("iwara")
            self.assertFalse(store.state.options_open)
            self.assertEqual(store.recent(), [iwara])
            await store.rerun()
            store.set_source(h.SOURCE)
            self.assertEqual((store.state.current_page, store.state.hanime, store.scroll_key), (1, filters, scroll))
            self.assertEqual(run.call_count, 2)
            await store.previous_page()
            self.assertEqual(run.call_args.args[2], 0)
            remember.assert_called_once()

    async def test_a_late_nas_reply_cannot_change_local_download_marks(self):
        from threading import Event

        from app.presentation.search.download_status import SearchDownloadStatus

        started, release = Event(), Event()

        def slow_reply(ids):
            started.set()
            release.wait(5)
            return {KEY: {"status": "downloaded"}}

        nas = SimpleNamespace(remote=True, download_states=slow_reply)
        self.shell.downloads = SimpleNamespace(manager=nas)
        self.store.cards = [SimpleNamespace(history_id=KEY)]
        pending = asyncio.create_task(self.store.refresh_statuses())
        try:
            self.assertTrue(await asyncio.to_thread(started.wait, 5))
            self.shell.downloads.manager = self.manager
            await self.store.refresh_statuses()
        finally:
            release.set()
            await pending
        self.assertEqual(self.store.statuses, {KEY: SearchDownloadStatus.NOT_DOWNLOADED})

    async def test_iwara_ai_does_not_run_an_oreno3d_query_after_leaving_hanime(self):
        with patch.object(options, "oreno3d_available", return_value=True) as allowed:
            self.store.set_source("oreno3d")
            self.store.set_source(h.SOURCE)
            self.store.set_source("oreno3d")
            allowed.return_value = False
            await self.store.rerun()
            self.assertEqual(self.store.state.source, "iwara")
            self.assertEqual(self.store.iwara_source, "iwara")

    async def test_switch_restores_keyword_page_filters_and_cards_not_selection(self):
        store = self.store
        calls = []

        def search(filters, scope, page, *, source, **kwargs):
            calls.append((source, filters.keyword, page))
            row = video() if source == h.SOURCE else SearchVideo("42", "Iwara", download_video_id="42")
            return SearchPageResult(scope=scope, videos=[row], current_page=page, last_page=3, next_page=page + 1)

        with patch("app.ui.stores.search.run_search", side_effect=search):
            store.set_keyword("one")
            await store.search(record=False)
            await store.next_page()
            store.select_all()
            store.set_source(h.SOURCE)
            self.assertEqual((store.state.keyword, store.state.selected, store.cards), ("", frozenset(), []))
            store.set_keyword("two")
            store.set_genre("MMD")
            store.set_sort("weekly")
            await store.search(record=False)
            self.assertEqual(store.cards[0].history_id, KEY)
            store.set_source("iwara")
            self.assertEqual((store.state.keyword, store.state.current_page, store.cards[0].history_id), ("one", 1, "42"))
            store.set_source(h.SOURCE)
            self.assertEqual((store.state.keyword, store.state.genre, store.state.sort), ("two", "MMD", "weekly"))
            self.assertEqual(store.cards[0].history_id, KEY)
            self.assertEqual(calls, [("iwara", "one", 0), ("iwara", "one", 1), (h.SOURCE, "two", 0)])
            self.rating.return_value = "general"
            await store.rerun()
            self.assertFalse(store.hanime_available())
            self.assertEqual(store.state.source, "iwara")
            self.assertNotIn("video:" + KEY, store.items)

    async def test_pasted_category_link_restores_only_editable_conditions_and_rejects_cross_site_links(self):
        url = h.ROOT + "/search?" + urlencode({"query": "Sea", "genre": "MMD", "sort": h.SORTS["weekly"],
                                              "tags[]": ["音樂", "中文字幕"], "broad": "on", "duration": "5 分鐘 +",
                                              "date": "2025 年", "page": "9", "tracking": "private"}, doseq=True)
        store = self.store
        with patch("app.ui.stores.search.run_search", return_value=SearchPageResult("videos")) as run, \
                patch("app.ui.stores.search_history.record_search", return_value=[]) as remember, \
                patch("app.ui.services.notify.notice"):
            store.set_keyword(url)
            await store.search()
            store.set_source(h.SOURCE)
            store.set_keyword("https://www.iwara.ai/video/42?tracking=private")
            await store.search()
            run.assert_not_called()
            remember.assert_not_called()
            store.set_options_open(False)
            store.set_keyword(url)
            await store.search()
            self.assertTrue(store.state.options_open)
            filters = Refinements(("音樂", "中文字幕"), True, "2025 年", "5 分鐘 +")
            remember.assert_called_once_with("Sea", h.SOURCE, "videos", "weekly", "MMD", filters)
            run.assert_called_once()
            self.assertEqual((run.call_args.args[0].hanime, run.call_args.args[2]), (filters, 0))
            store.set_keyword(URL)
            await store.search()
            self.assertEqual((store.state.hanime, store.state.genre, store.state.sort), (Refinements(), "", "date"))

    async def test_only_explicit_cross_site_search_forwards_a_creator_name(self):
        with patch("app.ui.stores.search.run_search", return_value=SearchPageResult("videos")) as run, \
                patch("app.ui.stores.search_history.record_search", return_value=[]) as record, \
                patch("app.ui.services.notify.notice"):
            self.store.set_keyword(URL + "&tracking=private")
            await self.store.search()
            run.assert_not_called()
            self.store.search_for(h.SOURCE, "Studio")
            await asyncio.gather(*self.tasks)
            self.assertEqual(run.call_args.kwargs["source"], h.SOURCE)
            self.assertEqual(run.call_args.args[0].keyword, "Studio")
            self.store.set_keyword(URL + "&tracking=private")
            await self.store.search()
            self.assertEqual(record.call_args.args[0], URL)

    async def test_remount_joins_the_same_detail_request_after_first_widget_cancels(self):
        from app.ui.stores.detail import DetailStore

        entered, resume = threading.Event(), threading.Event()
        model = DetailStore(self.shell, self.manager).model("video", KEY)

        def slow(_key):
            entered.set()
            resume.wait(3)
            return Detail(video(), "Example", {"720": "example"}, [], [])

        with patch("app.core.hanime1.client.detail", side_effect=slow) as read:
            first = asyncio.create_task(model.start())
            try:
                self.assertTrue(await asyncio.to_thread(entered.wait, 2))
                first.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await first
                second = asyncio.create_task(model.start())
            finally:
                resume.set()
            await second
            read.assert_called_once_with(KEY)
        self.assertTrue(model.can_play)
        self.assertFalse(model.state.loading)

    async def test_sfw_and_disabled_sources_do_not_open_a_cached_detail_link(self):
        from app.ui.stores.detail import DetailStore

        details = DetailStore(self.shell, self.manager)
        local = details.model("video", "42")
        item = details.model("video", KEY)
        details.remember(video())
        self.rating.return_value = "general"
        with patch("app.core.hanime1.client.detail") as read:
            await item.start(video())
            self.rating.return_value = "all"
            with patch.object(app_config, "hanime1_enabled", False):
                await item.start(video())
            read.assert_not_called()
        self.assertIsNone(item.state.video)
        details.clear_site(hanime=True)
        self.assertNotIn(KEY, details.previews)
        self.assertIs(local, details.model("video", "42"))
        self.assertIsNot(item, details.model("video", KEY))

    async def test_detail_calls_no_iwara_endpoint_even_when_signed_in(self):
        from app.ui.stores.detail import DetailStore

        manager = Mock()
        model = DetailStore(self.shell, manager).model("video", KEY)
        other = video("hanime1-48")
        result = Detail(video(), "Example", {"720": "example"}, [other], [other, video("hanime1-50")],
                        comment_count=1)
        from app.core.hanime1.parsing import Comment, CommentBatch

        comment = Comment("1", "Rin", "1天前", "Nice", replies=1)
        with patch("app.core.hanime1.client.detail", return_value=result), \
                patch("app.core.hanime1.client.comments", return_value=CommentBatch((comment,), None)) as comments, \
                patch("app.core.hanime1.client.replies", return_value=(Comment("2", "Ao", "", "Thanks"),)):
            await model.start()
            await model.open_comments()
            await model.load_comment_page(0)
            await model.load_replies("1")
            await model.load_recent("all")
            await model.toggle_like()
        self.assertEqual(manager.mock_calls, [])
        comments.assert_called_once_with(KEY, 0)  # the site's own comments, fetched once
        self.assertEqual([c.body for c in model.state.comment_page.rows], ["Nice"])
        self.assertEqual([c.body for c in model.state.replies["1"].rows], ["Thanks"])
        self.assertEqual((model.page_url, model.description(), model.quality()), (h.visit_url(URL), "Example", "720p"))
        self.assertTrue(model.can_play)
        self.assertEqual([c.history_id for c in model.state.recent], ["hanime1-48"])
        self.assertEqual([c.history_id for c in model.state.related], ["hanime1-50"])

    async def test_library_menu_and_detail_use_the_record_site_instead_of_the_current_site(self):
        from app.core import site
        from app.core.download.locations import FileLocation
        from app.presentation.history import library
        from app.presentation.media import video_actions as actions
        from app.ui.components.video_actions import VideoMenu
        from app.ui.stores.detail import DetailStore

        from app.ui.stores.app_state import AppState
        from app.ui.stores.bookmarks import BookmarkStores

        self.shell.state = AppState(provider="iwara", site="tv")
        self.shell.bookmarks = BookmarkStores(self.shell, self.manager, None)
        self.addCleanup(self.shell.bookmarks.close)
        self.shell.caps = SimpleNamespace(downloads=True, open_downloads=True, external_player=False, save_to_device=False)
        self.shell.downloads = SimpleNamespace(manager=self.manager)
        self.shell.search = self.store
        item = {"video_id": "42", "source_site": "ai", "title": "Example"}
        menu = VideoMenu(self.shell, scope="library", item_for=lambda c: library.record_video(item), download=False)
        with patch.object(actions, "record_location", return_value=FileLocation()), \
                patch.object(site, "current_site", return_value="tv"), patch("app.ui.stores.detail.load_detail"):
            choices = {a.id: a.value for a in await menu.actions(library.record_card(item))}
            self.assertEqual(choices[actions.COPY_LINK], "https://www.iwara.ai/video/42")
            self.assertNotIn(actions.BOOKMARK, choices)
            model = DetailStore(self.shell, self.manager).model("video", "42")
            await model.start(library.record_video(item))
            self.assertEqual((model.site, model.page_url), ("ai", choices[actions.COPY_LINK]))
            self.rating.return_value = "general"
            item = {"video_id": KEY, "title": "Example", "author": "Studio"}
            choices = {a.id: a.value for a in await menu.actions(library.record_card(item))}
            self.assertEqual(choices[actions.COPY_LINK], h.visit_url(URL))
            self.assertFalse({actions.PLAY, actions.DETAIL, actions.AUTHOR_PAGE} & choices.keys())

    async def test_nas_without_capability_receives_no_links_or_selections(self):
        from app.ui.services.downloads import DownloadService

        manager = Mock(remote=True)
        service = DownloadService(self.shell, manager)
        service._notice = Mock()
        manager.client.info.return_value = {"downloads": True}
        self.assertFalse(await service.submit_links(URL, rule_id=""))
        self.assertEqual((await service.stage_videos([video()], rule_id="", label="a"))["staged"], 0)
        items = [{"kind": "video", "data": video()}]
        self.assertEqual((await service.stage_search_selection(items, rule_id=""))["staged"], 0)
        manager.client.info.side_effect = RemoteError("offline")
        self.assertFalse(await service.submit_links(URL, rule_id=""))
        manager.add_url.assert_not_called()
        manager.preview_videos.assert_not_called()
        manager.preview_selection.assert_not_called()
        manager.listing_kind.assert_not_called()

    async def test_nas_receives_one_canonical_url_after_positive_capability_check(self):
        from app.ui.services.downloads import DownloadService

        manager = Mock(remote=True)
        service = DownloadService(self.shell, manager)
        service._notice = Mock()
        manager.client.info.return_value = {"downloads": True, "hanime1": True}
        manager.listing_kind.return_value = ""
        service.rule_payload = Mock(return_value={"download_video_file": True})
        self.assertTrue(await service.submit_links(URL + "&tracking=private\n" + URL, rule_id=""))
        manager.add_url.assert_called_once_with(URL, rule_id="")
        manager.add_url_mark_downloaded.assert_not_called()
