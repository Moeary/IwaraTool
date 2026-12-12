"""Account lifetimes, late responses, site-aware settings and private video grids."""
from __future__ import annotations

import asyncio
import importlib.util
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from app.core import backup, diagnostics
from app.core.hanime1.account import Account
from app.core.hanime1.social import SAVE, Actions, SaveOption, SignInRequired
from app.core.search.models import SearchVideo
from app.core.search.personal import CollectionPage
from app.presentation.search.download_status import SearchDownloadStatus
from app.presentation.settings import groups
from app.ui.platform.capabilities import Capabilities

HAS_FLET = importlib.util.find_spec("flet") is not None


def video(key="hanime1-8", title="Test"):
    return SearchVideo(key, title, source_kind="hanime1", author_name="Studio", download_video_id=key,
                       source_url="https://hanime1.me/watch?v=" + key.split("-")[-1], rating="ecchi")


def shell():
    from app.ui.stores.app_state import AppState
    from app.ui.stores.collection import HanimeFeeds
    from app.ui.stores.hanime import HanimeSession

    client = SimpleNamespace(remote=False, history=SimpleNamespace(get_records=Mock(return_value={})))
    owner = SimpleNamespace(state=AppState(provider="hanime1", logged_in=True, profile={"name": "Iwara"}),
                            page=SimpleNamespace(web=False), caps=Capabilities("macos"),
                            downloads=SimpleNamespace(manager=client))
    owner.hanime_feeds = HanimeFeeds(owner, client)
    owner.hanime_home = Mock()
    owner.hanime_account = HanimeSession(owner)
    return owner


class SettingsTests(unittest.TestCase):
    def test_per_site_cards_search_and_summaries(self):
        for desktop in (True, False):
            visible = groups.visible(desktop=desktop, hanime=True)
            shown = [(g, c) for g in visible for c in g.cards]
            self.assertFalse(any(g.key == "subscriptions" for g in visible))
            self.assertFalse(any(c in ("search_bridge", "search_engine", "home_cache", "request_policy") for g, c in shown))
            self.assertNotIn("Iwara", groups.find("account", desktop=desktop, hanime=True).summary)
            self.assertIn("account", [c for _, c in groups.search("Hanime1", shown, hanime=True)])
            self.assertNotIn("account", [c for _, c in groups.search("Iwara", shown, hanime=True)])
            self.assertIsNotNone(groups.find("subscriptions", desktop=desktop))
            self.assertIn("search_engine", groups.find("search", desktop=desktop).cards)
            self.assertIsNone(groups.find("subscriptions", desktop=desktop, hanime=True))

    def test_backup_does_not_turn_on_auto_login_and_diagnostics_redact_cookies(self):
        config = "[General]\nhanime1_remembered=true\nhanime1_enabled=true\n"
        self.assertNotIn("hanime1_remembered", backup.strip_sensitive(config))
        self.assertIn("hanime1_enabled=true", backup.strip_sensitive(config))
        for line in ("Cookie: hanime1_session=fake-session; XSRF-TOKEN=fake-xsrf",
                     '{"hanime1_session": "fake-session"}', "{'X-CSRF-TOKEN': 'fake-csrf'}"):
            self.assertNotIn("fake-", diagnostics.redact(line, secrets=[]))


