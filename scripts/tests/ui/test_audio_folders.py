"""The page that adds audio folders to the library: what is ticked, a run and its end, and who is offered it."""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import flet as ft

from app.core import asmr
from app.core.asmr import client, folder_import, models
from app.core.history import DownloadHistory
from app.core.net_policy import RequestCancelled, cancellation_requested
from app.presentation.history import audio_folders as text
from app.ui.pages.library import audio_folders as page
from app.ui.stores.audio_folders import AudioFolders

ON = "app.ui.stores.audio_folders.asmr.enabled"


def _states(store) -> list[tuple[str, str]]:
    return [(found.work.code, found.state) for found in store.state.works]


class Case(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(os.path.realpath(folder.name))
        self.history = DownloadHistory(str(self.root / "history.db"))
        self.shell = SimpleNamespace(progress=Mock())
        self.store = AudioFolders(self.shell, SimpleNamespace(manager=SimpleNamespace(history=self.history)))
        self.asked: list[int] = []
        self.answer = lambda work_id: models.parse_work({"id": work_id, "title": f"Work {work_id}", "nsfw": False})
        for patched in (patch(ON, return_value=True), patch.object(client, "work", side_effect=self.ask),
                        patch.object(client, "tracks", return_value=()),
                        patch.object(folder_import, "covers_folder", lambda: self.root / "covers")):
            patched.start()
            self.addCleanup(patched.stop)

    def ask(self, work_id: int):
        self.asked.append(work_id)
        return self.answer(work_id)

    def put(self, code: int, name: str = "01.mp3") -> str:
        path = self.root / "works" / f"RJ{code} Work" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"\0" * 10)
        return str(path.parent)

    async def look(self) -> None:
        await self.store.look(str(self.root / "works"))


class StoreTests(Case):
    async def test_what_there_is_to_do_comes_first_and_ticked(self):
        folders = [self.put(100001 + index) for index in range(4)]
        await self.look()
        self.store.state.chosen = frozenset(folders[1:2])  # known, with details
        await self.store.add()
        self.store.set_ask_site(False)
        self.store.state.chosen = frozenset(folders[2:3])  # known, without them
        await self.store.add()
        self.assertEqual(self.asked, [100002])
        self.put(100002, "02.mp3")
        await self.look()
        self.assertEqual(_states(self.store), [("RJ100001", "new"), ("RJ100004", "new"), ("RJ100002", "more"),
                                               ("RJ100003", "plain")])
        self.assertEqual(self.store.state.chosen, {folders[0], folders[3], folders[1]})
        self.store.set_ask_site(True)  # the site may tell more about the last one
        self.assertEqual(self.store.state.chosen, set(folders))
        with patch(ON, return_value=False):
            self.assertFalse(self.store.asks_site)
            self.assertFalse(self.store.choosable(self.store.state.works[-1]))

    async def test_another_copy_is_listed_but_not_ticked(self):
        self.put(100001)
        await self.look()
        await self.store.add()
        other = self.root / "copies" / "RJ100001"
        other.mkdir(parents=True)
        (other / "01.mp3").write_bytes(b"\0" * 10)
        await self.store.look(str(self.root / "copies"))
        self.assertEqual((_states(self.store), self.store.state.chosen), ([("RJ100001", "elsewhere")], frozenset()))
        self.store.choose_all()
        self.assertEqual(self.store.state.chosen, {str(other)})
        self.store.choose_none()
        self.assertEqual(self.store.state.chosen, frozenset())

    async def test_a_run_reports_each_work_and_leaves_nothing_ticked(self):
        for index in range(3):
            self.put(100001 + index)
        await self.look()
        outcomes, failed = await self.store.add()
        self.assertEqual(([outcome.added for outcome in outcomes], failed), ([1, 1, 1], 0))
        self.assertEqual({state for _code, state in _states(self.store)}, {"known"})
        self.assertEqual((self.store.state.chosen, self.store.state.busy, len(self.store.state.results)), (frozenset(), "", 3))
        self.assertEqual([found.title for found in self.store.state.works], ["Work 100001", "Work 100002", "Work 100003"])
        self.assertEqual(await self.store.add(), ([], 0))

    async def test_the_window_learns_that_files_go_by_other_keys(self):
        self.put(100001)
        await self.look()
        self.store.set_ask_site(False)
        await self.store.add()
        self.shell.progress.read_again.assert_not_called()
        self.store.set_ask_site(True)
        self.store.choose_all()
        outcomes, _failed = await self.store.add()
        self.assertEqual([outcome.completed for outcome in outcomes], [1])
        self.shell.progress.read_again.assert_called_once_with()

    async def test_a_site_that_does_not_answer_ends_the_run_after_two_works(self):
        for index in range(5):
            self.put(100001 + index)

        def answer(work_id: int):
            if work_id != 100002:
                raise asmr.AsmrError("no connection")
            return models.parse_work({"id": work_id, "title": "Work"})

        self.answer = answer
        await self.look()
        outcomes, failed = await self.store.add()
        self.assertEqual(self.asked, [100001, 100002, 100003, 100004])  # one answer in between starts the count again
        self.assertEqual((len(outcomes), failed, self.store.state.report), (1, 3, "no connection"))
        self.assertEqual(len(self.store.state.chosen), 4)  # to try again
        self.answer = lambda work_id: models.parse_work({"id": work_id, "title": "Work"})
        outcomes, failed = await self.store.add()
        self.assertEqual((len(outcomes), failed, self.store.state.report), (4, 0, ""))

    async def test_stop_ends_the_run_with_the_request_it_waits_for(self):
        for index in range(3):
            self.put(100001 + index)

        def answer(work_id: int):
            if work_id == 100002:
                self.store.stop()
                if cancellation_requested():
                    raise RequestCancelled("stopped")
            return models.parse_work({"id": work_id, "title": "Work"})

        self.answer = answer
        await self.look()
        outcomes, failed = await self.store.add()
        self.assertEqual((len(outcomes), failed, self.asked), (1, 0, [100001, 100002]))
        self.assertEqual((len(self.store.state.chosen), self.store.state.busy), (2, ""))

    async def test_the_list_follows_the_library_when_the_page_shows_again(self):
        first, second = self.put(100001), self.put(100002)
        await self.look()
        await self.store.add()
        await self.store.refresh()
        self.assertEqual(len(self.store.state.results), 2)
        self.history.remove_many([key for key in self.history.all_ids() if key.startswith("asmr-100001-")])
        await self.store.refresh()
        self.assertEqual(_states(self.store), [("RJ100001", "new"), ("RJ100002", "known")])
        self.assertEqual((self.store.state.chosen, list(self.store.state.results)), ({first}, [second]))

    async def test_nothing_and_unreadable_folders(self):
        await self.store.look(str(self.root / "missing"))
        self.assertEqual((self.store.state.looked, self.store.state.unreadable, self.store.state.works), (True, 1, []))
        self.assertNotEqual(text.nothing_text(1), text.nothing_text(0))


