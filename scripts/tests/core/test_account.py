"""Shared sign-in steps: save, announce, restore."""

from __future__ import annotations

import base64
import json
import time
import unittest
from unittest import mock

from app.core import account
from app.core.api.client import IwaraAPI
from app.core.api.endpoints import BASE_API
from app.i18n import pinned_language


class _Api:
    def __init__(self, ok=True):
        self.ok = ok
        self.token = None
        self.refresh_token = ""
        self.cached_valid = True

    @property
    def has_session(self):
        return bool(self.refresh_token)

    def login(self, credential, password):
        if self.ok:
            self.token = "tok"
            self.refresh_token = "refresh"
            return True, ""
        return False, "bad password"

    def login_with_token(self, _token):
        return self.login("", "")

    def get_current_user(self):
        return ({"username": "browser_me"}, "") if self.token else (None, "not signed in")

    def logout(self):
        self.token = None
        self.refresh_token = ""

    def validate_auth(self):
        return self.cached_valid


class _Manager:
    def __init__(self, ok=True, cached=False):
        self.api = _Api(ok)
        self.cached = cached
        self.pending = []
        self.logins = []

    def set_login_pending(self, pending):
        self.pending.append(pending)

    def set_login(self, logged_in, token=None):
        self.logins.append((logged_in, token))
        if not logged_in:
            self.api.logout()

    def _api_call(self, name, *args):
        return getattr(self.api, name)(*args)

    def restore_cached_login(self):
        return self.cached


class _Config:
    auth_enabled = False
    username = ""
    password = ""


class AccountTests(unittest.TestCase):
    def setUp(self):
        self.config = _Config()
        self.emitted = []
        bus = mock.MagicMock()
        bus.login_state_changed.emit.side_effect = lambda v: self.emitted.append(v)
        for patch in (mock.patch.object(account, "app_config", self.config), mock.patch.object(account, "signal_bus", bus)):
            patch.start()
            self.addCleanup(patch.stop)

    def test_successful_login_saves_and_announces(self):
        manager = _Manager()
        self.assertEqual(account.login(manager, " me ", "pw"), (True, ""))
        self.assertEqual((self.config.username, self.config.password, self.config.auth_enabled), ("me", "pw", True))
        self.assertEqual(manager.logins, [(True, "refresh")])
        self.assertEqual(manager.pending, [True, False])
        self.assertEqual(self.emitted, [True])

    def test_failed_login_changes_nothing(self):
        manager = _Manager(ok=False)
        self.assertEqual(account.login(manager, "me", "pw"), (False, "bad password"))
        self.assertEqual((self.config.username, manager.logins, self.emitted), ("", [], []))
        self.assertEqual(manager.pending, [True, False])

    def test_a_browsers_token_signs_in_and_leaves_no_password_of_another_account(self):
        self.config.username, self.config.password = "other", "other-password"
        failed = _Manager(ok=False)
        self.assertEqual(account.login_with_token(failed, "x"), (False, "bad password"))
        self.assertEqual((self.config.username, self.config.password, failed.logins), ("other", "other-password", []))

        manager = _Manager()
        self.assertEqual(account.login_with_token(manager, "x"), (True, ""))
        self.assertEqual((self.config.username, self.config.password, self.config.auth_enabled), ("browser_me", "", True))
        self.assertEqual((manager.logins, manager.pending, self.emitted), ([(True, "refresh")], [True, False], [True]))
        self.assertIsNone(account.saved_credentials())  # nothing to sign in with by itself later

    def test_restore_prefers_the_cached_token_then_saved_credentials(self):
        self.assertTrue(account.restore_login(_Manager(cached=True)))
        self.assertEqual(self.emitted, [True])
        self.assertFalse(account.restore_login(_Manager()))  # nothing saved
        self.config.auth_enabled, self.config.username, self.config.password = True, "me", "pw"
        manager = _Manager()
        self.assertTrue(account.restore_login(manager))
        self.assertTrue(account.is_logged_in(manager))

    def test_rejected_cached_token_is_replaced_using_saved_credentials(self):
        self.config.auth_enabled, self.config.username, self.config.password = True, "me", "pw"
        manager = _Manager(cached=True)
        manager.api.cached_valid = False
        self.assertTrue(account.restore_login(manager))
        self.assertEqual(manager.logins, [(False, None), (True, "refresh")])
        self.assertEqual(self.emitted, [False, True])

    def test_a_login_refused_while_the_app_runs_signs_in_again_or_says_so_unless_another_came(self):
        told = account.signal_bus.desktop_notification_requested.emit
        for ends, password, signed_in, said in ((False, "pw", [], 0), (True, "", [False], 1), (True, "pw", [False, True], 0)):
            with self.subTest(ends=ends, password=password):
                self.emitted.clear()
                told.reset_mock()
                self.config.auth_enabled, self.config.username, self.config.password = True, "me", password
                manager = _Manager()
                manager.end_refused_login = lambda _session, ends=ends: ends
                account.login_refused(manager, object())
                self.assertEqual((self.emitted, told.call_count), (signed_in, said))

    def test_logout(self):
        manager = _Manager()
        manager.api.token = "tok"
        account.logout(manager)
        self.assertEqual((manager.api.token, manager.logins, self.emitted), (None, [(False, None)], [False]))


