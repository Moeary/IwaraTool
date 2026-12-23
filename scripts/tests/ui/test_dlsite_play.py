"""DLsite Play in a window: its sign-in, Home, Search, a work's page and the audio queue (a made-up site)."""
from __future__ import annotations

import asyncio
import importlib.util
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from app.config import app_config
from app.core import dlsite, works
from app.core.dlsite import client, media, purchases
from app.core.play_history import PlayHistory
from app.ui.platform.capabilities import Capabilities
from core.dlsite_fixtures import MUSIC, OLD, SID, VOICE, Site, hashed
from scripts.tests.ui.hanime_fixtures import sign_out_while_saving

HAS_FLET = importlib.util.find_spec("flet") is not None
WORK, TRACK = f"dlsite-{VOICE}", f"dlsite-{VOICE}-{hashed(1)}"


@unittest.skipUnless(HAS_FLET, "Flet required")
class PlayCase(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from app.ui.stores.app_state import AppState
        from app.ui.stores.audio import AudioSession
        from app.ui.stores.dlsite_account import DlsiteSession
        from app.ui.stores.works import Works
        from app.ui.stores.works_home import DlsiteHomeStore

        self.site = Site()
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)  # (subtitles may still be loading)
        self.addCleanup(folder.cleanup)
        self.vault = SimpleNamespace(set=AsyncMock(), get=AsyncMock(return_value=""), remove=AsyncMock())
        self.enterContext(patch.dict(app_config.__dict__))  # what a test sets goes with it
        self.enterContext(patch.multiple(type(app_config), dlsite_enabled=True, dlsite_remembered=False,
                                         play_history_enabled=True, play_history_off_sites="", audio_restore_queue=True))
        self.enterContext(patch("app.presentation.preferences.current_rating", return_value="all"))
        self.enterContext(patch("app.ui.stores.dlsite_account._storage", return_value=self.vault))
        self.enterContext(patch("app.ui.stores.dlsite_account._options", return_value={}))
        self.notice = self.enterContext(patch("app.ui.stores.dlsite_account.notice"))
        for module in (client, media):
            self.enterContext(patch.object(module, "session", lambda _kind="pages": self.site))
        self.addCleanup(client.set_account, None)
        client.set_account(None)
        history = PlayHistory(str(Path(folder.name) / "history.db"))

        async def recent(**kwargs):
            return history.recent(**kwargs)

        self.tasks = []
        self.shell = shell = SimpleNamespace(
            loop=asyncio.get_running_loop(), caps=Capabilities("macos"), state=AppState(provider="dlsite"),
            page=SimpleNamespace(web=False, run_task=lambda fn, *args: self.tasks.append(asyncio.ensure_future(fn(*args)))),
            bookmarks=Mock(), hanime_account=None,
            play_history=SimpleNamespace(core=history, recent=recent, started=Mock(), stopped=Mock(), progress=Mock()),
            progress=SimpleNamespace(resume_position=AsyncMock(return_value=0)), search=Mock(), downloads=SimpleNamespace(manager=SimpleNamespace(history=Mock())), stop_mini=Mock())
        shell.dlsite_account = self.session = DlsiteSession(shell)
        self.addCleanup(self.session.close)
        shell.works = Works(shell, None)
        shell.audio = AudioSession(shell, None)
        shell.dlsite_home = self.home = DlsiteHomeStore(shell, shell.downloads.manager)

    async def settle(self):
        for _ in range(8):
            await asyncio.sleep(0)
            while self.tasks:
                await self.tasks.pop(0)

    async def sign_in(self, remember=False):
        self.assertTrue(await self.session.sign_in(SID, remember))
        await self.settle()