class PageTests(Case):
    def row(self, state: str, *, result=None, busy: bool = False, enabled: bool = True):
        work = SimpleNamespace(folder="/x/RJ100001", code="RJ100001", work_id=100001, tracks=1, files=[1], size=10)
        self.opened, self.toggled = [], []
        shell = SimpleNamespace(open=self.opened.append)
        self.store.toggle = self.toggled.append
        palette = SimpleNamespace(danger=SimpleNamespace(fg="red"), primary="p", on_surface_variant="v", primary_container="c")
        candidate = folder_import.Candidate(work, state, "Work", 2)
        with patch(ON, return_value=enabled):
            made = page._row(shell, self.store, candidate, False, result, busy, palette)
            made.on_click(None)
        return made.content.controls

    def test_a_tap_ticks_what_can_be_added_and_opens_what_is_there(self):
        self.assertIsInstance(self.row("new")[0].content, ft.Checkbox)
        self.assertEqual((self.toggled, self.opened), (["/x/RJ100001"], []))
        self.row("new", busy=True)
        self.assertEqual((self.toggled, self.opened), ([], []))
        self.assertIsInstance(self.row("known")[0].content, ft.Icon)
        self.assertEqual((self.toggled, self.opened), ([], ["/library/asmr-100001"]))
        self.row("plain", enabled=False)
        self.assertEqual(self.opened, ["/library/asmr-100001"])

    def test_a_failure_is_said_in_the_row(self):
        said = self.row("new", result="no connection")[1].controls[-1]
        self.assertEqual((said.value, said.style.color), ("no connection", "red"))
        said = self.row("known", result=folder_import.Outcome(added=2, unlisted=True))[1].controls[-1]
        self.assertEqual(said.value, text.outcome_text(folder_import.Outcome(added=2, unlisted=True)))

    def test_it_is_offered_where_files_and_library_are_on_this_side(self):
        for downloads, remote, wanted in ((True, False, True), (True, True, False), (False, False, False)):
            caps = SimpleNamespace(downloads=downloads, remote=remote)
            self.assertEqual(page.offered(SimpleNamespace(caps=caps)), wanted)

    def test_a_long_path_keeps_its_end(self):
        self.assertEqual(text.folder_text("/Music/ASMR"), "/Music/ASMR")
        long = "/Volumes/Disk/" + "a folder/" * 9 + "ASMR works"
        short = text.folder_text(long)
        self.assertTrue(short.startswith("…/") and short.endswith("/ASMR works") and len(short) <= 61, short)
        self.assertTrue(text.folder_text(long.replace("/", "\\")).startswith("…\\"))
        self.assertEqual(text.folder_text("x" * 80), "…" + "x" * 60)


class FolderAccessTests(unittest.IsolatedAsyncioTestCase):
    async def access(self, platform, *, given: bool = False, agrees: bool = True, grants: bool = True) -> tuple[bool, int]:
        from app.ui.platform import storage

        screen = SimpleNamespace(platform=platform, web=False)
        asked = AsyncMock(return_value=agrees)
        with patch.object(storage, "android_sdk", AsyncMock(return_value=34)), \
                patch.object(storage, "_granted", AsyncMock(return_value=given)), \
                patch.object(storage, "_request", AsyncMock(return_value=grants)), \
                patch("flet_permission_handler.PermissionHandler", Mock()), \
                patch("app.ui.services.dialogs.confirm", asked):
            return await storage.folder_access(screen), asked.await_count

    async def test_only_android_asks_and_each_time_it_is_missing(self):
        android = ft.PagePlatform.ANDROID
        self.assertEqual(await self.access(ft.PagePlatform.MACOS), (True, 0))
        self.assertEqual(await self.access(android, given=True), (True, 0))
        self.assertEqual(await self.access(android), (True, 1))
        self.assertEqual(await self.access(android, agrees=False), (False, 1))
        self.assertEqual(await self.access(android, grants=False), (False, 1))


if __name__ == "__main__":
    unittest.main()
