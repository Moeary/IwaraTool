"""An ASMR.one account apart from the other sites: its token, lists and the account shown per site."""
from __future__ import annotations

import asyncio
import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from app.config import app_config
from app.core import asmr
from app.core.asmr import account, client

FIXTURE = json.loads((Path(__file__).with_name("asmr_fixtures") / "work.json").read_text(encoding="utf-8"))


def _response(status: int, data=None):
    return Mock(status_code=status, json=Mock(return_value=data if data is not None else {}))


class ClientTokenTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.multiple(type(app_config), asmr_enabled=True, asmr_api_base="https://api.example"))
        self.enterContext(patch.object(asmr, "available", return_value=True))

    def test_an_expired_account_token_is_never_replaced_by_the_guest(self):
        session = Mock()
        session.request.return_value = _response(401)
        with patch.object(client, "_session", return_value=session), patch.object(client, "_login") as guest:
            with self.assertRaises(client.SignInRequired):
                client.request("GET", "/api/review", token="user-token")
        guest.assert_not_called()
        self.assertEqual(session.request.call_args.kwargs["headers"], {"Authorization": "Bearer user-token"})

    def test_sign_in_says_when_the_password_is_wrong(self):
        session = Mock()
        session.post.return_value = _response(401, {"error": "bad"})
        with patch.object(client, "_session", return_value=session):
            with self.assertRaisesRegex(asmr.AsmrError, "password|密码|パスワード"):
                client.sign_in("me", "wrong")

    def test_sign_in_keeps_the_token_name_and_recommender_only(self):
        session = Mock()
        session.post.return_value = _response(200, {"token": "t", "user": {
            "name": "me", "recommenderUuid": "u", "email": "me@example.com", "group": "user"}})
        with patch.object(client, "_session", return_value=session):
            found = account.Account.sign_in("me", "secret")
        stored = json.loads(found.for_storage())
        self.assertEqual(stored, {"token": "t", "name": "me", "uuid": "u"})
        self.assertNotIn("secret", found.for_storage())


class FeedTests(unittest.TestCase):
    def test_lists_keep_to_the_rating(self):
        adult = dict(FIXTURE, id=1, age_category_string="adult", nsfw=True)
        general = dict(FIXTURE, id=2, age_category_string="general", nsfw=False)
        page = {"works": [adult, general], "pagination": {"currentPage": 1, "pageSize": 24, "totalCount": 2}}
        user = account.Account("t")
        with patch.object(client, "request", return_value=page) as request:
            everything = user.feed("progress", "listening", 0, "")
            general_only = user.feed("progress", "", 0, "general")
        self.assertEqual([v.video_id for v in everything.videos], ["asmr-1", "asmr-2"])
        self.assertEqual([v.video_id for v in general_only.videos], ["asmr-2"])
        self.assertEqual(request.call_args_list[0].kwargs["params"]["filter"], "listening")
        self.assertNotIn("filter", request.call_args_list[1].kwargs["params"])
        self.assertEqual(request.call_args.kwargs["token"], "t")

    def test_system_playlists_have_names(self):
        lists = {"playlists": [{"id": "8f87ff60-0798", "name": "__SYS_PLAYLIST_LIKED", "works_count": 8},
                               {"id": "bad id!", "name": "x"}]}
        with patch.object(client, "request", return_value=lists):
            found = account.Account("t").playlists()
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0][0], "8f87ff60-0798")
        self.assertIn("8", found[0][1])

    def test_an_expired_token_ends_the_account(self):
        user = account.Account("t")
        with patch.object(client, "request", side_effect=client.SignInRequired()):
            with self.assertRaises(client.SignInRequired):
                user.feed("recommended")
        self.assertFalse(user.active)


