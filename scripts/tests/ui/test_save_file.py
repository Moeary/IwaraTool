"""Saving a list as CSV: where the file goes on each kind of device, and what the notice says."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import flet as ft

from app.ui.services import save_file


class ExportCsvTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.notice = self.enterContext(patch.object(save_file, "notice"))
        self.dialog = AsyncMock()
        self.enterContext(patch.object(ft, "FilePicker", lambda: SimpleNamespace(save_file=self.dialog)))

    def shell(self, *, desktop: bool = False, web: bool = False) -> SimpleNamespace:
        return SimpleNamespace(page=None, caps=SimpleNamespace(desktop=desktop, native=not web, web=web))

    async def write(self, path: str) -> int:
        Path(path).write_text("a,b", encoding="utf-8")
        return 3

    async def test_a_desktop_app_writes_to_the_place_chosen(self):
        with tempfile.TemporaryDirectory() as folder:
            self.dialog.return_value = str(Path(folder) / "list.csv")
            await save_file.export_csv(self.shell(desktop=True), self.write, "list.csv")
            self.assertEqual(Path(self.dialog.return_value).read_text(encoding="utf-8"), "a,b")
        self.assertEqual(self.notice.call_args.args[1], "success")
        self.assertIn(self.dialog.return_value, self.notice.call_args.args[3])

    async def test_a_phone_and_a_browser_get_the_contents(self):
        for shell, returned, where in ((self.shell(), "/storage/list.csv", "/storage/list.csv"),
                                       (self.shell(desktop=True, web=True), None, "list.csv")):
            self.dialog.return_value = returned
            await save_file.export_csv(shell, self.write, "list.csv")
            self.assertEqual(self.dialog.await_args.kwargs["src_bytes"], b"a,b")
            self.assertIn(where, self.notice.call_args.args[3])

    async def test_cancelled_says_nothing_and_a_failure_says_why(self):
        self.dialog.return_value = None
        await save_file.export_csv(self.shell(desktop=True), self.write, "list.csv")
        self.notice.assert_not_called()
        self.dialog.return_value = "/x/list.csv"
        await save_file.export_csv(self.shell(desktop=True), AsyncMock(side_effect=OSError("disk full")), "list.csv")
        self.assertEqual((self.notice.call_args.args[1], self.notice.call_args.args[3]), ("error", "disk full"))


if __name__ == "__main__":
    unittest.main()