@unittest.skipUnless(HAS_FLET, "Flet required")
class AuthTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.config = SimpleNamespace(hanime1_remembered=False, app_data_dir="/tmp/demo-user")
        self.vault = SimpleNamespace(set=AsyncMock(), get=AsyncMock(), remove=AsyncMock())

        def verify(instance):
            instance.name, instance.user_id = "Sample", "3"

        for p in (patch("app.ui.stores.hanime.app_config", self.config),
                  patch("app.ui.stores.hanime._storage", return_value=self.vault),
                  patch("app.ui.stores.hanime._options", return_value={}),
                  patch("app.ui.stores.hanime.hanime1.enabled", return_value=True),
                  patch.object(Account, "verify", verify)):
            p.start()
            self.addCleanup(p.stop)
        self.shell = shell()
        self.session = self.shell.hanime_account
        self.addCleanup(self.session.close)

    async def test_native_opt_in_rotation_restore_and_sign_out(self):
        owner, session = self.shell, self.session
        self.assertTrue(await session.sign_in("test-session", True))
        self.assertTrue(self.config.hanime1_remembered)
        self.assertEqual(owner.state.hanime_name, "Sample")
        self.assertNotIn("test-session", str(self.config) + repr(owner.state) + repr(session.state))
        key = self.vault.set.await_args.args[0]
        self.vault.set.assert_awaited_once_with(key, "test-session")

        def rotate(user):
            user._value = "next-test-value"
            return user.name

        self.assertEqual(await session.call(session.state.epoch, rotate), "Sample")
        self.vault.set.assert_awaited_with(key, "next-test-value")
        session.close()
        self.assertFalse(session.signed_in)
        self.vault.get.return_value = "next-test-value"
        owner.state.provider = "iwara"
        await session.restore()
        self.vault.get.assert_not_called()
        owner.state.provider = "hanime1"
        await session.restore()
        self.assertTrue(session.signed_in)
        self.vault.get.assert_awaited_once_with(key)
        self.assertEqual(self.vault.set.await_count, 2)  # no redundant keychain write after restore
        await session.sign_out()
        self.vault.remove.assert_awaited_once_with(key)
        self.assertFalse(session.saved_login or session.signed_in)
        self.assertEqual((owner.state.logged_in, owner.state.profile, owner.state.hanime_name),
                         (True, {"name": "Iwara"}, ""))
        await session.restore()
        self.assertFalse(session.signed_in)

    async def test_saved_login_retries_only_by_request_after_transient_failure(self):
        from app.ui.components.hanime_account import sign_in_actions

        self.config.hanime1_remembered = True
        self.vault.get.side_effect = [OSError("locked"), "test-session", "test-session"]
        await self.session.restore()
        self.assertTrue(self.session.saved_login and self.session.state.error)
        await self.session.restore()
        self.assertEqual(self.vault.get.await_count, 1)
        retry, _ = sign_in_actions(self.shell)
        with patch.object(Account, "verify", side_effect=TimeoutError("offline")):
            await retry.on_click(None)
        self.assertTrue(self.session.saved_login and self.session.state.error)
        self.vault.remove.assert_not_awaited()
        await sign_in_actions(self.shell)[0].on_click(None)
        self.assertTrue(self.session.signed_in and self.session.state.remembered)
        self.assertEqual(self.session.state.error, "")
        self.vault.set.assert_not_awaited()

    async def test_expired_saved_login_does_not_loop(self):
        from app.ui.components.hanime_account import sign_in_actions

        self.config.hanime1_remembered = True
        self.vault.get.return_value = "test-session"
        with patch.object(Account, "verify", side_effect=SignInRequired()):
            await self.session.restore()
        self.vault.remove.assert_awaited_once()
        self.assertFalse(self.session.saved_login or self.session.signed_in)
        self.assertEqual(len(sign_in_actions(self.shell)), 1)
        await self.session.restore(retry=True)
        self.vault.get.assert_awaited_once()

    async def test_in_memory_default_and_secure_storage_failure(self):
        self.assertTrue(await self.session.sign_in("test-session", False))
        self.vault.set.assert_not_called()
        await self.session.sign_out()
        self.vault.remove.assert_not_called()
        self.vault.set.side_effect = RuntimeError("do not show private-test")
        with patch("app.ui.stores.hanime.notice") as warning:
            self.assertTrue(await self.session.sign_in("test-session", True))
        self.assertFalse(self.config.hanime1_remembered)
        self.assertFalse(self.session.state.remembered)
        self.assertNotIn("private-test", str(warning.call_args))
        self.assertTrue(self.session.signed_in)

    async def test_locked_keychain_disables_restore_and_allows_removal_retry(self):
        await self.session.sign_in("test-session", True)
        self.vault.remove.side_effect = [OSError("locked"), None]
        with patch("app.ui.stores.hanime.notice") as warning:
            await self.session.sign_out()
        self.assertFalse(self.session.saved_login or self.session.signed_in)
        self.assertTrue(self.session.state.cleanup_pending)
        warning.assert_called_once()
        self.shell.page.run_task = lambda fn, *args: asyncio.create_task(fn(*args))
        await warning.call_args.kwargs["on_action"]()
        self.assertFalse(self.session.state.cleanup_pending)
        self.assertEqual(self.vault.remove.await_count, 2)

    async def test_login_dialog_native_manual_and_cancel(self):
        import flet as ft
        from app.ui.components import hanime_account as ui

        self.shell.close_account = Mock()
        dialogs = []

        def show(dialog):
            dialog.open = True
            dialogs.append(dialog)

        self.shell.page.show_dialog = show
        self.enterContext(patch.object(ft.AlertDialog, "update"))
        self.enterContext(patch.object(ui, "notice"))
        self.enterContext(patch.object(ui, "palette_for"))
        self.enterContext(patch.object(ui.hanime_login, "supported", return_value=True))
        window = self.enterContext(patch.object(ui.hanime_login, "open_window", new_callable=AsyncMock))
        window.side_effect = ["", "session-test"]
        ui.sign_in_actions(self.shell)[0].on_click(None)
        dialog = dialogs[-1]
        helper, advanced, _, keep, toggle, status, progress = dialog.content.content.controls
        self.assertTrue(helper.visible)
        self.assertFalse(advanced.visible or keep.value)
        await dialog.actions[-1].on_click(None)
        self.assertTrue(dialog.open)
        self.assertFalse(progress.visible or self.session.signed_in)
        toggle.on_click(None)
        self.assertTrue(advanced.visible)
        field = advanced.controls[-1]
        self.assertTrue(field.password)
        field.value = "Cookie: wrong; other=private"
        await field.on_submit(None)
        self.assertFalse(field.value or self.session.signed_in)
        self.assertTrue(status.visible)
        self.assertNotIn("private", status.value)
        field.value = "private-test"
        dialog.actions[0].on_click(None)
        self.assertFalse(dialog.open or field.value)
        await dialog.actions[-1].on_click(None)
        self.assertFalse(self.session.signed_in)
        ui.open_login(self.shell)
        await dialogs[-1].actions[-1].on_click(None)
        self.assertFalse(dialogs[-1].open)
        self.assertTrue(self.session.signed_in)
        self.vault.set.assert_not_called()
        self.assertEqual(window.await_count, 2)

    async def test_menu_shortcut_saves_and_removes_with_undo_only_for_original_user(self):
        from app.core.download.locations import FileLocation
        from app.presentation.media import video_actions as va
        from app.presentation.media.cards import video_card
        from app.ui.components.video_actions import VideoMenu

        owner, store = self.shell, self.shell.hanime_feeds["saves"]
        owner.search = SimpleNamespace(hanime_available=lambda: True)
        owner.open = Mock()
        owner.page.run_task = lambda fn, *args: asyncio.create_task(fn(*args))
        row = video()
        card = video_card(row)
        menu = VideoMenu(owner, scope="home", item_for=lambda _: row)
        saved_menu = VideoMenu(owner, scope="home", item_for=lambda _: row, watch_later_list=True)
        self.enterContext(patch.object(va, "record_location", return_value=FileLocation()))
        changed = self.enterContext(patch.object(Account, "save", return_value=Actions()))
        notice = self.enterContext(patch("app.ui.components.hanime_account.notice"))
        self.assertNotIn(va.WATCH_LATER, [item.id for item in await menu.actions(card)])
        await self.session.sign_in("test-session", False)
        save = next(a for a in await menu.actions(card, touch=True) if a.id == va.WATCH_LATER)
        changed.assert_not_called()
        await menu.run(card, save)
        changed.assert_called_once_with(self.session._account, row.video_id, SAVE, True)
        notice.call_args.kwargs["on_action"]()
        owner.open.assert_called_with("/subscriptions/saves")
        owner.state.path = "/subscriptions/saves"
        await store.visit((self.session.state.epoch, "saves", ""), AsyncMock(return_value=CollectionPage([row])))
        remove = next(a for a in await saved_menu.actions(card) if a.id == va.REMOVE_LATER)
        await saved_menu.run(card, remove)
        self.assertFalse(store.cards)
        changed.assert_called_with(self.session._account, row.video_id, SAVE, False)
        undo = notice.call_args.kwargs["on_action"]
        await undo()
        self.assertTrue(store.cards)
        changed.assert_called_with(self.session._account, row.video_id, SAVE, True)
        await self.session.sign_out()
        await self.session.sign_in("other-session", False)
        await undo()
        await saved_menu.run(card, remove)
        self.assertEqual(changed.call_count, 3)

    async def test_detail_save_playlist_follow_and_decline_unfollow(self):
        import flet as ft
        from app.ui.pages.detail import hanime as ui

        owner = self.shell
        await self.session.sign_in("test-session", False)
        owner.open = Mock()
        default = SaveOption(SAVE, "", True)
        private = SaveOption("7", "My playlist", False, private=True)
        before = Actions("88", False, (default, private))
        after = Actions("88", True, (default, private))
        state = ui._Status()
        effects, tasks = [], []

        def schedule(fn, *args, **kwargs):
            tasks.append(asyncio.create_task(fn(*args, **kwargs)))

        owner.page.run_task = schedule
        self.enterContext(patch.object(ui, "use_shell", return_value=owner))
        self.enterContext(patch.object(ui, "subscribe"))
        self.enterContext(patch.object(ui, "palette_for", return_value=SimpleNamespace(card="white", primary="teal")))
        notice = self.enterContext(patch.object(ui, "notice"))
        self.enterContext(patch.object(ft, "use_state", return_value=(state, None)))
        self.enterContext(patch.object(ft, "use_effect", side_effect=lambda fn, _: effects.append(fn)))
        self.enterContext(patch.object(Account, "actions", return_value=before))
        create = self.enterContext(patch.object(Account, "create_playlist", return_value=before))
        save = self.enterContext(patch.object(Account, "save", return_value=before))
        follow = self.enterContext(patch.object(Account, "follow", side_effect=[after, before]))
        self.enterContext(patch.object(ui, "prompt_text", new_callable=AsyncMock, return_value="  Project  "))
        confirm = self.enterContext(patch.object(ui, "confirm", new_callable=AsyncMock, side_effect=[False, True]))

        def render():
            row, author = ui.HanimeActions.__wrapped__("hanime1-8", "Studio", Mock(), [], []).controls
            return author.content.controls[0], row.controls[0], author.content.controls[1]

        ui.HanimeActions.__wrapped__("hanime1-8", "Studio", Mock(), [], [])
        await effects[0]()
        author, menu, button = render()
        self.assertTrue(menu.items[0].checked)
        self.assertFalse(menu.items[1].checked)
        menu.items[1].on_click(None)
        await tasks.pop()
        save.assert_called_once_with(self.session._account, "hanime1-8", "7", True)
        await menu.items[-1].on_click(None)
        create.assert_called_once_with(self.session._account, "hanime1-8", "Project")
        await button.on_click(None)
        follow.assert_called_once_with(self.session._account, "hanime1-8", "88", True)
        self.assertTrue(state.actions.following)
        link = notice.call_args.kwargs["on_action"]
        owner.hanime_feeds["updates"].key = (self.session.state.epoch, "updates", "Other")
        link()
        self.assertFalse(owner.hanime_feeds["updates"].key)
        owner.open.assert_called_once_with("/subscriptions")
        owner.hanime_feeds["updates"].key = (self.session.state.epoch, "updates", "Studio")
        await render()[-1].on_click(None)
        self.assertEqual(follow.call_count, 1)
        await render()[-1].on_click(None)
        follow.assert_called_with(self.session._account, "hanime1-8", "88", False)
        self.assertEqual(confirm.await_count, 2)
        self.assertFalse(state.actions.following or owner.hanime_feeds["updates"].key)
        await self.session.sign_out()
        link()
        owner.open.assert_called_once()

    async def test_server_never_uses_host_keychain_and_forbids_plaintext_remote(self):
        owner = self.shell
        owner.caps = Capabilities("macos", "server")
        owner.page.web = True
        for addr in ("http://nas.lan/", "http://localhost.bad.invalid", "", "file:///tmp"):
            owner.page.url = addr
            self.assertFalse(await self.session.sign_in("test-session", True))
        for addr in ("https://nas.lan/", "http://localhost:3000", "http://[::1]/"):
            owner.page.url = addr
            self.assertTrue(await self.session.sign_in("test-session", True))
            self.assertFalse(self.session.state.remembered)
            await self.session.sign_out()
        self.vault.set.assert_not_called()
        self.vault.get.assert_not_called()
        self.vault.remove.assert_not_called()

    async def test_expiry_discards_personal_items_and_stops_retrying(self):
        owner, session = self.shell, self.session
        await session.sign_in("test-session", True)
        epoch = session.state.epoch
        await owner.hanime_feeds["saves"].visit((epoch, "saves"), AsyncMock(return_value=CollectionPage([video()])))
        owner.hanime_feeds["saves"].select_all()
        with self.assertRaises(SignInRequired):
            await session.call(epoch, Mock(side_effect=SignInRequired()))
        self.assertFalse(owner.hanime_feeds["saves"].cards or owner.hanime_feeds["saves"].state.selected)
        self.assertFalse(session.signed_in or session.saved_login)
        self.assertTrue(session.state.error)
        self.vault.remove.assert_awaited_once()
        old = Mock()
        await session.sign_in("another-test", False)
        with self.assertRaises(SignInRequired):
            await session.call(epoch, old)
        old.assert_not_called()

    async def test_sfw_and_cancelled_login_do_not_restore_late(self):
        entered, resume = threading.Event(), threading.Event()

        def slow(user):
            entered.set()
            resume.wait(2)
            user.user_id, user.name = "3", "Late"

        self.shell.state.rating = "general"
        self.assertFalse(await self.session.sign_in("test-session", True))
        self.shell.state.rating = "all"
        with patch.object(Account, "verify", slow):
            task = asyncio.create_task(self.session.sign_in("test-session", True))
            self.assertTrue(await asyncio.to_thread(entered.wait, 1))
            self.session.close()
            resume.set()
            self.assertFalse(await task)
        self.assertFalse(self.session.signed_in or self.session.state.busy or self.shell.state.hanime_name)
        self.vault.set.assert_not_called()


