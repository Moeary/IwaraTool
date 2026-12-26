"""A work's PDF page by page on Android, and its documents handed to other programs."""
from __future__ import annotations

import asyncio
import os
import re
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import flet as ft

from app.core.asmr.models import IMAGE, OTHER, TEXT, Node
from app.presentation.history import asmr_works
from app.ui.pages.detail import asmr_documents, asmr_pdf, asmr_preview
from app.ui.pages.library import work as library_work
from app.ui.platform.android_files import LOCKED
from scripts.tests.ui.test_asmr_text import texts

BOOK, ZIP, WORD = Node(OTHER, "台本.pdf", (), "6"), Node(OTHER, "extra.zip", (), "7"), Node(TEXT, "script.docx", (), "8")
TOOLS = Path(__file__).resolve().parents[2] / "tools"


def shell(*, mobile=True, native=True):
    page = SimpleNamespace(width=360, height=800, show_dialog=lambda dialog: setattr(dialog, "open", True), pop_dialog=Mock(),
                           theme_mode=ft.ThemeMode.LIGHT, platform_brightness=ft.Brightness.LIGHT,
                           run_task=lambda fn, *args: asyncio.ensure_future(fn(*args)))
    caps = SimpleNamespace(mobile=mobile, desktop=not mobile, native=native, web=not native, wasm=False)
    return SimpleNamespace(page=page, key_capture=None, caps=caps,
                           audio=SimpleNamespace(manager=None, backdrop=SimpleNamespace(available=True)))


class PdfTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.files = SimpleNamespace(open_pdf=AsyncMock(return_value=12), close_pdf=AsyncMock(), open_with=AsyncMock(return_value=True),
                                     pdf_page=AsyncMock(side_effect=lambda index: b"\xff\xd8\xff%d" % index))
        self.data = b"%PDF-1.7 ..."
        for module in (asmr_pdf, asmr_documents):
            self.enterContext(patch.object(module, "AndroidFiles", return_value=self.files))
        self.enterContext(patch.object(asmr_documents, "fetch", side_effect=lambda *_a: self.data))
        self.enterContext(patch("app.core.playback.video_player.downloaded_target", return_value=""))
        self.notice = self.enterContext(patch.object(asmr_pdf, "notice"))

    async def view(self):
        viewer = asmr_pdf.PdfViewer(shell(), 7, BOOK)
        viewer.open()
        await self.settle(viewer)
        return viewer

    async def settle(self, viewer) -> None:
        async with asyncio.timeout(5):
            while viewer._loading:
                await asyncio.sleep(0.005)

    def shown(self, viewer):
        content = viewer.picture.content
        return content.content.content.src if isinstance(content, ft.InteractiveViewer) else texts(viewer.picture)

    async def test_the_pages_are_turned_like_pictures_and_the_next_one_waits(self):
        viewer = await self.view()
        self.assertEqual((self.shown(viewer), viewer.count.value), (b"\xff\xd8\xff0", "1 / 12"))
        self.assertEqual((viewer.back.visible, viewer.ahead.visible, viewer.slider.visible), (False, True, True))
        self.assertEqual(sorted(viewer._data), [0, 1])
        viewer.step(1)
        self.assertEqual((self.shown(viewer), viewer.slider.value), (b"\xff\xd8\xff1", 2))
        viewer.slider.on_change_end(SimpleNamespace(control=SimpleNamespace(value=12.0)))
        await self.settle(viewer)
        self.assertEqual((self.shown(viewer), viewer.count.value, viewer.ahead.visible), (b"\xff\xd8\xff11", "12 / 12", False))
        self.files.open_pdf.assert_awaited_once()

    async def test_the_file_goes_with_the_viewer_and_the_document_is_closed(self):
        viewer = await self.view()
        path = self.files.open_pdf.await_args.args[0]
        self.assertTrue(os.path.isfile(path))
        viewer.close()
        await asyncio.sleep(0.01)
        self.files.close_pdf.assert_awaited_once()
        self.assertFalse(os.path.exists(os.path.dirname(path)))

    async def test_closed_while_it_opens_leaves_nothing_behind(self):
        opened = asyncio.Event()

        async def slow(_path):
            await opened.wait()
            return 12

        self.files.open_pdf = AsyncMock(side_effect=slow)
        viewer = asmr_pdf.PdfViewer(shell(), 7, BOOK)
        viewer.open()
        async with asyncio.timeout(5):
            while not self.files.open_pdf.await_args:
                await asyncio.sleep(0.005)
        viewer.close()
        opened.set()
        await asyncio.sleep(0.01)
        self.files.close_pdf.assert_awaited_once()
        self.assertFalse(os.path.exists(self.files.open_pdf.await_args.args[0]))

    async def test_what_cannot_be_shown_says_why_and_can_go_to_another_app(self):
        for pages, words in ((LOCKED, "密码|password|パスワード"), (0, "其他应用|another app|別のアプリ"),
                             (RuntimeError("no such service"), "其他应用|another app|別のアプリ")):
            with self.subTest(pages):
                self.files.open_pdf = AsyncMock(side_effect=[pages])
                viewer = await self.view()
                self.assertRegex(self.shown(viewer)[0], words)
                self.assertFalse(viewer.outside.disabled)
        await viewer.hand_on()
        path, name, kind = self.files.open_with.await_args.args
        self.assertTrue(path.endswith("7-6.pdf"))
        self.assertEqual((name, kind), ("台本.pdf", "application/pdf"))
        self.notice.assert_not_called()
        self.files.open_with.return_value = False  # no app for it
        await viewer.hand_on()
        self.notice.assert_called_once()

    async def test_a_file_that_is_no_pdf_reaches_no_program(self):
        self.data = b"MZ"
        viewer = await self.view()
        self.assertEqual(len(self.shown(viewer)), 1)
        self.assertTrue(viewer.outside.disabled)
        self.files.open_pdf.assert_not_awaited()


class DocumentTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch("app.core.playback.video_player.downloaded_target", return_value=""))
        self.notice = self.enterContext(patch.object(asmr_documents, "notice"))

    def test_a_tap_always_answers(self):
        cases = [  # (the file, the device, what happens)
            (BOOK, shell(), "pages"), (BOOK, shell(mobile=False), "outside"), (BOOK, shell(native=False), "outside"),
            (WORD, shell(), "outside"), (ZIP, shell(), "notice"), (Node(IMAGE, "a.jpg", (), "5"), shell(), "viewer"),
            (Node(TEXT, "a.txt", (), "4"), shell(), "viewer")]
        for node, device, outcome in cases:
            with self.subTest(node.title, outcome=outcome), patch.object(asmr_preview, "notice") as notice, \
                    patch.object(asmr_preview, "preview_file") as viewer, patch.object(asmr_preview, "PdfViewer") as pages, \
                    patch.object(device.page, "run_task") as outside:
                asmr_preview.look_at(device, None, 7, node, (node,))
                called = {"notice": notice.called, "viewer": viewer.called, "pages": pages.called, "outside": outside.called}
                self.assertEqual([name for name, was in called.items() if was], [outcome])

    async def test_only_what_its_name_says_is_handed_to_the_computers_program(self):
        with patch("app.core.playback.video_player.open_with_system") as opened:
            for node, data, handed in ((BOOK, b"MZ", False), (WORD, b"%PDF-1.7", False), (WORD, b"PK\x03\x04", True),
                                       (BOOK, b"%PDF-1.7", True)):
                opened.reset_mock()
                with self.subTest(node.title, data=data), patch.object(asmr_documents, "fetch", return_value=data):
                    await asmr_documents.open_outside(shell(mobile=False), 7, node)
                    self.assertEqual(opened.called, handed)
            path = opened.call_args.args[0]
        self.assertTrue(path.endswith("7-6.pdf"))
        asmr_documents.shutil.rmtree(os.path.dirname(path))

    async def test_a_downloaded_copy_goes_as_it_is_when_it_is_what_its_name_says(self):
        with tempfile.TemporaryDirectory() as folder, \
                patch("app.core.playback.video_player.open_with_system") as opened:
            for name, data, handed in (("台本.pdf", b"%PDF-1.7", True), ("台本.pdf", b"MZ", False), ("台本.exe", b"%PDF", False)):
                opened.reset_mock()
                path = Path(folder) / name
                path.write_bytes(data)
                with self.subTest(name, data=data), \
                        patch("app.core.playback.video_player.downloaded_target", return_value=str(path)):
                    await asmr_documents.open_outside(shell(mobile=False), 7, BOOK)
                    self.assertEqual([call.args[0] for call in opened.call_args_list], [str(path)] if handed else [])
                    self.assertTrue(path.exists())

    async def test_a_browser_gets_the_file_itself(self):
        picker = SimpleNamespace(save_file=AsyncMock())
        with patch.object(asmr_documents, "fetch", return_value=b"%PDF-1.7"), \
                patch.object(asmr_documents.ft, "FilePicker", return_value=picker):
            await asmr_documents.open_outside(shell(native=False), 7, BOOK)
        picker.save_file.assert_awaited_once_with(file_name="台本.pdf", src_bytes=b"%PDF-1.7")


