"""A window's Jellyfin / Emby sign-in: kept as a token only, restored once, ended on the server."""
from __future__ import annotations

import asyncio
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from app.config import app_config
from app.core import mediaserver
from app.core.mediaserver import client
from app.ui.platform.capabilities import Capabilities
from scripts.tests.ui.hanime_fixtures import HAS_FLET, sign_out_while_saving

SERVER = "https://jf.example"


@unittest.skipUnless(HAS_FLET, "Flet required")
class SessionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        from app.ui.stores.media_server import MediaServerSessions

        self.vault = Mock(set=AsyncMock(), get=AsyncMock(return_value=""), remove=AsyncMock())
        for p in (patch.multiple(type(app_config), jellyfin_enabled=True, jellyfin_server=SERVER,
                                 jellyfin_remembered=False, mediaserver_device_id="d" * 32),
                  patch.object(mediaserver, "available", return_value=True),
                  patch("app.ui.stores.media_server._storage", return_value=self.vault),
                  patch("app.ui.stores.media_server._options", return_value={}),
                  patch.object(client, "sign_out")):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(client._accounts.clear)
        self.home = Mock()
        self.shell = SimpleNamespace(page=SimpleNamespace(web=False), caps=Capabilities("macos"),
                                     media_homes={"jellyfin": self.home})
        self.shell.media_accounts = MediaServerSessions(self.shell)
        self.session = self.shell.media_accounts["jellyfin"]
        self.account = client.Account("jellyfin", SERVER, "tok", "u1", "me", "srv", "Home")

    async def test_sign_in_keeps_only_the_token(self):
        with patch.object(client, "sign_in", return_value=self.account) as sign_in:
            self.assertTrue(await self.session.sign_in("me", "secret", True))
        sign_in.assert_called_once_with("jellyfin", "me", "secret")
        self.assertTrue(self.session.signed_in)
        self.assertEqual((self.session.state.name, self.session.state.server_name), ("me", "Home"))
        stored = self.vault.set.await_args.args[1]
        self.assertIn('"token": "tok"', stored)
        self.assertNotIn("secret", stored)
        self.assertTrue(app_config.jellyfin_remembered)
        self.home.account_changed.assert_called()

    async def test_signing_out_while_the_sign_in_is_being_saved_forgets_it(self):
        with patch.object(client, "sign_in", return_value=self.account):
            await sign_out_while_saving(self.vault, lambda: self.session.sign_in("me", "secret", True),
                                        self.session.sign_out)
        self.vault.remove.assert_awaited_once()
        self.assertFalse(app_config.jellyfin_remembered or self.session.state.remembered)

    async def test_another_sign_in_made_while_the_server_ends_the_last_one_stays_kept(self):
        ending, ended = threading.Event(), threading.Event()
        with patch.object(client, "sign_in", return_value=self.account):
            await self.session.sign_in("me", "secret", True)
            with patch.object(client, "sign_out", side_effect=lambda _account: (ending.set(), ended.wait(5))):
                leaving = asyncio.create_task(self.session.sign_out())
                self.assertTrue(await asyncio.to_thread(ending.wait, 5))
                self.assertFalse(app_config.jellyfin_remembered)
                self.assertTrue(await self.session.sign_in("me", "secret", True))
                ended.set()
                await leaving
        self.assertTrue(self.session.signed_in and self.session.state.remembered and app_config.jellyfin_remembered)
        self.assertEqual([call[0] for call in self.vault.mock_calls], ["set", "remove", "set"])

    async def test_the_server_ends_the_session_even_when_nothing_can_be_written_here(self):
        with patch.object(client, "sign_in", return_value=self.account):
            await self.session.sign_in("me", "secret", True)
        with patch("app.ui.stores.media_server._set_remembered", side_effect=OSError("disk full")), \
                self.assertRaises(OSError):
            await self.session.sign_out()
        client.sign_out.assert_called_once_with(self.account)
        self.assertFalse(self.session.signed_in)

    async def test_a_kept_sign_in_comes_back_once(self):
        app_config.jellyfin_remembered = True
        self.vault.get.return_value = self.account.for_storage()
        with patch.object(client, "verify", side_effect=lambda account: account) as verify:
            await self.session.restore()
            await self.session.restore()
        verify.assert_called_once()
        self.assertTrue(self.session.signed_in)

    async def test_an_unreachable_server_is_tried_again_when_the_site_shows_next(self):
        app_config.jellyfin_remembered = True
        self.vault.get.return_value = self.account.for_storage()
        with patch.object(client, "verify", side_effect=mediaserver.MediaServerError("offline")):
            await self.session.restore()
        self.assertTrue(self.session.state.error)
        self.assertTrue(app_config.jellyfin_remembered)
        self.shell.state = SimpleNamespace(server_names={})
        with patch.object(client, "verify", side_effect=lambda account: account):
            await self.session.restore()
        self.assertTrue(self.session.signed_in)
        self.assertEqual((self.session.state.error, self.shell.state.server_names), ("", {"jellyfin": "me"}))

    async def test_a_revoked_token_is_forgotten(self):
        app_config.jellyfin_remembered = True
        self.vault.get.return_value = self.account.for_storage()
        with patch.object(client, "verify", side_effect=mediaserver.SignInRequired()):
            await self.session.restore()
        self.assertFalse(self.session.signed_in)
        self.assertTrue(self.session.state.error)
        self.vault.remove.assert_awaited()
        self.assertFalse(app_config.jellyfin_remembered)

    async def test_a_token_for_another_server_is_not_used(self):
        app_config.jellyfin_remembered = True
        other = client.Account("jellyfin", "https://other.example", "tok", "u1")
        self.vault.get.return_value = other.for_storage()
        with patch.object(client, "verify") as verify:
            await self.session.restore()
        verify.assert_not_called()
        self.assertFalse(self.session.signed_in)

    async def test_sign_out_ends_the_session_on_the_server(self):
        client.set_account("jellyfin", self.account)
        await self.session.restore()  # takes up the program's account
        self.assertTrue(self.session.signed_in)
        app_config.jellyfin_remembered = True
        await self.session.sign_out()
        client.sign_out.assert_called_once_with(self.account)
        self.assertIsNone(client.account("jellyfin"))
        self.vault.remove.assert_awaited()

    async def test_another_address_drops_the_account(self):
        client.set_account("jellyfin", self.account)
        await self.session.restore()
        epoch = self.session.state.epoch
        self.session.server_changed()
        self.assertFalse(self.session.signed_in)
        self.assertGreater(self.session.state.epoch, epoch)

    async def test_a_refused_read_signs_the_window_out(self):
        client.set_account("jellyfin", self.account)
        await self.session.restore()

        def refused():
            client.set_account("jellyfin", None)  # (the core drops a refused token)
            raise mediaserver.SignInRequired()

        with self.assertRaises(mediaserver.SignInRequired):
            await self.session.call(refused)
        self.assertFalse(self.session.signed_in)
        self.assertTrue(self.session.state.error)


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(HAS_FLET, "Flet required")
class ReporterTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        from app.ui.stores import media_playback

        self.signed = object()
        patcher = patch.object(media_playback.client, "account", side_effect=lambda _kind: self.signed)
        patcher.start()
        self.addCleanup(patcher.stop)

    async def test_start_progress_and_one_stop(self):
        from app.core.mediaserver import models, playback
        from app.ui.stores import media_playback

        tasks = []
        home = Mock()
        shell = SimpleNamespace(page=SimpleNamespace(run_task=lambda fn, *a: tasks.append((fn, a))),
                                media_homes={"emby": home},
                                media_accounts={"emby": SimpleNamespace(state=SimpleNamespace(epoch=0))})
        item = models.parse_item("emby", {"Id": "7", "Name": "Clip", "Type": "Video", "RunTimeTicks": 600_000_000})
        reporter = media_playback.PlaybackReporter(shell, item)
        reporter.stop()  # never started: nothing to report
        self.assertEqual(tasks, [])
        clock = iter([0.0, 3.0, 12.0])
        with patch.object(media_playback.time, "monotonic", side_effect=lambda: next(clock)):
            reporter.position(1000)
            reporter.position(4000)
            reporter.position(13000)
        self.assertEqual([args[0] for _fn, args in tasks], [playback.report_start, playback.report_progress])
        reporter.stop(ended=True)
        reporter.stop()
        self.assertEqual(tasks[-1][1], (playback.report_stop, 60_000))
        self.assertEqual(len(tasks), 3)
        home.stale.assert_called_once()


