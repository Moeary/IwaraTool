"""The packaged build's self-check, on a machine whose windows draw nothing (GitHub's macOS ones)."""
from __future__ import annotations

import asyncio
import os
import unittest
from unittest import mock

from app.ui import desktop_check


class DesktopCheckTests(unittest.TestCase):
    def run_with(self, lyrics: dict) -> tuple[dict, list[str]]:
        called: list[str] = []

        async def lyrics_view(_page, report) -> None:
            report.update(lyrics)

        def step(name: str):
            async def check(_page, _report) -> None:
                called.append(name)

            return check

        with (mock.patch.object(desktop_check, "_lyrics_view", lyrics_view),
              mock.patch.object(desktop_check, "_backdrop_view", step("backdrop")),
              mock.patch.object(desktop_check, "_client_errors", step("client errors")),
              mock.patch.object(desktop_check, "_translation"), mock.patch.object(desktop_check, "_login_item"),
              mock.patch.object(desktop_check.tray, "available", lambda: False),
              mock.patch.object(desktop_check.system_notify, "notify", lambda *_args: True),
              mock.patch.object(desktop_check.failures, "recent", []),
              mock.patch.dict(os.environ, {"IWARATOOL_SMOKE_TRACKS": ""})):
            return asyncio.run(desktop_check.run(mock.Mock())), called

    def test_what_has_to_be_drawn_is_left_out_where_nothing_is(self):
        # A control is built with a frame; asked without one it would answer nothing, and fail the release.
        report, called = self.run_with({"lyrics_check": "inconclusive: this window draws no frames"})
        self.assertEqual((called, report["failures"]), ([], []))

    def test_and_checked_everywhere_else(self):
        report, called = self.run_with({"lyrics_view": [97.5, 253.5]})
        self.assertEqual((called, report["failures"]), (["backdrop", "client errors"], []))


if __name__ == "__main__":
    unittest.main()
