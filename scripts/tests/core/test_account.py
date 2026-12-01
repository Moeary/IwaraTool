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

    def test_logout(self):
        manager = _Manager()
        manager.api.token = "tok"
        account.logout(manager)
        self.assertEqual((manager.api.token, manager.logins, self.emitted), (None, [(False, None)], [False]))


def _response(status, data):
    response = mock.Mock(status_code=status, headers={})
    response.json.return_value = data
    return response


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
