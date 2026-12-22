"""The audio player's subtitle panel, its volume and keys, and a work's picture viewer."""
from __future__ import annotations

import asyncio
import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import flet as ft

from app.core.asmr.lyrics import Line, begun_at, line_at, next_change
from app.core.asmr.models import IMAGE
from app.ui.components import audio_lyrics, audio_player, lyrics_view, player
from app.ui.components.audio_lyrics import Follower, line_center, line_under, row_layout
from app.ui.pages.detail import asmr_preview
from app.ui.platform.capabilities import Capabilities
from app.ui.stores.audio import AudioSession

LINES = (Line(1000, 2000, "one"), Line(3000, 0, "two"), Line(5000, 0, "三" * 60))


class LineTimeTests(unittest.TestCase):
    def test_the_next_change_is_a_line_beginning_or_ending(self):
        self.assertEqual([next_change(LINES, at) for at in (0, 1000, 2500, 3000, 9000)], [1000, 2000, 3000, 5000, -1])
        self.assertEqual([begun_at(LINES, at) for at in (0, 2500, 3000)], [-1, 0, 1])
        self.assertEqual(line_at(LINES, 2500), -1)

    def test_rows_grow_with_the_text_and_the_middle_names_its_line(self):
        rows, heights, tops = row_layout(LINES, 300, 16, 23)
        self.assertEqual(rows[:2], (1, 1))
        self.assertGreater(rows[2], 1)
        self.assertEqual(tops[-1], sum(heights))
        for index in range(len(LINES)):
            self.assertEqual(line_under(tops, line_center(tops, index)), index)
        self.assertEqual((line_under(tops, -50), line_under(tops, 1e6)), (0, 2))


class FollowerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(patch.object(audio_lyrics, "RESUME_AFTER", 0.05))
        self.tasks = []
        page = SimpleNamespace(run_task=lambda fn, *args: self.tasks.append(asyncio.ensure_future(fn(*args))))
        self.follower = Follower(page)
        self.follower.view = SimpleNamespace(scroll_to=AsyncMock())
        self.follower.tops = (0.0, 40.0, 80.0, 120.0)
        self.scroll = self.follower.view.scroll_to

    def event(self, kind, pixels=0.0, direction=None):
        return SimpleNamespace(event_type=kind, pixels=pixels, direction=direction)

    async def test_its_own_glide_is_not_browsing_but_a_finger_is(self):
        await self.follower.follow(1)
        self.assertEqual(self.scroll.call_args.kwargs["offset"], 60)
        self.follower.on_scroll(self.event(ft.ScrollType.UPDATE, 50))
        self.assertEqual(self.follower.browse.line, -1)
        self.follower.on_scroll(self.event(ft.ScrollType.USER, direction=ft.ScrollDirection.REVERSE))
        self.follower.on_scroll(self.event(ft.ScrollType.UPDATE, 90))
        self.assertEqual(self.follower.browse.line, 2)
        self.scroll.reset_mock()
        await self.follower.follow(0)  # the track goes on: the list stays where the listener is
        self.scroll.assert_not_called()

    async def test_a_finger_resting_on_the_list_keeps_it(self):
        await self.follower.follow(0)
        self.follower.on_scroll(self.event(ft.ScrollType.USER, direction=ft.ScrollDirection.REVERSE))
        self.follower.on_scroll(self.event(ft.ScrollType.UPDATE, 90))
        await asyncio.sleep(0.1)
        self.assertEqual(self.follower.browse.line, 2)
        self.follower.on_scroll(self.event(ft.ScrollType.END, 90))
        await asyncio.sleep(0.1)
        self.assertEqual(self.follower.browse.line, -1)

    async def test_it_follows_again_after_a_pause_but_not_while_the_mouse_holds_it(self):
        at = lambda y: SimpleNamespace(global_position=SimpleNamespace(y=y))  # noqa: E731
        await self.follower.follow(0)
        self.follower.drag_start(at(200))
        await self.follower.drag(at(110))
        self.assertEqual((self.follower.pixels, self.follower.browse.line), (90, 2))
        await asyncio.sleep(0.1)
        self.assertEqual(self.follower.browse.line, 2)
        await self.follower.drag_end(SimpleNamespace(primary_velocity=0))
        await asyncio.sleep(0.1)
        self.assertEqual(self.follower.browse.line, -1)
        self.assertEqual(self.scroll.call_args.kwargs["offset"], 20)