class SessionTests(PlayCase):
    async def test_only_the_session_cookie_is_kept_and_only_when_asked(self):
        self.assertTrue(await self.session.sign_in(f"Cookie: a=b; __DLsite_SID={SID}", False))
        self.assertEqual((self.shell.state.dlsite_signed_in, self.session.state.remembered), (True, False))
        self.vault.set.assert_not_awaited()
        await self.session.sign_out()
        self.assertFalse(self.shell.state.dlsite_signed_in or client.signed_in())
        self.assertTrue(await self.session.sign_in(SID, True))
        self.assertEqual(client.Account.from_storage(self.vault.set.await_args.args[1]).sid, SID)
        self.assertTrue(app_config.dlsite_remembered)
        await self.session.sign_out()
        self.vault.remove.assert_awaited_once()
        self.assertFalse(app_config.dlsite_remembered)

    async def test_signing_out_while_the_sign_in_is_being_saved_forgets_it(self):
        await sign_out_while_saving(self.vault, lambda: self.session.sign_in(SID, True), self.session.sign_out)
        self.vault.remove.assert_awaited_once()
        self.assertFalse(app_config.dlsite_remembered or self.session.state.remembered or self.session.saved_login)
        self.notice.assert_not_called()

    async def test_a_guests_cookie_is_refused(self):
        self.assertFalse(await self.session.sign_in("z" * 26, True))
        self.assertTrue(self.session.state.error)
        self.vault.set.assert_not_awaited()

    async def test_a_kept_sign_in_comes_back_once_and_later_when_the_site_was_out_of_reach(self):
        app_config.dlsite_remembered = True
        self.vault.get.return_value = client.Account(SID).for_storage()
        with patch.object(client, "verify", side_effect=dlsite.DlsiteError("offline")):
            self.assertFalse(await self.session.ready())
        self.assertEqual((self.session.state.error, app_config.dlsite_remembered), ("offline", True))
        self.assertEqual(await asyncio.gather(self.session.ready(), self.session.ready()), [True, True])
        self.assertEqual(self.site.paths().count("/api/authorize"), 1)
        self.assertTrue(self.session.state.remembered)

    async def test_a_kept_sign_in_the_site_has_ended_is_forgotten(self):
        app_config.dlsite_remembered = True
        self.vault.get.return_value = client.Account(SID).for_storage()
        self.site.signed_in = False
        await self.session.restore()
        self.vault.remove.assert_awaited_once()
        self.assertFalse(app_config.dlsite_remembered or self.session.signed_in)
        self.assertTrue(self.session.state.error)

    async def test_a_session_that_ends_under_any_read_signs_the_window_out(self):
        await self.sign_in(remember=True)
        epoch = self.session.state.epoch
        self.shell.search.reset_mock()
        self.site.signed_in = False
        with self.assertRaises(dlsite.SignInRequired):  # not through the session: a track's address, a search
            await asyncio.to_thread(purchases.library, refresh=True)
        await self.settle()
        self.assertGreater(self.session.state.epoch, epoch)
        self.assertFalse(self.shell.state.dlsite_signed_in or app_config.dlsite_remembered)
        self.shell.search.account_changed.assert_called_once_with("dlsite")
        self.notice.assert_called_once()

    async def test_turning_the_site_off_keeps_the_saved_sign_in_for_later(self):
        await self.sign_in(remember=True)
        app_config.dlsite_enabled = False
        self.session.turned_off()
        self.vault.remove.assert_not_awaited()
        self.assertFalse(client.signed_in())
        app_config.dlsite_enabled = True
        self.vault.get.return_value = client.Account(SID).for_storage()
        self.assertTrue(await self.session.ready())


class HomeTests(PlayCase):
    def shown(self):
        return {row.section.id: [card.history_id or card.cover_key for card in row.state.cards] for row in self.home.rows}

    async def test_nothing_is_asked_before_the_sign_in_and_the_purchases_show_after_it(self):
        await self.home.reload_all()
        self.assertEqual(self.site.calls, [])
        await self.sign_in()
        await self.home.reload_all()
        self.assertEqual(self.shown()["dlsite_bought"], [WORK, f"dlsite-{MUSIC}", f"dlsite-{OLD}"])
        self.assertEqual(self.site.paths().count("/api/v4/content/sales"), 1)  # one reading for every row
        self.assertEqual((self.session.state.works, self.session.state.total), (3, 4))

    async def test_a_work_played_here_leaves_the_row_of_unplayed_ones(self):
        self.shell.play_history.core.started(WORK, "dlsite", title="x")
        await self.sign_in()
        await self.home.reload_all()
        self.assertEqual(sorted(self.shown()["dlsite_unplayed"]), sorted([f"dlsite-{MUSIC}", f"dlsite-{OLD}"]))
        app_config.play_history_enabled = False  # no history, no such row
        self.home.sync_layout()  # (the history's settings call it)
        self.assertEqual([row.section.id for row in self.home.rows], ["dlsite_bought", "dlsite_random"])
        await self.home.reload_all()
        self.assertEqual(len(self.shown()["dlsite_random"]), 3)

    async def test_signing_out_empties_the_rows(self):
        await self.sign_in()
        await self.home.reload_all()
        await self.session.sign_out()
        await self.settle()
        self.assertEqual({key: cards for key, cards in self.shown().items() if cards}, {})