@unittest.skipUnless(HAS_FLET, "Flet required")
class SharedReportTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        from app.ui.stores import media_playback

        self.signed = object()
        patcher = patch.object(media_playback.client, "account", side_effect=lambda _kind: self.signed)
        patcher.start()
        self.addCleanup(patcher.stop)

    async def test_one_report_across_players_and_none_for_other_sites(self):
        from app.core.mediaserver import models, playback
        from app.ui.stores import media_playback

        tasks = []
        shell = SimpleNamespace(page=SimpleNamespace(run_task=lambda fn, *a: tasks.append((fn, a))),
                                media_homes={}, media_accounts={"emby": SimpleNamespace(state=SimpleNamespace(epoch=0))})
        reports = media_playback.MediaReports(shell)
        item = models.parse_item("emby", {"Id": "7", "Name": "Clip", "Type": "Video", "RunTimeTicks": 600_000_000})
        reports.position("abc123", 1000)  # an Iwara video: nothing
        self.assertEqual(tasks, [])
        reports.register(item)
        reports.position("emby-7", 1000)  # the page's player
        reports.position("emby-7", 2000)  # the corner player goes on with the same report
        self.assertEqual([args[0] for _fn, args in tasks], [playback.report_start])
        reports.stop("emby-7")
        reports.stop("emby-7")
        self.assertEqual([args[0] for _fn, args in tasks], [playback.report_start, playback.report_stop])
        reports.register(item)  # played again from its page
        reports.position("emby-7", 5000)  # a new report
        self.assertEqual(tasks[-1][1][0], playback.report_start)

    async def test_no_report_while_paused_or_under_another_account(self):
        from app.core.mediaserver import models, playback
        from app.ui.stores import media_playback

        tasks = []
        account = SimpleNamespace(state=SimpleNamespace(epoch=0))
        shell = SimpleNamespace(page=SimpleNamespace(run_task=lambda fn, *a: tasks.append((fn, a))),
                                media_homes={}, media_accounts={"emby": account})
        reports = media_playback.MediaReports(shell)
        item = models.parse_item("emby", {"Id": "7", "Name": "Clip", "Type": "Video", "RunTimeTicks": 600_000_000})
        reports.register(item)
        reports.position("emby-7", 60_000, playing=False)  # ended (or paused) before playing: no new play
        self.assertEqual(tasks, [])
        reports.position("emby-7", 1000)
        reports.position("emby-7", 2000, playing=False)  # paused: told at once
        self.assertEqual([(args[0], args[-1]) for _fn, args in tasks][1:], [(playback.report_progress, True)])
        self.signed = object()  # signed in as someone else (in another window: this one's epoch is the same)
        reports.position("emby-7", 3000)
        reports.position("emby-7", 4000)  # the same play goes on: still nothing, and no new report
        reports.stop("emby-7")
        self.assertEqual(len(tasks), 2)  # nothing for the new account
        reports.register(item)
        reports.position("emby-7", 0)  # a new play: under the new account
        self.assertEqual(tasks[-1][1][0], playback.report_start)

    async def test_a_lookup_keeps_the_account_the_play_began_under(self):
        from app.core.mediaserver import models
        from app.ui.stores import media_playback

        tasks = []
        shell = SimpleNamespace(page=SimpleNamespace(run_task=lambda fn, *a: tasks.append((fn, a))),
                                media_homes={}, media_accounts={"emby": SimpleNamespace(state=SimpleNamespace(epoch=0))})
        reports = media_playback.MediaReports(shell)
        first = self.signed
        reports.position("emby-7", 1000)  # a library play: looked up under the account signed in now
        self.assertIs(tasks[0][1][1], first)
        self.signed = object()  # another window signs in as someone else before the lookup ends
        item = models.parse_item("emby", {"Id": "7", "Name": "Clip", "Type": "Video"})
        with patch("app.core.mediaserver.browse.item", side_effect=RuntimeError):
            await tasks[0][0](*tasks[0][1])  # it failed
        reports.position("emby-7", 2000)  # a retry: still under the first account
        self.assertIs(tasks[1][1][1], first)
        with patch("app.core.mediaserver.browse.item", return_value=item):
            await tasks[1][0](*tasks[1][1])
        reports.position("emby-7", 3000)
        self.assertEqual(len(tasks), 2)  # bound to the first account, which is no longer in use: nothing sent
        self.assertIsNone(media_playback.PlaybackReporter(shell, item, None).account)  # begun signed out

    async def test_an_unknown_item_is_looked_up_first(self):
        from app.ui.stores import media_playback

        tasks = []
        shell = SimpleNamespace(page=SimpleNamespace(run_task=lambda fn, *a: tasks.append((fn, a))))
        reports = media_playback.MediaReports(shell)
        reports.position("jellyfin-ab", 1000)
        reports.position("jellyfin-ab", 2000)
        self.assertEqual(len(tasks), 1)  # one lookup, no report yet
        self.assertEqual(tasks[0][0].__name__, "_load")