@unittest.skipUnless(HAS_FLET, "Flet required")
class CollectionTests(unittest.IsolatedAsyncioTestCase):
    def test_picker_filters_long_lists_and_uses_ids_even_for_same_name(self):
        from app.ui.pages.subscriptions.hanime import _dropdown

        select = Mock()
        rows = [(f"list-{i}", f"List {i}") for i in range(9)] + [("another", "List 1")]
        field = _dropdown(rows, "list-1", select, "Playlists").content.controls[0]
        self.assertTrue(field.enable_filter and field.editable)
        self.assertNotEqual(field.options[1].text, field.options[-1].text)
        for key in ("List 1", "typed", None):
            field.on_select(SimpleNamespace(control=SimpleNamespace(value=key)))
        select.assert_not_called()
        field.on_select(SimpleNamespace(control=SimpleNamespace(value=field.options[-1].key)))
        select.assert_called_once_with("another")
        small = _dropdown([("", "All"), ("A", "A")], "A", select, "Creators").content.controls[0]
        self.assertFalse(small.editable or small.enable_filter)
        small.on_select(SimpleNamespace(control=SimpleNamespace(value="")))
        select.assert_called_with("")

    async def test_account_change_invalidates_queued_likes_and_previous_profile(self):
        from app.ui import shell as ui
        from app.ui.pages import collection
        from app.ui.stores.detail import DetailStore

        owner = shell()
        owner.likes = owner.hanime_feeds["saves"]
        owner.state.provider = "iwara"
        owner.manager = Mock()
        owner.home = Mock()
        owner.details = DetailStore(owner, owner.manager)
        old = owner.details.model("video", "8")
        old.state.liked = True
        h = owner.details.model("video", "hanime1-8")
        owner.load_profile = AsyncMock()
        owner.page.run_task = Mock()
        owner.state.profile = {}
        owner._profile_asked = False
        effects = []
        self.enterContext(patch.object(collection, "use_shell", return_value=owner))
        self.enterContext(patch.object(collection, "subscribe"))
        self.enterContext(patch.object(collection, "PageFrame"))
        self.enterContext(patch.object(collection, "page_actions", return_value=[]))
        self.enterContext(patch.object(collection.ft, "use_effect", side_effect=lambda fn, _: effects.append(fn)))
        collection.LikedVideos.__wrapped__()
        effects[0]()
        first_visit, = owner.page.run_task.call_args.args
        entered, resume = threading.Event(), threading.Event()

        def delayed_profile(_):
            entered.set()
            resume.wait(2)
            return {"name": "Previous user"}

        with patch.object(ui.account, "current_profile", delayed_profile):
            task = asyncio.create_task(ui.Shell.load_profile(owner))
            self.assertTrue(await asyncio.to_thread(entered.wait, 1))
            ui.Shell._on_login_changed(owner, True)
            resume.set()
            await task
        await first_visit()
        owner.manager._api_call.assert_not_called()
        self.assertFalse(owner.state.profile or owner.likes.key)
        self.assertFalse(owner.details.model("video", "8").state.liked)
        self.assertIs(owner.details.model("video", "hanime1-8"), h)
        collection.LikedVideos.__wrapped__()
        owner.manager._api_call.return_value = ([{"video": {"id": "new", "title": "Next"}}], 1, False, "")
        effects[1]()
        next_visit, = owner.page.run_task.call_args.args
        await next_visit()
        self.assertEqual(list(owner.likes.videos), ["new"])

    async def test_personal_lists_remember_creator_selection_and_filters_until_logout(self):
        from app.ui import routes

        owner = shell()
        feeds = owner.hanime_feeds
        loader = AsyncMock(return_value=CollectionPage([video()], creators=("Studio", "Other")))
        await feeds["updates"].visit((3, "updates", "Studio"), loader)
        feeds["updates"].filter("Studio")
        for tab in ("saves", "playlists"):
            await feeds[tab].visit((3, tab, ""), loader)
            self.assertFalse(feeds[tab].state.query)
            self.assertEqual(routes.parse(f"/home/mine/{tab}").path, f"/subscriptions/{tab}")
        await feeds["updates"].visit((3, "updates", "Studio"), loader)
        self.assertEqual(loader.await_count, 3)
        self.assertEqual(feeds["updates"].state.query, "Studio")
        self.assertEqual(routes.parse("/home/mine/updates").path, "/subscriptions")
        feeds.follow_changed("Studio", False)
        self.assertFalse(feeds["updates"].key)
        self.assertTrue(feeds["saves"].cards)
        feeds.clear()
        self.assertFalse(any(feeds[tab].cards for tab in ("saves", "updates", "playlists")))

    async def test_selector_survives_filtering_but_never_crosses_accounts(self):
        store = shell().hanime_feeds["updates"]
        loader = AsyncMock(side_effect=[
            CollectionPage([video()], creators=("A", "B")), CollectionPage([]), RuntimeError("private detail")])
        await store.visit((3, "updates", ""), loader)
        await store.visit((3, "updates", "B"), loader)
        self.assertEqual(store.creators, ("A", "B"))
        await store.visit((4, "updates", "B"), loader)
        self.assertFalse(store.creators)
        self.assertTrue(store.state.error)
        self.assertNotIn("private detail", store.state.error)

    async def test_private_grid_download_sends_a_public_video_payload_only(self):
        from app.ui.services.downloads import DownloadService

        owner = shell()
        owner.refresh_badges = AsyncMock()
        nas = Mock(remote=True)
        nas.download_states.return_value = {}
        nas.client.info.return_value = {"hanime1": True}
        nas.stage_preview.return_value = {"staged": 1}
        service = owner.downloads = DownloadService(owner, nas)
        service._notice = Mock()
        store = owner.hanime_feeds["saves"]
        row = video()
        row.raw = {"id": row.video_id, "token": "private-test", "playlist": "private-title"}
        row.source_url += "&list=private-list"
        await store.visit((5, "playlists", "private-list"), AsyncMock(return_value=CollectionPage([row])))
        store.select_all()
        with patch("app.core.hanime1.enabled", return_value=True), \
                patch("app.presentation.preferences.current_rating", return_value="all"):
            outcome = await service.stage_search_selection(store.selected_values(), rule_id="")
        self.assertEqual(outcome["staged"], 1)
        self.assertNotIn("private-", str(nas.mock_calls))
        items, playlists = nas.preview_selection.call_args.args
        self.assertFalse(playlists)
        self.assertEqual((items[0]["id"], items[0]["source_url"]), ("hanime1-8", "https://hanime1.me/watch?v=8"))
        self.assertEqual(items[0]["provider"], "hanime1")

    async def test_remote_marks_and_selection_use_the_right_namespace(self):
        owner = shell()
        store = owner.hanime_feeds["saves"]
        backend = Mock(remote=True)
        backend.download_states.return_value = {"hanime1-8": {"status": "remote"}, "8": {"status": "downloaded"}}
        owner.downloads.manager = backend
        await store.visit((1, "saves"), AsyncMock(return_value=CollectionPage([video()])))
        backend.download_states.assert_called_once_with(["hanime1-8"])
        self.assertEqual(store.statuses, {"hanime1-8": SearchDownloadStatus.REMOTE})
        store.select_all()
        self.assertEqual(store.selected_values()[0]["data"].video_id, "hanime1-8")
        store.changed("hanime1-8", removed=True)
        self.assertFalse(store.state.selecting or store.selected_values() or store.cards)

    async def test_paging_dedup_filtering_and_back_to_same_grid(self):
        store = shell().hanime_feeds["saves"]
        first, second = video(), video("hanime1-9", "Ocean")
        loader = AsyncMock(side_effect=[CollectionPage([first], 1), CollectionPage([first, second], 2),
                                        CollectionPage([first, second], 3)])
        await store.visit(("mine",), loader)
        key = store.scroll_key
        await store.load(more=True)
        await store.visit(("mine",), loader)
        self.assertEqual(store.scroll_key, key)
        self.assertEqual(len(store.cards), 2)
        self.assertEqual(loader.await_count, 2)
        store.select_all()
        store.filter("OCEAN")
        self.assertEqual([card.title for card in store.cards], ["Ocean"])
        self.assertFalse(store.state.selected)
        await store.load(more=True)
        self.assertIsNone(store.next_page)
        self.assertEqual(len(store.videos), 2)

    async def test_unlike_preserves_scroll_and_fills_shifted_page_boundary(self):
        store = shell().hanime_feeds["saves"]
        videos = [video(f"hanime1-{i}") for i in range(1, 8)]
        reads = []

        async def load(page):
            reads.append(page)
            end = (page + 1) * 2
            return CollectionPage(videos[page * 2:end], page + 1 if end < len(videos) else None)

        await store.visit(("likes", "tv", "all", 1), load)
        await store.load(more=True)
        store.select_all()
        pos = store.scroll_key
        store.changed(videos.pop(1).video_id, removed=True)
        await store.visit(store.key, load)
        self.assertEqual(store.scroll_key, pos)
        self.assertEqual(len(store.state.selected), 3)
        self.assertEqual(reads, [0, 1])
        await store.load(more=True)
        self.assertEqual(reads, [0, 1, 1, 2])
        self.assertEqual(list(store.videos), [row.video_id for row in videos])
        self.assertIsNone(store.next_page)

    async def test_old_page_cannot_reinsert_a_removed_card(self):
        store = shell().hanime_feeds["saves"]
        entered, resume = asyncio.Event(), asyncio.Event()

        async def load(page):
            if page:
                entered.set()
                await resume.wait()
            return CollectionPage([video()], 1)

        await store.visit(("mine",), load)
        task = asyncio.create_task(store.load(more=True))
        await entered.wait()
        store.changed("hanime1-8", removed=True)
        resume.set()
        await task
        self.assertFalse(store.videos or store.state.loading)

    async def test_switch_and_logout_drop_delayed_pages(self):
        store = shell().hanime_feeds["saves"]
        entered, resume = asyncio.Event(), asyncio.Event()

        async def slow(_page):
            entered.set()
            await resume.wait()
            return CollectionPage([video()])

        task = asyncio.create_task(store.visit(("previous",), slow))
        await entered.wait()
        await store.visit(("fresh",), AsyncMock(return_value=CollectionPage([video("hanime1-9")])))
        resume.set()
        await task
        self.assertEqual(list(store.videos), ["hanime1-9"])
        self.assertEqual(store.key, ("fresh",))
        entered.clear()
        resume.clear()
        task = asyncio.create_task(store.visit(("third",), slow))
        await entered.wait()
        store.clear()
        resume.set()
        await task
        self.assertFalse(store.videos or store.key or store.state.loaded)
