"""An agent's site sign-ins run on the window's event loop (ui/services/agent_accounts.py)."""

from __future__ import annotations

import asyncio
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

from app.mcp.schema import ToolError
from app.ui.services import agent_accounts


class Session:
    def __init__(self):
        self.signed_in = False
        self.state = SimpleNamespace(error="", remembered=False)
        self.thread = None

    async def sign_in(self, name, password, remember):
        self.thread = threading.current_thread()
        done = password == "right"
        self.signed_in = self.signed_in or done
        self.state.error = "" if done else "Wrong password"
        return done

    async def restore(self):
        return None


class WindowAccountsTests(unittest.TestCase):
    def setUp(self):
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self.loop.run_forever, daemon=True)
        self.thread.start()
        self.session = Session()
        page = SimpleNamespace(run_task=lambda f, *a: asyncio.run_coroutine_threadsafe(f(*a), self.loop))
        shell = SimpleNamespace(page=page, asmr_account=self.session, state=SimpleNamespace(hanime=False))
        for patch in (mock.patch.object(agent_accounts, "mounted_shell", lambda: shell),
                      mock.patch.object(agent_accounts.WindowAccounts, "_sessions", staticmethod(lambda s: {"asmr": s.asmr_account}))):
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(self.thread.join, 5)
        self.addCleanup(self.loop.call_soon_threadsafe, self.loop.stop)
        self.accounts = agent_accounts.WindowAccounts()

    def test_a_password_goes_to_the_window(self):
        with self.assertRaisesRegex(ToolError, "Wrong password"):
            self.accounts.sign_in("asmr", "me", "wrong")
        self.assertEqual(self.accounts.sign_in("asmr", "me", "right"), {"site": "asmr", "signed_in": True})
        self.assertIs(self.session.thread, self.thread)
        self.assertEqual(self.accounts.describe(), [{"site": "asmr", "signed_in": True}])

    def test_a_refused_password_is_told_although_the_last_account_stays(self):
        self.session.signed_in = True
        with self.assertRaisesRegex(ToolError, "Wrong password"):
            self.accounts.sign_in("asmr", "other", "wrong")

    def test_nothing_saved_and_a_site_that_is_off(self):
        with self.assertRaisesRegex(ToolError, "No sign-in is saved"):
            self.accounts.sign_in("asmr", "", "")
        with self.assertRaisesRegex(ToolError, "turned off"):
            self.accounts.sign_in("emby", "", "")


if __name__ == "__main__":
    unittest.main()