class WorkMarkTests(unittest.TestCase):
    LISTS = [{"id": "aaaa-1", "name": "__SYS_PLAYLIST_LIKED", "exist": True},
             {"id": "bbbb-2", "name": "Rain", "exist": False}]

    def calls(self, request):
        return [(c.args[0], c.args[1], c.kwargs.get("params"), c.kwargs.get("body")) for c in request.call_args_list]

    def test_reads_the_mark_rating_review_and_playlists(self):
        work = {"progress": "listening", "userRating": 4, "review_text": " nice "}
        with patch.object(client, "request", side_effect=[work, self.LISTS]) as request:
            mine = account.Account("t").mine(7)
        liked = account.playlist_label("__SYS_PLAYLIST_LIKED")
        self.assertEqual(mine, account.Mine("listening", 4, True, (("aaaa-1", liked, True), ("bbbb-2", "Rain", False))))
        self.assertEqual(request.call_args_list[1].kwargs["params"], {"workID": 7})

    def test_unknown_values_from_the_site_read_as_none(self):
        with patch.object(client, "request", side_effect=[{"progress": "odd", "userRating": 9}, "x"]):
            self.assertEqual(account.Account("t").mine(7), account.Mine())

    def test_a_mark_and_a_rating_are_put_on_their_own(self):
        user, mine = account.Account("t"), account.Mine()
        with patch.object(client, "request", return_value={}) as request:
            mine = user.set_progress(7, "marked", mine)
            mine = user.set_rating(7, 5, mine)
        self.assertEqual(self.calls(request), [
            ("PUT", "/api/review", {"starOnly": "false", "progressOnly": "true"}, {"work_id": 7, "progress": "marked"}),
            ("PUT", "/api/review", {"starOnly": "true", "progressOnly": "false"}, {"work_id": 7, "rating": 5}),
        ])
        self.assertEqual((mine.progress, mine.rating), ("marked", 5))

    def test_clearing_keeps_the_rest_of_the_review_and_drops_an_empty_one(self):
        user = account.Account("t")
        with patch.object(client, "request", return_value={}) as request:
            left = user.set_progress(7, "", account.Mine("listened", 3))
            gone = user.set_rating(7, 0, left)
            kept = user.set_progress(8, "", account.Mine("listened", note=True))
        self.assertEqual(self.calls(request), [
            ("PUT", "/api/review", {"starOnly": "false", "progressOnly": "true"}, {"work_id": 7, "progress": None}),
            ("DELETE", "/api/review", {"work_id": 7}, None),
            ("PUT", "/api/review", {"starOnly": "false", "progressOnly": "true"}, {"work_id": 8, "progress": None}),
        ])
        self.assertEqual((gone, kept.progress), (account.Mine(), ""))

    def test_playlists_take_the_code_to_add_and_the_number_to_remove(self):
        user = account.Account("t")
        mine = account.Mine(playlists=(("aaaa-1", "Liked", True), ("bbbb-2", "Rain", False)))
        with patch.object(client, "request", return_value={}) as request:
            mine = user.set_in_playlist(7, "RJ007", "bbbb-2", True, mine)
            mine = user.set_in_playlist(7, "RJ007", "aaaa-1", False, mine)
            with self.assertRaises(asmr.AsmrError):
                user.set_in_playlist(7, "RJ007", "other", True, mine)
        self.assertEqual([c[3] for c in self.calls(request)], [{"id": "bbbb-2", "works": ["RJ007"]},
                                                              {"id": "aaaa-1", "works": [7]}])
        self.assertEqual([held for _i, _n, held in mine.playlists], [False, True])

    def test_bad_values_never_reach_the_site(self):
        with patch.object(client, "request") as request:
            for call in (lambda u: u.set_progress(7, "loved", account.Mine()),
                         lambda u: u.set_rating(7, 6, account.Mine())):
                with self.assertRaises(asmr.AsmrError):
                    call(account.Account("t"))
        request.assert_not_called()


class SiteAccountTests(unittest.TestCase):
    def shell(self, provider: str, **state):
        values = dict(provider=provider, hanime=provider == "hanime1", asmr=provider == "asmr", logged_in=True,
                      profile={"name": "iwara-user"}, hanime_name="", asmr_name="", dlsite_signed_in=False,
                      server_names={})
        values.update(state)
        return SimpleNamespace(state=SimpleNamespace(**values))

    def test_each_site_shows_its_own_account(self):
        from app.ui.components.navigation import account_name, account_signed_in

        iwara = self.shell("iwara")
        self.assertEqual((account_name(iwara), account_signed_in(iwara)), ("iwara-user", True))
        guest = self.shell("asmr")  # signed in to Iwara only
        self.assertFalse(account_signed_in(guest))
        self.assertNotEqual(account_name(guest), "iwara-user")
        listener = self.shell("asmr", asmr_name="moe")
        self.assertEqual((account_name(listener), account_signed_in(listener)), ("moe", True))
        self.assertFalse(account_signed_in(self.shell("hanime1", asmr_name="moe")))
        buyer = self.shell("dlsite", asmr_name="moe")
        self.assertFalse(account_signed_in(buyer))
        buyer.state.dlsite_signed_in = True  # (its sign-in names no user)
        self.assertTrue(account_signed_in(buyer))
        server = self.shell("emby", server_names={"jellyfin": "me"})
        self.assertFalse(account_signed_in(server))
        self.assertNotEqual(account_name(server), "iwara-user")
        server.state.server_names = {"emby": "moe"}
        self.assertEqual((account_name(server), account_signed_in(server)), ("moe", True))