class LibraryTests(unittest.TestCase):
    """A downloaded work's own files open from its library record, without the site."""

    def setUp(self):
        names = {"4": "01.mp3", "5": "Images/a.jpg", "6": "台本.pdf", "7": "extra.zip", "8": "Images/b.PNG", "9": "a.txt"}
        self.record = {"video_id": "asmr-7", "native_id": "7", "title": "Tea House", asmr_works.FILES: [
            {"video_id": f"asmr-7-{number}", "path": path, "title": path.rsplit("/", 1)[-1]} for number, path in names.items()]}
        self.shell = shell()
        self.shell.state = SimpleNamespace(rating="all")
        self.shell.library = SimpleNamespace(states={f"asmr-7-{number}": ("", "ok", "", True) for number in names})

    def test_an_adult_work_stays_closed_under_sfw(self):
        with patch.object(library_work, "notice") as notice:
            self.shell.state.rating = "general"
            self.assertIsNone(self.look("5"))  # (its age is not known: taken for adult, as on its page)
            notice.assert_called_once()
            self.record[asmr_works.WORK] = {"age": "general"}
            self.assertIsNotNone(self.look("5"))

    def look(self, number: str):
        with patch.object(library_work, "look_at") as look_at:
            library_work.look_at_file(self.shell, self.record, f"asmr-7-{number}")
        return look_at.call_args and look_at.call_args.args[3:]

    def test_pictures_lead_to_each_other(self):
        node, nodes = self.look("5")
        self.assertEqual([item.title for item in nodes if item.kind == IMAGE], ["a.jpg", "b.PNG"])
        self.assertEqual((node.title, node.key(7)), ("a.jpg", "asmr-7-5"))
        self.assertFalse(node.download_url or node.stream_url)  # nothing to ask the site for

    def test_a_file_that_cannot_be_read_here_is_left_out(self):
        self.shell.library.states["asmr-7-6"] = ("", "moved", "", False)
        self.shell.library.states["asmr-7-8"] = ("", "remote", "", False)  # plays from the aria2 host at most
        self.assertIsNone(self.look("6"))
        self.assertEqual([item.title for item in self.look("5")[1] if item.kind == IMAGE], ["a.jpg"])

    def test_only_what_opens_can_be_tapped(self):
        _work, nodes = asmr_works.work_and_nodes(self.record)
        self.assertEqual({node.title for node in nodes if asmr_preview.opens(library_work._shown(node))},
                         {"a.jpg", "b.PNG", "台本.pdf", "a.txt"})


class WiringTests(unittest.TestCase):
    def test_what_python_asks_for_is_what_android_answers(self):
        python = (TOOLS.parents[1] / "app/ui/platform/android_files.py").read_text(encoding="utf-8")
        kotlin = (TOOLS / "android/WorkFiles.kt").read_text(encoding="utf-8")
        asked = set(re.findall(r'_invoke_method\("(\w+)"', python))
        self.assertEqual(asked, {"open_pdf", "pdf_page", "close_pdf", "open_with"})
        answered = {branch or test for branch, test in re.findall(r'"(\w+)" ->|call\.method == "(\w+)"', kotlin)}
        self.assertEqual(asked, answered)
        named = set(re.findall(r'(?:number|text)\(call, "(\w+)"\)', kotlin))
        self.assertEqual(named, set(re.findall(r'"(\w+)": ', python)))
        channel = "io.github.moeary.iwaratool/files"
        self.assertIn(channel, kotlin)
        self.assertIn(channel, (TOOLS / "site_login.dart").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
