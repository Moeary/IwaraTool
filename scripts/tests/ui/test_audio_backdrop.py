"""What the audio player shows behind its page: whose choice counts, late pictures, levels, and what is kept."""
from __future__ import annotations

import asyncio
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import flet as ft

from app.config import app_config
from app.core import backdrop_pictures, backdrops
from app.core.asmr.models import IMAGE, Node
from app.core.backdrop_pictures import Picture
from app.core.backdrops import AUTO, COVER, DEVICE, NONE, UNSET, WORK, Backdrop, WorkBackdrops, dimming
from app.core.play_history import PlayHistory
from app.ui.components import audio_backdrop, audio_backdrop_sheet
from app.ui.pages.detail import asmr_pictures
from app.ui.platform.capabilities import Capabilities
from app.ui.stores import audio_backdrop as audio_store
from app.ui.stores.audio import AudioSession
from app.ui.tokens import LIGHT

PNG = b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR\0\0\0\x09\0\0\0\x05"
SCENE = Node(IMAGE, "Scene.png", (), "93", size=9, download_url="x")


class DimmingTests(unittest.TestCase):
    def test_text_stays_readable_on_any_picture_and_a_calm_one_shows_more(self):
        self.assertEqual([dimming(tones, True) for tones in ((0, 40), (30, 130), (0, 255), (255, 255))], [50, 52, 78, 78])
        self.assertEqual([dimming(tones, False) for tones in ((230, 255), (140, 200), (0, 255), (0, 0))], [50, 64, 84, 84])
        for tone in range(256):
            for page, dark in ((19, True), (247, False)):
                seen = page + (tone - page) * (1 - dimming((tone, tone), dark) / 100)
                self.assertTrue(seen < 74 if dark else seen > 206, (tone, dark, seen))