class OwnPanelTests(unittest.IsolatedAsyncioTestCase):
    """Clients built with ``lyrics_view.dart`` draw the panel themselves; Flet's stock ones cannot."""

    def shell(self, host="native"):
        state = SimpleNamespace(lyrics=LINES, lyric=0, near=0, duration=9000, serial=1, index=0)
        page = SimpleNamespace(theme_mode=ft.ThemeMode.LIGHT, platform_brightness=ft.Brightness.LIGHT)
        return SimpleNamespace(page=page, caps=Capabilities("macos", host), state=SimpleNamespace(language="en"),
                               audio=SimpleNamespace(state=state, seek_to=AsyncMock()))

    def test_which_clients_have_it(self):
        with patch.object(lyrics_view, "is_packaged", return_value=True):
            self.assertTrue(lyrics_view.available(Capabilities("android")))
            self.assertFalse(lyrics_view.available(Capabilities("android", "server")))
        with patch.object(lyrics_view, "is_packaged", return_value=False):
            self.assertFalse(lyrics_view.available(Capabilities("macos")))
            self.assertTrue(lyrics_view.available(Capabilities("macos", "browser")))

    async def test_it_gets_the_lines_and_plays_from_the_one_picked(self):
        shell = self.shell()
        with patch.object(lyrics_view, "is_packaged", return_value=True):
            view = audio_player._lyrics(shell, 400, 300)
        self.assertEqual(json.loads(view.lines)[:2], [[1000, "one"], [3000, "two"]])
        self.assertEqual((view.active, view.near, view.duration, view.blur), (0, 0, 9000, True))
        await view.on_play_from(SimpleNamespace(data=1))
        shell.audio.seek_to.assert_awaited_once_with(3000)
        await view.on_play_from(SimpleNamespace(data=99))
        shell.audio.seek_to.assert_awaited_once()


class VolumeTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(player._VOLUME, clear=True))
        self.keep = self.enterContext(patch.object(player, "_keep_volume"))
        self.session = AudioSession(SimpleNamespace(page=Mock()), None)
        self.session.set_volume(80)

    def test_mute_returns_to_the_volume_before(self):
        self.session.toggle_mute()
        self.assertEqual((self.session.state.volume, player._start_volume(self.session.shell.page)), (0, 0))
        self.session.toggle_mute()
        self.assertEqual((self.session.state.volume, player._start_volume(self.session.shell.page)), (80, 80))

    def test_late_reports_of_a_drag_do_not_move_the_slider_back(self):
        self.session.set_volume(30, keep=False)
        self.session.volume_reported(55)
        self.assertEqual(self.session.state.volume, 30)
        self.session._volume_set = float("-inf")
        self.session.volume_reported(55)
        self.assertEqual(self.session.state.volume, 55)

    def test_player_keys_work_only_in_the_full_view(self):
        self.assertFalse(self.session.key_action("player_volume_down"))
        self.session.state.tracks, self.session.state.expanded = ("track",), True
        self.assertTrue(self.session.key_action("player_volume_down"))
        self.assertEqual(self.session.state.volume, 75)
        self.assertFalse(self.session.key_action("player_speed_up"))
        self.assertTrue(self.session.key_action("player_exit_fullscreen"))
        self.assertFalse(self.session.state.expanded)


class PictureTests(unittest.IsolatedAsyncioTestCase):
    async def test_arrows_keys_and_swipes_go_through_the_pictures_and_stop_at_the_ends(self):
        shown = tuple(SimpleNamespace(title=f"{n}.jpg", kind=IMAGE, file_id=n) for n in range(3))
        page = SimpleNamespace(width=900, height=700, show_dialog=lambda dialog: setattr(dialog, "open", True),
                               pop_dialog=Mock(), theme_mode=ft.ThemeMode.LIGHT, platform_brightness=ft.Brightness.LIGHT)
        shell = SimpleNamespace(page=page, key_capture=None, audio=SimpleNamespace(manager=None))
        fetched = []
        with patch.object(asmr_preview, "_fetch", side_effect=lambda _w, node, *_a: fetched.append(node.file_id) or b"x"):
            viewer = asmr_preview.PictureViewer(shell, 1, shown, 0)
            viewer.open()
            await asyncio.sleep(0.05)
            self.assertEqual(sorted(fetched), [0, 1])  # the next one loads ahead
            self.assertFalse(viewer.back.visible)
            shell.key_capture("Right", "Arrow Right")
            self.assertEqual((viewer.index, viewer.count.value), (1, "2 / 3"))
            at = lambda x, scale=1.0: SimpleNamespace(scale=scale, global_focal_point=SimpleNamespace(x=x))  # noqa: E731
            zoom = lambda scale: SimpleNamespace(scale=scale)  # noqa: E731
            # (moved, the gesture's scale, the picture's scale after it, speed) -> the picture shown
            for moved, pinch, scale, speed, wanted in (
                    (-90, 1, 1, 0, 2), (-90, 1, 1, 0, 2), (90, 2, 2, 0, 2), (90, 1, 2, 0, 2), (0, 0.5, 1, 0, 2),
                    (30, 1, 1, 0, 2), (30, 1, 1, -900, 2), (30, 1, 1, 900, 1), (90, 1, 1, 0, 0)):
                viewer._touch(at(400))
                viewer._drag(at(400 + moved, pinch))
                viewer._zoomed(zoom(scale))
                viewer._release(SimpleNamespace(velocity=SimpleNamespace(x=speed)))
                self.assertEqual(viewer.index, wanted, (moved, pinch, scale, speed))
            viewer.dialog.on_dismiss(None)
            self.assertIsNone(shell.key_capture)
            await asyncio.sleep(0.01)


if __name__ == "__main__":
    unittest.main()