class SessionTests(unittest.TestCase):
    def test_sign_in_then_out(self):
        from app.ui.stores.asmr_account import AsmrSession

        state = SimpleNamespace(asmr_name="")
        shell = SimpleNamespace(state=state, caps=SimpleNamespace(native=False, server=True), page=SimpleNamespace(web=False, url="https://nas.example"))
        session = AsmrSession(shell, Mock())
        found = account.Account("t", "moe")
        with patch.object(asmr, "enabled", return_value=True), \
                patch.object(account.Account, "sign_in", return_value=found):
            self.assertTrue(asyncio.run(session.sign_in("moe", "pw", False)))
        self.assertTrue(session.signed_in)
        self.assertEqual(state.asmr_name, "moe")
        epoch = session.state.epoch
        asyncio.run(session.sign_out())
        self.assertFalse(session.signed_in)
        self.assertEqual(state.asmr_name, "")
        self.assertFalse(found.active)
        with patch.object(asmr, "enabled", return_value=True):
            with self.assertRaises(client.SignInRequired):  # a page opened for the old account gets nothing
                asyncio.run(session.call(epoch, lambda instance: instance.name))

    def test_signing_out_while_the_sign_in_is_being_saved_forgets_it(self):
        from app.ui.stores import asmr_account
        from scripts.tests.ui.hanime_fixtures import sign_out_while_saving

        vault = SimpleNamespace(set=AsyncMock(), remove=AsyncMock())
        for name, value in (("_storage", vault), ("_options", {})):
            self.enterContext(patch.object(asmr_account, name, return_value=value))
        self.enterContext(patch.object(asmr, "enabled", return_value=True))
        self.enterContext(patch.object(account.Account, "sign_in", return_value=account.Account("t", "moe", server="")))
        self.enterContext(patch.dict(app_config.__dict__))  # what the session sets goes with the test
        self.enterContext(patch.multiple(type(app_config), asmr_remembered=False, asmr_api_base=""))
        shell = SimpleNamespace(state=SimpleNamespace(asmr_name=""), caps=SimpleNamespace(native=True, server=False),
                                page=SimpleNamespace(web=False, url=""))
        session = asmr_account.AsmrSession(shell, Mock())

        async def run():
            await sign_out_while_saving(vault, lambda: session.sign_in("moe", "pw", True), session.sign_out)

        asyncio.run(run())
        vault.remove.assert_awaited_once()
        self.assertFalse(app_config.asmr_remembered or session.saved_login)

    def test_a_password_is_never_typed_over_plain_http_of_another_machine(self):
        from app.ui.stores.asmr_account import AsmrSession

        shell = SimpleNamespace(state=SimpleNamespace(asmr_name=""), caps=SimpleNamespace(native=False, server=True),
                                page=SimpleNamespace(web=True, url="http://192.168.1.5:8080"))
        session = AsmrSession(shell, Mock())
        with patch.object(asmr, "enabled", return_value=True), \
                patch.object(account.Account, "sign_in", side_effect=AssertionError("sent")):
            self.assertFalse(session.allowed)
            self.assertFalse(asyncio.run(session.sign_in("moe", "pw", False)))
        shell.page.url = "http://localhost:8080"
        with patch.object(asmr, "enabled", return_value=True):
            self.assertTrue(session.allowed)

    def signed_in(self):
        from app.ui.stores.asmr_account import AsmrSession

        tasks = []
        shell = SimpleNamespace(state=SimpleNamespace(asmr_name=""), caps=SimpleNamespace(native=False, server=True),
                                page=SimpleNamespace(web=False, url="https://nas.example", run_task=lambda fn, *a, **k: tasks.append((fn, a, k))))
        session = AsmrSession(shell, Mock())
        self.enterContext(patch.object(asmr, "enabled", return_value=True))
        session._start(account.Account("t", "moe"), remember=False)
        return session, tasks

    def test_the_work_page_marks_change_on_the_site_and_in_the_page(self):
        session, _tasks = self.signed_in()
        with patch.object(account.Account, "mine", return_value=account.Mine(rating=2)):
            asyncio.run(session.load_marks(7))
        self.assertEqual(session.marks.mine, account.Mine(rating=2))
        with patch.object(account.Account, "set_progress", return_value=account.Mine("listened", 2)) as write:
            self.assertTrue(asyncio.run(session.set_progress(7, "listened")))
        self.assertEqual(write.call_args.args[1:], (7, "listened", account.Mine(rating=2)))
        self.assertEqual(session.marks.mine.progress, "listened")
        self.assertFalse(asyncio.run(session.set_rating(8, 3)))  # another work is not on screen
        asyncio.run(session.sign_out())
        self.assertIsNone(session.marks.mine)  # nothing of the account stays after signing out

    def test_a_refused_change_says_so_and_reads_the_site_again(self):
        session, tasks = self.signed_in()
        session.marks.work_id, session.marks.epoch, session.marks.mine = 7, session.state.epoch, account.Mine()
        with patch.object(account.Account, "set_rating", side_effect=asmr.AsmrError("busy")), \
                patch("app.ui.stores.asmr_account.notice") as notice:
            self.assertFalse(asyncio.run(session.set_rating(7, 4)))
        self.assertEqual(notice.call_args.args[1], "error")
        self.assertFalse(session.marks.busy)
        self.assertEqual([fn.__name__ for fn, _a, _k in tasks], ["load_marks"])

    def test_playing_marks_an_unmarked_work_as_listening_once(self):
        session, _tasks = self.signed_in()
        with patch.object(account.Account, "mine", return_value=account.Mine()), \
                patch.object(account.Account, "set_progress", return_value=account.Mine("listening")) as write, \
                patch.multiple(type(app_config), asmr_auto_mark=True):
            asyncio.run(session.played(7, session.state.epoch))
        self.assertEqual(write.call_args.args[1:3], (7, "listening"))
        with patch.object(account.Account, "mine", return_value=account.Mine("listened")), \
                patch.object(account.Account, "set_progress") as again, \
                patch.multiple(type(app_config), asmr_auto_mark=True):
            asyncio.run(session.played(7, session.state.epoch))  # a work with a mark keeps it
        again.assert_not_called()
        with patch.object(account.Account, "mine") as read, patch.multiple(type(app_config), asmr_auto_mark=False):
            asyncio.run(session.played(7, session.state.epoch))  # turned off in Settings
        read.assert_not_called()

    def test_a_mark_is_written_for_the_account_and_work_it_was_meant_for(self):
        session, _tasks = self.signed_in()
        with patch.object(account.Account, "mine") as read, patch.multiple(type(app_config), asmr_auto_mark=True):
            asyncio.run(session.played(7, session.state.epoch - 1))  # played under another sign-in
        read.assert_not_called()
        session.marks.work_id, session.marks.epoch, session.marks.mine = 7, session.state.epoch, account.Mine()

        async def change_then_leave():
            async with session._writes:  # a "Listening" mark is being written
                task = asyncio.ensure_future(session.set_rating(7, 0))
                await asyncio.sleep(0)
                session.marks.work_id, session.marks.mine = 8, account.Mine(rating=3)  # another work opened
            return await task

        with patch.object(account.Account, "set_rating") as write:
            self.assertFalse(asyncio.run(change_then_leave()))
        write.assert_not_called()

    def test_a_kept_sign_in_that_could_not_be_checked_is_tried_again(self):
        from app.ui.stores import asmr_account
        from app.ui.stores.asmr_account import AsmrSession

        shell = SimpleNamespace(state=SimpleNamespace(asmr_name=""), caps=SimpleNamespace(native=True, server=False),
                                page=SimpleNamespace(web=False, url=""))
        session = AsmrSession(shell, Mock())
        session._vault = SimpleNamespace(get=AsyncMock(return_value=account.Account("t", "moe").for_storage()))
        for name, value in (("_remembered", True), ("_options", {})):
            self.enterContext(patch.object(asmr_account, name, return_value=value))
        self.enterContext(patch.object(asmr, "enabled", return_value=True))
        verify = self.enterContext(patch.object(account.Account, "verify", side_effect=asmr.AsmrError("offline")))
        asyncio.run(session.restore())
        self.assertFalse(session.signed_in or session.state.busy)
        self.assertTrue(session.saved_login and session.state.error)  # kept, and the settings say what happened
        verify.side_effect = None
        asyncio.run(session.retry())
        self.assertTrue(session.signed_in)
        self.assertEqual((session.state.error, shell.state.asmr_name), ("", "moe"))

    def test_a_failed_sign_in_shows_why(self):
        from app.ui.stores.asmr_account import AsmrSession

        shell = SimpleNamespace(state=SimpleNamespace(asmr_name=""), caps=SimpleNamespace(native=False, server=True),
                                page=SimpleNamespace(web=False, url="https://nas.example"))
        session = AsmrSession(shell, Mock())
        with patch.object(asmr, "enabled", return_value=True), \
                patch.object(account.Account, "sign_in", side_effect=asmr.AsmrError("用户名或密码错误。")):
            self.assertFalse(asyncio.run(session.sign_in("moe", "pw", False)))
        self.assertEqual(session.state.error, "用户名或密码错误。")
        self.assertFalse(session.signed_in)


if __name__ == "__main__":
    unittest.main()