class CardTests(PlayCase):
    """A work found in Search or in a list: it opens, plays and can be saved; nothing offers to download it."""

    async def asyncSetUp(self):
        from app.presentation.media.cards import video_card
        from app.ui.stores.bookmarks import BookmarkStores

        await super().asyncSetUp()
        self.shell.bookmarks = BookmarkStores(self.shell, None, None)
        self.addCleanup(self.shell.bookmarks.close)
        self.shell.downloads.page_action = Mock(return_value=("Download", False))
        self.shell.downloads.manager.history.get_record.return_value = None
        self.shell.open = Mock()
        self.shell.details = SimpleNamespace(remember=Mock())
        await self.sign_in()
        self.video = next(work for work in purchases.library().works if work.code == VOICE).search_video()
        self.card = video_card(self.video)

    async def test_a_card_is_known_by_the_works_key(self):
        self.assertEqual((self.card.history_id, self.card.selectable), (WORK, False))

    async def test_the_menu_opens_plays_and_saves_but_does_not_download(self):
        from app.presentation.media import video_actions as va
        from app.ui.components.video_actions import VideoMenu

        menu = VideoMenu(self.shell, scope="search", item_for=lambda _card: self.video)
        actions = {action.id: action for action in await menu.actions(self.card)}
        self.assertEqual(list(actions), [va.DETAIL, va.PLAY, va.BOOKMARK, va.OPEN_BROWSER, va.COPY_LINK, va.AUTHOR_PAGE])
        await menu.run(self.card, actions[va.DETAIL])
        self.shell.open.assert_called_once_with(f"/detail/video/{WORK}")
        self.assertFalse(await menu.choose_player(self.card))
        self.shell.downloads.page_action.assert_not_called()
        self.shell.downloads.manager.history.get_record.assert_not_called()  # (a paired NAS would be asked)
        self.video.raw["dlsite"]["playable"] = False  # its page and the saves stay; the site does not play it
        self.assertEqual([action.id for action in await menu.actions(self.card)],
                         [va.DETAIL, va.BOOKMARK, va.OPEN_BROWSER, va.COPY_LINK, va.AUTHOR_PAGE])

    async def test_a_saved_work_can_be_selected_to_remove_it_only(self):
        from app.ui.components import selection_bar as bar

        local = self.shell.bookmarks.current
        self.assertTrue(await local.change(self.video, True))
        await local.visit_saved()
        card, = local.saved.cards
        self.assertEqual((card.history_id, card.selectable), (WORK, True))
        local.saved.toggle(card)
        selected = local.saved.state.selected
        self.assertEqual([video.video_id for video in bar.selected_videos(local, local.saved)], [WORK])
        self.assertFalse(bar.downloads(local.saved, selected))
        self.assertTrue(bar.downloads(SimpleNamespace(items={"a": SimpleNamespace(video_id="iwara1")}), {"a"}))

    async def test_a_followed_circles_works_come_and_go_with_the_account(self):
        from app.core.dlsite.search import followed_works

        local, circle = self.shell.bookmarks.current, f"circle:{self.video.author_name}"
        self.assertTrue(await local.change(circle, True))
        await local.visit_creator(circle, followed_works)
        self.assertEqual([card.history_id for card in local.creator.cards], [WORK])
        key = local.creator_key(circle)
        await self.session.sign_out()
        self.assertEqual((local.creator.cards, local.state.index.creators), ([], (circle,)))
        self.assertNotEqual(local.creator_key(circle), key)  # the page reads the list again, for whoever signs in
        await self.sign_in()
        reading, answer = threading.Event(), threading.Event()

        def slow(*args):
            found = followed_works(*args)
            reading.set()
            answer.wait(3)
            return found

        late = asyncio.create_task(local.visit_creator(circle, slow))
        self.assertTrue(await asyncio.to_thread(reading.wait, 2))
        await self.session.sign_out()
        answer.set()
        await late
        self.assertEqual(local.creator.cards, [])

    async def test_no_download_state_is_looked_up_for_a_work(self):
        from app.ui.stores.video_list import refresh_marks

        grid = SimpleNamespace(cards=[self.card], _generation=1, statuses={}, state=SimpleNamespace(revision=0))
        with patch("app.ui.stores.video_list.query_download_statuses") as query:
            await refresh_marks(self.shell, None, [grid])
        query.assert_not_called()