class Backdrops(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(backdrops.save_everywhere, Backdrop())
        self.folder = Path(folder.name)
        self.enterContext(patch.object(backdrop_pictures, "device_folder", return_value=self.folder / "device"))
        self.enterContext(patch.object(backdrop_pictures, "cache_folder", return_value=self.folder / "cache"))
        self.history = PlayHistory(str(self.folder / "history.db"))
        self.found = {AUTO: Picture(AUTO, "/auto.png", "auto.png", 40, 30, "1")}
        self.hold: dict[str, threading.Event] = {}
        self.enterContext(patch.object(backdrop_pictures.WorkPictures, "automatic", lambda pictures: self.automatic(pictures)))
        self.enterContext(patch.object(backdrop_pictures.WorkPictures, "chosen", lambda _s, picture: self.found.get(picture)))
        self.session = self.start()
        self.backdrop = self.session.backdrop

    def automatic(self, pictures):
        if pictures.key in self.hold:
            self.hold[pictures.key].wait(2)
        return self.found.get(pictures.key, self.found[AUTO])

    def start(self, host="native", history=None):
        shell = SimpleNamespace(page=Mock(), caps=Capabilities("android", host),
                                play_history=SimpleNamespace(core=history or self.history))
        session = AudioSession(shell, None)
        session._nodes = (SCENE,)
        return session

    @property
    def shown(self):
        return self.backdrop.state.picture.source


class ChoosingTests(Backdrops):
    async def test_the_works_own_then_the_one_for_all_then_the_one_with_the_most_pixels(self):
        await self.backdrop.show("asmr-7")
        self.assertEqual((self.shown, self.backdrop.state.picture.name, self.backdrop.state.loading), (AUTO, "auto.png", False))
        self.assertEqual(self.backdrop.state.pictures, (SCENE,))
        await self.backdrop.use_device_picture(True, PNG)
        self.assertEqual((self.shown, self.backdrop.state.picture.width), (DEVICE, 9))
        await self.backdrop.choose(False, COVER)
        self.assertEqual(self.shown, COVER)
        await self.backdrop.show("asmr-8")
        self.assertEqual(self.shown, DEVICE)  # another work: the picture for all of them
        await self.backdrop.show("asmr-7")
        self.assertEqual(self.shown, COVER)
        await self.backdrop.choose(False, "")
        self.assertEqual((self.shown, self.backdrop.state.own), (DEVICE, Backdrop()))
        await self.backdrop.choose(False, NONE)
        self.assertEqual(self.shown, NONE)
        await self.backdrop.reset(False)
        await self.backdrop.reset(True)
        self.assertEqual(self.shown, AUTO)

    async def test_choices_are_there_after_a_restart(self):
        await self.backdrop.show("asmr-7")
        await self.backdrop.choose(True, NONE)
        await self.backdrop.set_level(False, blur=80)
        again = self.start().backdrop
        await again.show("asmr-7")
        self.assertEqual((again.state.picture.source, again.state.blur, again.state.own, again.state.everywhere),
                         (NONE, 80, Backdrop(blur=80), Backdrop(NONE)))

    async def test_levels_follow_the_drag_and_are_kept_at_its_end(self):
        await self.backdrop.show("asmr-7")
        kept = WorkBackdrops(self.history)
        await self.backdrop.set_level(False, keep=False, blur=12.4)
        self.assertEqual((self.backdrop.state.blur, kept.get("asmr-7")), (12, Backdrop()))
        await self.backdrop.set_level(False, blur=20)
        await self.backdrop.set_level(True, blur=70, dim=30)
        self.assertEqual((self.backdrop.state.blur, self.backdrop.state.dim), (20, 30))  # the work's own blur stays
        self.assertEqual((kept.get("asmr-7"), backdrops.everywhere()), (Backdrop(blur=20), Backdrop(blur=70, dim=30)))
        self.assertEqual(self.shown, AUTO)

    async def test_without_a_choice_the_dimming_follows_the_picture(self):
        await self.backdrop.show("asmr-7")
        self.assertEqual((self.backdrop.dim(True), self.backdrop.dim(False)), (71, 79))  # not measured
        self.backdrop.measured([250, 255])
        self.assertEqual((self.backdrop.dim(True), self.backdrop.dim(False)), (78, 50))
        self.backdrop.measured(None)
        self.assertEqual(self.backdrop.state.tones, (250, 255))
        await self.backdrop.set_level(True, dim=10)
        self.assertEqual((self.backdrop.dim(True), self.backdrop.dim(False)), (10, 10))
        self.assertEqual(self.backdrop.dim(True, UNSET), 78)

    async def test_a_picture_for_a_work_that_does_not_play_waits_for_it(self):
        await self.backdrop.show("asmr-7")
        await self.backdrop.use_work_picture("asmr-8", SCENE, PNG)
        self.assertEqual((self.shown, self.backdrop.state.own), (AUTO, Backdrop()))
        self.assertEqual(len(list((self.folder / "cache").iterdir())), 1)  # not fetched again
        self.found["93"] = Picture(WORK, "/93.png", "Scene.png", 9, 5, "93")
        await self.backdrop.show("asmr-8")
        self.assertEqual((self.shown, self.backdrop.state.own), (WORK, Backdrop(WORK, "93")))
        await self.backdrop.use_work_picture("asmr-7", SCENE)
        await self.backdrop.show("asmr-7")
        self.assertEqual(self.shown, WORK)

    async def test_a_copy_goes_when_no_work_shows_it(self):
        await self.backdrop.show("asmr-7")
        await self.backdrop.use_device_picture(False, PNG)
        await self.backdrop.use_device_picture(True, PNG + b"other")
        kept = lambda: len(list((self.folder / "device").iterdir()))  # noqa: E731
        self.assertEqual(kept(), 2)
        await self.backdrop.choose(True, AUTO)
        self.assertEqual(kept(), 1)
        await self.backdrop.reset(False)
        self.assertEqual(kept(), 0)

    async def test_a_browsers_pictures_go_with_its_page_but_none_that_shows_elsewhere(self):
        kept = lambda: {path.read_bytes()[len(PNG):] for path in (self.folder / "device").iterdir()}  # noqa: E731
        self.enterContext(patch.object(type(app_config), "history_db_path", str(self.folder / "history.db")))
        pages = [self.start("server", PlayHistory(None)).backdrop for _ in range(2)]
        self.addCleanup(lambda: [page.close() for page in pages])
        await self.backdrop.show("asmr-7")
        await self.backdrop.use_device_picture(False, PNG + b"window")  # the same folder, as a window's
        for page, name in zip(pages, (b"first", b"second")):
            await page.show("asmr-7")
            await page.use_device_picture(False, PNG + name)
        await pages[0].use_device_picture(True, PNG + b"all")
        self.assertEqual(kept(), {b"window", b"first", b"second", b"all"})
        await pages[1].use_device_picture(False, PNG + b"another")
        self.assertEqual(kept(), {b"window", b"first", b"another", b"all"})
        pages[0].close()
        self.assertEqual(kept(), {b"window", b"another", b"all"})
        await pages[1].reset(False)
        self.assertEqual(kept(), {b"window", b"all"})  # the choice for every work is the server's
        await pages[1].show("asmr-7")
        await self.backdrop.use_device_picture(True, PNG + b"new")
        self.assertEqual(kept(), {b"window", b"all", b"new"})  # that page still shows the one before
        pages[1].close()
        self.assertEqual(kept(), {b"window", b"new"})

    async def test_a_picture_picked_while_the_work_changes_is_kept_for_the_one_it_was_picked_for(self):
        kept, keep, own = WorkBackdrops(self.history), backdrop_pictures.keep_device_picture, self.backdrop._own
        kept.save("asmr-8", Backdrop(NONE))
        for everywhere in (False, True):
            await self.backdrop.show("asmr-7")
            copying, goes_on, read = threading.Event(), threading.Event(), threading.Event()

            def slowly(*args, copying=copying, goes_on=goes_on, **more):
                copying.set()
                goes_on.wait(2)
                return keep(*args, **more)

            def late(key, read=read):
                read.wait(2)
                return own(key)

            with patch.object(backdrop_pictures, "keep_device_picture", slowly), patch.object(self.backdrop, "_own", late):
                picking = asyncio.ensure_future(self.backdrop.use_device_picture(everywhere, PNG))
                await asyncio.to_thread(copying.wait, 2)
                showing = asyncio.ensure_future(self.backdrop.show("asmr-8"))
                await asyncio.sleep(0.01)
                goes_on.set()
                await asyncio.sleep(0.05)
                read.set()
                await asyncio.gather(picking, showing)
            self.assertEqual((self.backdrop.state.work_key, self.backdrop.state.own, self.shown), ("asmr-8", Backdrop(NONE), NONE))
            self.assertEqual(self.backdrop.state.everywhere.source, DEVICE if everywhere else "")
            self.assertEqual((kept.get("asmr-7").source, kept.get("asmr-8")), (DEVICE, Backdrop(NONE)))

    async def test_what_only_the_system_decodes_is_for_our_own_clients(self):
        heic = b"\0\0\0\x18ftypheic\0\0\0\0mif1heic" + b"\0\0\0\x14ispe\0\0\0\0\0\0\x0f\xc0\0\0\x0b\xd0"
        await self.backdrop.show("asmr-7")
        with self.assertRaises(ValueError):  # Flet's stock client could not say that it fails
            await self.backdrop.use_device_picture(False, heic)
        with patch("app.ui.components.lyrics_view.is_packaged", return_value=True):
            await self.backdrop.use_device_picture(False, heic)
        self.assertEqual((self.shown, self.backdrop.state.picture.width), (DEVICE, 4032))


class LateTests(Backdrops):
    async def test_the_cover_stands_in_and_a_late_picture_is_not_shown_for_another_work(self):
        self.hold["asmr-7"] = threading.Event()
        self.found["asmr-8"] = Picture(AUTO, "/8.png", "8.png", 4, 3, "8")
        with patch.object(audio_store, "PATIENCE", 0.02):
            first = asyncio.ensure_future(self.backdrop.show("asmr-7"))
            await asyncio.sleep(0.15)
            self.assertEqual((self.shown, self.backdrop.state.loading), (COVER, True))
            await self.backdrop.show("asmr-8")
            self.assertEqual(self.backdrop.state.picture.path, "/8.png")
            self.hold["asmr-7"].set()
            await first
        self.assertEqual((self.backdrop.state.picture.path, self.backdrop.state.work_key), ("/8.png", "asmr-8"))

    async def test_a_picture_the_client_cannot_decode_makes_way(self):
        await self.backdrop.show("asmr-7")
        await self.backdrop.use_device_picture(False, PNG)
        path = self.backdrop.state.picture.path
        self.assertFalse(await self.backdrop.unreadable("/gone.png"))
        self.assertTrue(await self.backdrop.unreadable(path))  # chosen by hand: worth a word
        self.assertEqual(self.shown, AUTO)
        self.assertFalse(await self.backdrop.unreadable("/auto.png"))
        self.assertEqual(self.shown, COVER)
        self.assertFalse(await self.backdrop.unreadable(""))
        self.assertEqual(self.backdrop.state.own.source, DEVICE)  # another client may show it

    async def test_a_failure_on_the_way_leaves_the_cover(self):
        with patch.object(backdrop_pictures, "find", side_effect=RuntimeError("disk")), \
                patch.object(WorkBackdrops, "get", side_effect=RuntimeError("locked")), \
                patch.object(audio_store, "logger") as logger:
            await self.backdrop.show("asmr-7")
        self.assertEqual((self.shown, self.backdrop.state.loading, logger.warning.call_count), (COVER, False, 2))

    async def test_the_page_without_a_server_shows_the_cover(self):
        session = self.start("browser")
        await session.backdrop.show("asmr-7")
        self.assertEqual((session.backdrop.available, session.backdrop.state.picture.source), (False, COVER))


class PickingTests(Backdrops):
    async def test_a_picture_picked_on_the_device(self):
        shell = self.session.shell
        shell.audio = self.session
        await self.backdrop.show("asmr-7")
        with patch.object(audio_backdrop_sheet, "pick_file_data", AsyncMock(return_value=("a.png", PNG))) as pick, \
                patch.object(audio_backdrop_sheet, "notice") as notice:
            await audio_backdrop_sheet.pick_from_device(shell, False)
            self.assertEqual((self.shown, pick.call_args.kwargs["pictures"]), (DEVICE, True))
            self.assertNotIn("heic", pick.call_args.args[1])
            pick.return_value = None
            await audio_backdrop_sheet.pick_from_device(shell, True)
            self.assertEqual(self.backdrop.state.everywhere, Backdrop())
            notice.assert_not_called()
            pick.return_value = ("a.txt", b"text")
            await audio_backdrop_sheet.pick_from_device(shell, True)
            notice.assert_called_once()

            async def meanwhile(*_a, **_k):
                await self.backdrop.show("asmr-8")
                return "a.png", PNG

            pick.side_effect = meanwhile
            await audio_backdrop_sheet.pick_from_device(shell, False)
            self.assertEqual((self.backdrop.state.work_key, self.backdrop.state.own), ("asmr-8", Backdrop()))

    async def test_the_picture_looked_at_is_used_for_its_work(self):
        shell = self.session.shell
        shell.audio, shell.key_capture = self.session, None
        shell.page = SimpleNamespace(width=900, height=700, pop_dialog=Mock(), theme_mode=ft.ThemeMode.LIGHT,
                                     platform_brightness=ft.Brightness.LIGHT,
                                     show_dialog=lambda dialog: setattr(dialog, "open", True))
        self.found["93"] = Picture(WORK, "/93.png", "Scene.png", 9, 5, "93")
        await self.backdrop.show("asmr-7")
        with patch.object(asmr_pictures, "fetch", return_value=PNG), patch.object(asmr_pictures, "notice") as notice:
            viewer = asmr_pictures.PictureViewer(shell, 7, (SCENE,), 0)
            viewer.open()
            self.assertTrue(viewer.use.visible and viewer.use.disabled)
            await asyncio.sleep(0.05)
            self.assertFalse(viewer.use.disabled)
            await viewer.use_it()
            self.assertEqual((self.shown, notice.call_args.args[1], shell.page.pop_dialog.called), (WORK, "success", False))
            self.session.state.expanded = True  # opened from the player: back to it
            await viewer.use_it()
            shell.page.pop_dialog.assert_called_once()
            viewer._data[0] = b"<svg/>"
            await viewer.use_it()
            self.assertEqual(notice.call_args.args[1], "warning")

    async def test_what_the_sheet_says_is_shown(self):
        state = SimpleNamespace(loading=False, picture=Picture(AUTO, "/a.png", "a.png", 40, 30))
        with patch.object(audio_backdrop_sheet, "tr", lambda english, *_others: english):
            text = audio_backdrop_sheet.shown_text
            self.assertEqual(text(state), "Showing a.png · 40 × 30")
            state.picture = Picture(DEVICE, "/x.png", "", 9, 5)
            self.assertEqual(text(state), "Showing a picture of this device · 9 × 5")
            state.picture = Picture(COVER)
            self.assertEqual(text(state), "Showing the cover")
            state.loading = True
            self.assertIn("Looking", text(state))


class StockClientTests(unittest.TestCase):
    def test_a_small_decoding_stands_for_the_blur(self):
        widths = [audio_backdrop.small_enough(blur) for blur in (0, 1, 35, 70, 100, 200)]
        self.assertEqual(widths, sorted(widths, reverse=True))
        self.assertEqual((widths[0], widths[-1]), (audio_backdrop.SHARP, 16))

    def drawn(self, own_client: bool, blur: int) -> tuple[ft.Control, ft.Control]:
        """The picture and what lies over it."""
        state = SimpleNamespace(work_key="w", picture=Picture(AUTO, "/a.png", "a.png", 2400, 1600), blur=blur)
        shell = SimpleNamespace(page=None, images=None, caps=None, audio=SimpleNamespace(backdrop=SimpleNamespace(
            state=state, dim=lambda dark: 50)), state=SimpleNamespace(layout=SimpleNamespace(width=411, height=900)))
        with patch.multiple(audio_backdrop, use_shell=lambda: shell, subscribe=Mock(), palette_for=lambda _page: LIGHT,
                            use_cached_image=lambda *_args: "", browser_src=lambda _page, path: path), \
                patch.object(audio_backdrop.ft, "use_effect"), \
                patch.object(audio_backdrop.lyrics_view, "available", return_value=own_client):
            return tuple(audio_backdrop.PageBackdrop.__wrapped__("w", "").controls)

    def test_a_light_blur_takes_out_the_specks_browsers_leave(self):
        picture, veil = self.drawn(False, 35)
        one = 900 * 2400 / 1600 / picture.cache_width  # what a pixel of the small picture takes on the page
        self.assertTrue(one / 2 < veil.blur < one)
        self.assertIsNone(self.drawn(False, 0)[1].blur)
        self.assertEqual(self.drawn(False, 100)[1].blur, audio_backdrop.MOST_SMOOTHING)
        self.assertIsNone(self.drawn(True, 35)[1].blur)  # our own client blurs the picture itself, once


if __name__ == "__main__":
    unittest.main()
