"""An ASMR.one account apart from the other sites: its token, lists and the account shown per site."""
from __future__ import annotations

import asyncio
import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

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


class SiteAccountTests(unittest.TestCase):
    def shell(self, provider: str, **state):
        values = dict(provider=provider, hanime=provider == "hanime1", asmr=provider == "asmr", logged_in=True,
                      profile={"name": "iwara-user"}, hanime_name="", asmr_name="")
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


class SessionTests(unittest.TestCase):
    def test_sign_in_then_out(self):
        from app.ui.stores.asmr_account import AsmrSession

        state = SimpleNamespace(asmr_name="")
        shell = SimpleNamespace(state=state, caps=SimpleNamespace(native=False), page=SimpleNamespace(web=False))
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

    def test_a_failed_sign_in_shows_why(self):
        from app.ui.stores.asmr_account import AsmrSession

        shell = SimpleNamespace(state=SimpleNamespace(asmr_name=""), caps=SimpleNamespace(native=False),
                                page=SimpleNamespace(web=False))
        session = AsmrSession(shell, Mock())
        with patch.object(asmr, "enabled", return_value=True), \
                patch.object(account.Account, "sign_in", side_effect=asmr.AsmrError("用户名或密码错误。")):
            self.assertFalse(asyncio.run(session.sign_in("moe", "pw", False)))
        self.assertEqual(session.state.error, "用户名或密码错误。")
        self.assertFalse(session.signed_in)


if __name__ == "__main__":
    unittest.main()