class PlayingTests(PlayCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.asked = []

        def source(_manager, key, _site="", quality=None):
            self.asked.append((key, quality))
            return SimpleNamespace(url=f"http://127.0.0.1/{key}", proxied=True, local=False)

        self.enterContext(patch("app.ui.components.player.resolve_source", side_effect=source))
        self.released = self.enterContext(patch("app.ui.components.player.release"))
        self.enterContext(patch("app.ui.components.player._pause_all", new_callable=AsyncMock))
        self.enterContext(patch("app.core.remote.connection.active", return_value=None))
        for name in ("_register", "_sync_volume"):
            self.enterContext(patch.object(type(self.shell.audio), name))

    async def play(self):
        await self.sign_in()
        model = self.shell.works.model(WORK)
        await model.start()
        await self.shell.audio.play(model.state.work, model.state.nodes)
        return model

    async def test_a_work_streams_its_tracks_without_looking_for_copies(self):
        model = await self.play()
        self.assertEqual((model.key, model.site.key, model.state.work.code), (WORK, "dlsite", VOICE))
        self.assertEqual([key for key, _quality in self.asked], [TRACK, f"dlsite-{VOICE}-{hashed(3)}"])
        self.assertEqual({quality for _key, quality in self.asked}, {""})
        self.assertIs(self.shell.works.model(TRACK), model)  # a file's key opens its work

    async def test_signing_out_stops_the_queue_and_forgets_the_work(self):
        await self.play()
        await self.session.sign_out()
        self.assertFalse(self.shell.audio.active)
        self.assertEqual(self.released.call_count, 2)
        self.assertIsNone(self.shell.works.model(WORK).state.work)

    async def test_signing_out_stops_a_queue_still_being_prepared(self):
        asked, answer = threading.Event(), threading.Event()

        def slow(_manager, key, _site="", quality=None):
            asked.set()
            answer.wait(3)
            return SimpleNamespace(url=f"http://127.0.0.1/{key}", proxied=True, local=False)

        await self.sign_in()
        model = self.shell.works.model(WORK)
        await model.start()
        with patch("app.ui.components.player.resolve_source", side_effect=slow):
            playing = asyncio.create_task(self.shell.audio.play(model.state.work, model.state.nodes))
            self.assertTrue(await asyncio.to_thread(asked.wait, 2))
            await self.session.sign_out()
            stopped = not self.shell.audio.active
            answer.set()
            await playing
        self.assertTrue(stopped and not self.shell.audio.active)
        self.assertEqual(self.released.call_count, 2)  # what was made for it meanwhile

    async def test_the_last_queue_waits_for_the_kept_sign_in_at_start_up(self):
        history = self.shell.play_history.core
        history.started(WORK, "dlsite", title="x")
        second = f"dlsite-{VOICE}-{hashed(3)}"
        history.progress(WORK, 20_000, 60_500, listened_ms=20_000, part=(second, "02", 1, 2))
        await self.shell.audio.restore()  # signed out, and nothing kept
        self.assertFalse(self.shell.audio.active)
        app_config.dlsite_remembered = True
        self.vault.get.return_value = client.Account(SID).for_storage()
        self.session._tried = False
        await self.shell.audio.restore()
        self.assertEqual((self.shell.audio.state.work_key, self.shell.audio.track.key), (WORK, second))
        self.assertFalse(self.shell.audio._autoplay)


class SearchTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from scripts.tests.ui.search_fixtures import SearchDialogCase

        self.case = SearchDialogCase()
        self.case.enterContext = self.enterContext
        self.case.addCleanup = self.addCleanup
        await self.case.asyncSetUp()
        self.enterContext(patch.object(type(app_config), "dlsite_enabled", True))
        self.store, self.shell = self.case.store, self.case.shell
        self.shell.browsing_changed = lambda provider: setattr(self.shell.state, "provider", provider)

    async def test_the_purchases_list_at_once_but_not_before_the_sign_in(self):
        from app.core import providers

        self.store.switch_site(providers.BROWSE_SITES["dlsite"])
        self.store.auto_search()
        await self.case.drain()
        self.case.search.assert_not_called()
        self.shell.state.dlsite_signed_in = True
        self.store.set_scope("authors")  # circles and voice actors, without a name typed
        await self.case.drain()
        filters, scope, _page = self.case.search.call_args.args
        self.assertEqual((filters.keyword, scope, self.case.search.call_args.kwargs["source"]), ("", "authors", "dlsite"))

    async def test_a_random_order_belongs_to_its_search_after_going_back_too(self):
        from app.core import providers

        self.shell.state.dlsite_signed_in = True
        self.store.switch_site(providers.BROWSE_SITES["dlsite"])
        self.store.state.sort = "random"
        await self.store.search(record=False)
        seed, place = self.case.search.call_args.args[0].seed, self.store.place()
        self.store.set_keyword("rain")
        await self.store.search(record=False)
        self.assertNotEqual(self.case.search.call_args.args[0].seed, seed)
        self.store.restore_place(place)
        await self.store.go_page(1)
        filters, _scope, page = self.case.search.call_args.args
        self.assertEqual((filters.keyword, filters.seed, page), ("", seed, 1))

    async def test_completions_go_when_the_content_filter_changes(self):
        self.store.state.scope, self.store.state.suggestions = "tags", [("a", "a", "")]
        self.store.set_keyword("a")
        with patch("app.ui.stores.search.tag_completion.suggestions_for", return_value=[Mock()]):
            await self.store.rerun()
            await self.case.drain()  # what was still being looked up for the last one
        self.assertEqual(self.store.state.suggestions, [])


@unittest.skipUnless(HAS_FLET, "Flet required")
class DialogTests(PlayCase):
    async def test_the_dialog_warns_and_signs_in_with_the_windows_cookie(self):
        import flet as ft

        from app.ui.components import dlsite_account as ui

        dialogs = []
        self.shell.close_account = Mock()
        self.shell.page.show_dialog = lambda dialog: (setattr(dialog, "open", True), dialogs.append(dialog))
        self.enterContext(patch.object(ft.AlertDialog, "update"))
        self.enterContext(patch.object(ui, "notice"))
        self.enterContext(patch.object(ui, "palette_for"))
        self.enterContext(patch.object(ui.site_login, "supported", return_value=True))
        window = self.enterContext(patch.object(ui.site_login, "open_window", new_callable=AsyncMock))
        window.side_effect = ["", f"__DLsite_SID={SID}"]
        ui.open_login(self.shell)
        dialog, = dialogs
        shown = {control.key: control for control in dialog.content.content.controls if control.key}
        self.assertEqual(shown["terms"].value, ui.terms_text())
        await dialog.actions[-1].on_click(None)  # the window was closed without signing in
        self.assertTrue(dialog.open)
        self.assertFalse(self.session.signed_in)
        await dialog.actions[-1].on_click(None)
        window.assert_awaited_with("dlsite")
        self.assertFalse(dialog.open)
        self.assertTrue(self.session.signed_in)
        ui.open_login(self.shell)  # signed in already
        self.assertEqual(len(dialogs), 1)


class SiteTests(unittest.TestCase):
    def test_a_key_names_the_site_that_answers_for_it(self):
        self.assertEqual((works.site_of(TRACK).key, works.site_of("asmr-7-2").key, works.site_of("42")), ("dlsite", "asmr", None))
        self.assertEqual((works.work_of(TRACK), works.work_of("asmr-7-2"), works.work_of("42")), (WORK, "asmr-7", ""))
        self.assertTrue(works.is_work_key(WORK) and works.is_file_key(TRACK))
        self.assertFalse(works.is_work_key(TRACK) or works.is_file_key(WORK) or works.is_file_key("hanime1-8"))

    def test_short_tracks_keep_their_place_like_the_other_works(self):
        from app.core.playback.positions import checkpoint

        self.assertIsNotNone(checkpoint(6_000, 60_000, TRACK))
        self.assertIsNone(checkpoint(6_000, 60_000, "42"))


if __name__ == "__main__":
    unittest.main()
