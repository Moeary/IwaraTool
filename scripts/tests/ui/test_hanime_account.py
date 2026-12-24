"""Account lifetimes, site-aware settings and credential boundaries."""
from __future__ import annotations

import asyncio
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from app.core import backup, diagnostics
from app.core.hanime1.account import Account
from app.core.hanime1.social import SAVE, Actions, SaveOption, SignInRequired
from app.core.search.personal import CollectionPage
from app.presentation.settings import groups
from app.ui.platform.capabilities import Capabilities
from scripts.tests.ui.hanime_fixtures import HAS_FLET, shell, video


class SettingsTests(unittest.TestCase):
    def test_the_settings_search_keeps_the_sites_apart(self):
        for desktop in (True, False):
            shown = [(g, c) for g in groups.every(desktop=desktop) for c in g.cards]
            hanime = [c for _, c in groups.search("Hanime1", shown)]
            self.assertLessEqual({"sites", "hanime_site", "hanime_account", "hanime_media", "hanime_home"}, set(hanime))
            self.assertNotIn("search_engine", hanime)
            iwara = [c for _, c in groups.search("Iwara", shown)]
            self.assertLessEqual({"iwara_account", "home_layout", "search_engine", "subscription_automation"}, set(iwara))
            self.assertNotIn("hanime_account", iwara)

    def test_backup_does_not_turn_on_auto_login_and_diagnostics_redact_cookies(self):
        config = "[General]\nhanime1_remembered=true\nhanime1_enabled=true\n"
        self.assertNotIn("hanime1_remembered", backup.strip_sensitive(config))
        self.assertIn("hanime1_enabled=true", backup.strip_sensitive(config))
        for line in ("Cookie: hanime1_session=fake-session; XSRF-TOKEN=fake-xsrf",
                     "hanime1_session=fake-s; remember_web_59ba36addc2b2f9401580f014c7f58ea=fake-remember",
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
            user._cookies["hanime1_session"] = "next-test-value"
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
        self.enterContext(patch.object(ui.site_login, "supported", return_value=True))
        window = self.enterContext(patch.object(ui.site_login, "open_window", new_callable=AsyncMock))
        window.side_effect = ["", "session-test"]
        ui.sign_in_actions(self.shell)[0].on_click(None)
        dialog = dialogs[-1]
        modes, helper, advanced, _, keep, status, progress = dialog.content.content.controls
        toggle = modes.controls[0]
        self.assertTrue(helper.visible)
        self.assertFalse(advanced.visible or keep.value)
        await dialog.actions[-1].on_click(None)
        self.assertTrue(dialog.open)
        self.assertFalse(progress.visible or self.session.signed_in)
        toggle.on_change(SimpleNamespace(control=SimpleNamespace(selected=["import"])))
        self.assertTrue(advanced.visible)
        field = advanced.controls[-1]
        self.assertTrue(field.password)
        field.value = "private-test"
        toggle.on_change(SimpleNamespace(control=SimpleNamespace(selected=["window"])))
        self.assertTrue(helper.visible)
        self.assertFalse(field.value or advanced.visible)
        toggle.on_change(SimpleNamespace(control=SimpleNamespace(selected=["import"])))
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

    async def test_browser_session_import_is_explicit_and_never_saved_by_server_mode(self):
        import flet as ft
        from app.ui.components import hanime_account as ui

        owner = self.shell
        owner.caps = Capabilities("linux", "server")
        owner.page.web = True
        owner.page.url = "https://example.invalid"
        owner.close_account = Mock()
        dialogs = []

        def show(dialog):
            dialog.open = True
            dialogs.append(dialog)

        owner.page.show_dialog = show
        self.enterContext(patch.object(ft.AlertDialog, "update"))
        self.enterContext(patch.object(ui, "notice"))
        self.enterContext(patch.object(ui, "palette_for"))
        open_window = self.enterContext(patch.object(ui.site_login, "open_window", new_callable=AsyncMock))
        ui.open_login(owner)
        dialog, = dialogs
        modes, helper, advanced, warning, keep, *_ = dialog.content.content.controls
        self.assertFalse(modes.visible or keep.visible or helper.visible)
        self.assertTrue(advanced.visible and warning.visible)
        field = advanced.controls[-1]
        self.assertTrue(field.password)
        self.assertFalse(field.value or self.session.signed_in)
        field.value = "simulated-session"
        await field.on_submit(None)
        self.assertFalse(field.value or dialog.open)
        self.assertTrue(self.session.signed_in)
        open_window.assert_not_called()
        self.vault.set.assert_not_called()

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
        saved_menu = VideoMenu(owner, scope="home", item_for=lambda _: row, collection="saves")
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

    async def test_removing_another_version_takes_the_film_off_the_list(self):
        from app.ui.components.hanime_account import watch_later

        owner, store = self.shell, self.shell.hanime_feeds["saves"]
        self.enterContext(patch.object(Account, "save", return_value=Actions()))
        self.enterContext(patch("app.ui.components.hanime_account.notice"))
        await self.session.sign_in("test-session", False)
        epoch = self.session.state.epoch
        await store.visit((epoch, "saves", ""), AsyncMock(return_value=CollectionPage([video()])))
        await watch_later(owner, epoch, "hanime1-8-v1", False)  # the site keeps films, not their versions
        self.assertFalse(store.cards)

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
            row, author = ui.HanimeActions.__wrapped__(video(), "Studio", Mock(), [], []).controls
            return author.content.controls[0], row.controls[0], author.content.controls[1]

        ui.HanimeActions.__wrapped__(video(), "Studio", Mock(), [], [])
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
        # (Flet gives the address of the page's WebSocket.)
        for addr in ("ws://nas.lan:8550", "http://nas.lan/", "ws://localhost.bad.invalid", "", "file:///tmp"):
            owner.page.url = addr
            self.assertFalse(await self.session.sign_in("test-session", True))
        for addr in ("wss://nas.lan", "https://nas.lan/", "ws://localhost:3000", "ws://127.0.0.1:8550", "http://[::1]/"):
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