def _response(status, data):
    response = mock.Mock(status_code=status, headers={})
    response.json.return_value = data
    return response


def _jwt(expires: float) -> str:
    claims = base64.urlsafe_b64encode(json.dumps({"exp": expires}).encode()).decode().rstrip("=")
    return f"fixture.{claims}.signature"


def _bearers(method):
    return [call.kwargs["headers"].get("Authorization") for call in method.call_args_list]


class AccessTokenTests(unittest.TestCase):
    def make_api(self):
        api = IwaraAPI()
        api.scraper.close()
        api.scraper = mock.Mock()
        return api

    def test_like_and_follow_use_the_renewed_access_token_shared_by_workers(self):
        api, peer = self.make_api(), self.make_api()
        api.scraper.post.side_effect = [_response(200, {"token": "refresh"}), _response(200, {"accessToken": "first"})]
        self.assertEqual(api.login("account", "secret"), (True, ""))
        self.assertEqual([c.args[0] for c in api.scraper.post.call_args_list],
                         [f"{BASE_API}/user/login", f"{BASE_API}/user/token"])
        self.assertEqual(_bearers(api.scraper.post), [None, "Bearer refresh"])

        peer.share_auth(api)
        peer.scraper.request.side_effect = [_response(400, {"message": "errors.invalidToken"}), _response(204, None)]
        peer.scraper.post.return_value = _response(200, {"accessToken": "renewed"})
        self.assertEqual(peer.set_liked("video", "v1", True), (True, ""))
        self.assertEqual(_bearers(peer.scraper.request), ["Bearer first", "Bearer renewed"])
        self.assertEqual(_bearers(peer.scraper.post), ["Bearer refresh"])

        api.scraper.request.return_value = _response(204, None)
        self.assertEqual(api.set_following("u1", True), (True, ""))
        self.assertEqual(_bearers(api.scraper.request), ["Bearer renewed"])
        self.assertEqual(api.scraper.post.call_count, 2)

    def test_expired_access_is_renewed_before_a_get_that_could_return_guest_data(self):
        api = self.make_api()
        claims = base64.urlsafe_b64encode(json.dumps({"exp": time.time() - 5}).encode()).decode().rstrip("=")
        api.restore_refresh_token("cached")
        api.scraper.post.side_effect = [
            _response(200, {"accessToken": f"fixture.{claims}.signature"}),
            _response(200, {"accessToken": "fresh"}),
        ]
        self.assertTrue(api.validate_auth())
        api.scraper.get.return_value = _response(200, {"user": {"id": "u1"}})
        self.assertEqual(api.get_current_user(), ({"id": "u1"}, ""))
        self.assertEqual(_bearers(api.scraper.get), ["Bearer fresh"])

    def test_a_browsers_token_is_exchanged_as_it_was_copied(self):
        api, token = self.make_api(), _jwt(time.time() + 3600)
        api.scraper.post.return_value = _response(200, {"accessToken": "access"})
        for copied in (token, f' "{token}"\n', f"Bearer {token}"):
            with self.subTest(copied[:8]):
                self.assertEqual(api.login_with_token(copied), (True, ""))
                self.assertEqual((api.refresh_token, api.token), (token, "access"))
                self.assertEqual(_bearers(api.scraper.post)[-1], f"Bearer {token}")
                api.logout()

    def test_a_token_that_is_none_or_is_refused_changes_nothing_and_says_why(self):
        api = self.make_api()
        api.restore_refresh_token("kept")
        with pinned_language("en"):
            for text, words in (("", "not an Iwara token"), ("me@example.com", "not an Iwara token"),
                                (_jwt(time.time() - 5), "expired")):
                ok, message = api.login_with_token(text)
                self.assertFalse(ok)
                self.assertIn(words, message)
            api.scraper.post.assert_not_called()
            for answer, words in ((_response(403, {"message": "errors.forbidden"}), "did not accept"),
                                  (_response(401, {"message": "errors.invalidToken"}), "did not accept"),
                                  (_response(500, {}), "HTTP 500")):
                api.scraper.post.return_value = answer
                ok, message = api.login_with_token(_jwt(time.time() + 3600))
                self.assertFalse(ok)
                self.assertIn(words, message)
        self.assertEqual(api.refresh_token, "kept")

    def test_a_login_the_site_revoked_ends_and_is_not_taken_for_a_private_video(self):
        api = self.make_api()
        api.restore_refresh_token("revoked")
        api.scraper.post.return_value = _response(403, {"message": "errors.forbidden"})  # what /user/token answers
        api.scraper.get.return_value = _response(200, {"id": "v1", "title": "Public"})
        self.assertFalse(api.validate_auth())
        self.assertEqual(api.get_video_info("v1")[0]["title"], "Public")  # as a guest
        self.assertEqual(_bearers(api.scraper.get), [None])

    def test_a_refusal_is_told_once_whichever_client_finds_out_and_not_to_who_asked(self):
        api, peer = self.make_api(), self.make_api()
        api.on_refused = mock.Mock()
        refused = _response(403, {"message": "errors.forbidden"})
        api.scraper.post.return_value = peer.scraper.post.return_value = refused
        api.restore_refresh_token("first")
        self.assertFalse(api.validate_auth())
        api.on_refused.assert_not_called()
        api.restore_refresh_token("second")
        peer.share_auth(api)
        for _ in range(2):
            peer.set_liked("video", "v1", True)
        api.on_refused.assert_called_once()
        self.assertTrue(api.holds(api.on_refused.call_args.args[0]))
        api.restore_refresh_token("third")
        self.assertFalse(api.holds(api.on_refused.call_args.args[0]))

    def test_logout_invalidates_the_old_workers_without_crossing_accounts(self):
        api, peer = self.make_api(), self.make_api()
        api.restore_refresh_token("old")
        peer.share_auth(api)
        api.logout()
        api.restore_refresh_token("new")
        self.assertFalse(peer.set_liked("video", "v1", True)[0])
        peer.scraper.request.assert_not_called()
        peer.scraper.post.assert_not_called()

    def test_forbidden_post_does_not_refresh_an_access_token(self):
        api = self.make_api()
        api.restore_refresh_token("cached")
        api.scraper.post.return_value = _response(200, {"accessToken": "access"})
        api.scraper.request.return_value = _response(403, {"message": "errors.forbidden"})
        self.assertFalse(api.set_following("u1", True)[0])
        api.scraper.post.assert_called_once()
        api.scraper.request.assert_called_once()


if __name__ == "__main__":
    unittest.main()
