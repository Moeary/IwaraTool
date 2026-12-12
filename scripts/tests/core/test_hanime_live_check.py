"""The opt-in live check must never echo a login, even for a bare session."""
from __future__ import annotations

import io
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from app.core.hanime1.account import COOKIE
from app.core.search.personal import CollectionPage
from scripts.tools import hanime_live_check as check


class LiveCheckTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.saved = Path(folder) / "session"
        self.enterContext(patch.object(check, "SAVED", self.saved))
        self.output = self.enterContext(redirect_stdout(io.StringIO()))

    def test_recheck_prints_only_a_name_and_keeps_the_first_sign_in_time(self):
        check._save("first-session", since=1000)
        with patch.object(check, "_check", return_value=("new-session", True)):
            self.assertEqual(check._recheck(), 0)
        self.assertEqual(self.saved.read_text().splitlines(), ["1000", "new-session"])
        if os.name == "posix":
            self.assertEqual(self.saved.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.output.getvalue().count(COOKIE), 2)
        self.assertNotIn("first-session", self.output.getvalue())
        self.assertNotIn("new-session", self.output.getvalue())

    def test_keeps_only_login_cookies_and_writes_atomically(self):
        remember = "remember_web_" + "a" * 40
        check._save(f"Cookie: {COOKIE}=session-123; other=other-123; {remember}=remember-123")
        before = self.saved.read_text()
        self.assertNotIn("other", before)
        self.assertEqual(check._names(before.splitlines()[1]), f"{COOKIE}, {remember}")
        with patch.object(os, "replace", side_effect=OSError), self.assertRaises(OSError):
            check._save("another-login")
        self.assertEqual(self.saved.read_text(), before)
        self.assertEqual(list(self.saved.parent.iterdir()), [self.saved])

    def test_a_failed_feed_does_not_skip_other_feeds_or_discard_a_verified_login(self):
        with patch("app.core.hanime1.account.Account") as factory:
            account = factory.return_value
            account.feed.side_effect = [CollectionPage(), ValueError("secret-in-exception"), CollectionPage()]
            account.for_storage.return_value = "rotated-session"
            self.assertEqual(check._check("fake-session", feeds=True), ("rotated-session", False))
            self.assertEqual(account.feed.call_count, 3)
            account.close.assert_called_once()
        self.assertNotIn("secret-in-exception", self.output.getvalue())
        self.assertIn("updates: failed", self.output.getvalue())
        self.assertIn("playlists: 0 videos", self.output.getvalue())
