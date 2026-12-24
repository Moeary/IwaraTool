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
from app.ui.components import audio_lyrics, audio_panels, lyrics_view, player
from app.ui.components.audio_lyrics import Follower, line_center, line_under, row_layout, stopping_line
from app.ui.pages.detail import asmr_pictures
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
        self.assertEqual(rows[:2], ((1, 0), (1, 0)))
        self.assertGreater(rows[2][0], 1)
        self.assertEqual(tops[-1], sum(heights))
        for index in range(len(LINES)):
            self.assertEqual(line_under(tops, line_center(tops, index)), index)
        self.assertEqual((line_under(tops, -50), line_under(tops, 1e6)), (0, 2))
        rows, taller, _tops = row_layout((Line(1000, 2000, "one", "一"), *LINES[1:]), 300, 16, 23)
        self.assertEqual(rows[0], (1, 1))  # a translation has its own row under the line
        self.assertGreater(taller[0], heights[0])


class FollowerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(patch.object(audio_lyrics, "REST", 0.05))
        self.tasks = []
        page = SimpleNamespace(run_task=lambda fn, *args: self.tasks.append(asyncio.ensure_future(fn(*args))))
        self.follower = Follower(page)
        self.follower.view = SimpleNamespace(scroll_to=AsyncMock())
        self.follower.tops = (0.0, 40.0, 80.0, 120.0)
        self.scroll = self.follower.view.scroll_to
        self.follower.play = AsyncMock()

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

    async def test_it_plays_from_the_line_it_is_left_on_but_not_under_a_resting_finger(self):
        await self.follower.follow(0)
        self.follower.on_scroll(self.event(ft.ScrollType.USER, direction=ft.ScrollDirection.REVERSE))
        self.follower.on_scroll(self.event(ft.ScrollType.UPDATE, 90))
        await asyncio.sleep(0.1)
        self.assertEqual(self.follower.browse.line, 2)
        self.follower.play.assert_not_called()
        self.follower.on_scroll(self.event(ft.ScrollType.END, 90))
        await asyncio.sleep(0.1)
        self.assertEqual(self.follower.browse.line, -1)
        self.follower.play.assert_awaited_once_with(2)
        self.assertEqual(self.scroll.call_args.kwargs["offset"], 100)

    async def test_a_line_picked_just_before_the_track_changed_does_not_move_the_next_one(self):
        await self.follower.follow(0)
        play = self.follower.play
        self.follower.on_scroll(self.event(ft.ScrollType.USER, direction=ft.ScrollDirection.REVERSE))
        self.follower.on_scroll(self.event(ft.ScrollType.END, 90))
        self.follower.close()  # the list went with its track
        await asyncio.gather(*self.tasks)
        play.assert_not_called()
        session = SimpleNamespace(state=SimpleNamespace(lyrics=LINES), play_at=AsyncMock())
        await audio_lyrics.play_from(session, LINES, 1)
        session.play_at.assert_awaited_once_with(3000)
        session.state.lyrics = LINES[:2]  # changed, and not drawn yet
        await audio_lyrics.play_from(session, LINES, 1)
        session.play_at.assert_awaited_once()
        session.state.lyrics = tuple(Line(line.start, line.end, "translated") for line in LINES)  # the same lines
        await audio_lyrics.play_from(session, LINES, 2)
        session.play_at.assert_awaited_with(5000)

    async def test_late_reports_of_its_own_glide_never_pick_a_line(self):
        await self.follower.follow(0)
        for kind in (ft.ScrollType.START, ft.ScrollType.UPDATE, ft.ScrollType.END):
            self.follower.on_scroll(self.event(kind, 90))
        self.follower.on_scroll(self.event(ft.ScrollType.USER, direction=ft.ScrollDirection.IDLE))
        await asyncio.sleep(0.1)
        self.follower.play.assert_not_called()

    async def test_a_mouse_drags_it_and_a_move_within_the_line_changes_nothing(self):
        at = lambda y: SimpleNamespace(global_position=SimpleNamespace(y=y))  # noqa: E731
        for y, line, plays in ((190, 0, 0), (110, 2, 1)):
            self.follower.pixels = 0.0
            await self.follower.follow(0)
            self.follower.drag_start(at(200))
            await self.follower.drag(at(y))
            self.assertEqual((self.follower.pixels, self.follower.browse.line), (200 - y, line))
            await asyncio.sleep(0.1)
            self.assertEqual(self.follower.browse.line, line)
            await self.follower.drag_end(SimpleNamespace(primary_velocity=0))
            await asyncio.sleep(0.1)
            self.assertEqual((self.follower.browse.line, self.follower.play.await_count), (-1, plays))

    async def test_a_flick_stops_with_the_mouse_on_the_next_line_its_way(self):
        tops = tuple(range(0, 4040, 40))
        for speed in (500, 3000, 20_000):
            for pixels in (400, 415, 425, 439):  # line 10, above and below its middle
                on, back = (line_center(tops, stopping_line(tops, pixels, way * speed)) - pixels for way in (1, -1))
                self.assertTrue(0 <= on <= 64 and -64 <= back <= 0, (speed, pixels, on, back))
        self.assertEqual([stopping_line(tops, 415, speed) for speed in (0, 60, -60)], [10, 10, 10])  # it had stopped
        self.assertEqual((stopping_line(tops, 0, -5000), stopping_line(tops, 4000, 5000)), (0, 99))
        self.follower.tops = tops
        await self.follower.follow(0)
        self.follower.drag_start(SimpleNamespace(global_position=SimpleNamespace(y=700)))
        await self.follower.drag(SimpleNamespace(global_position=SimpleNamespace(y=300)))
        await self.follower.drag_end(SimpleNamespace(primary_velocity=-9000))
        self.assertEqual((self.follower.browse.line, self.scroll.call_args.kwargs["offset"]), (11, 460))
        await asyncio.sleep(0.1)
        self.follower.play.assert_awaited_once_with(11)

    async def test_a_far_jump_can_be_taken_back_for_a_moment(self):
        self.enterContext(patch.object(audio_lyrics, "UNDO_FOR", 0.05))
        self.follower.tops = tuple(range(0, 440, 40))
        await self.follower.follow(1)
        await self.follower.pick(2)
        self.assertEqual(self.follower.browse.back, -1)
        await self.follower.pick(8)
        self.assertEqual(self.follower.browse.back, 2)
        await self.follower.pick(2, undo=False)
        self.assertEqual(self.follower.browse.back, -1)
        await self.follower.pick(9)
        await asyncio.sleep(0.1)
        self.assertEqual(self.follower.browse.back, -1)


class OwnPanelTests(unittest.IsolatedAsyncioTestCase):
    """Clients built with ``lyrics_view.dart`` draw the panel themselves; Flet's stock ones cannot."""

    def shell(self, host="native"):
        state = SimpleNamespace(lyrics=LINES, lyric=0, near=0, duration=9000, serial=1, index=0)
        page = SimpleNamespace(theme_mode=ft.ThemeMode.LIGHT, platform_brightness=ft.Brightness.LIGHT)
        return SimpleNamespace(page=page, caps=Capabilities("macos", host), state=SimpleNamespace(language="en"),
                               audio=SimpleNamespace(state=state, track=None, play_at=AsyncMock()))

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
            view = audio_panels._lines(shell, 400, 300)
        self.assertEqual(json.loads(view.lines)[:2], [[1000, "one"], [3000, "two"]])
        self.assertEqual((view.active, view.near, view.blur), (0, 0, True))
        self.assertEqual(json.loads(lyrics_view.encoded((Line(1000, 0, "one", "一"),))), [[1000, "one", "一"]])
        await view.on_play_from(SimpleNamespace(data=1))
        shell.audio.play_at.assert_awaited_once_with(3000)
        await view.on_play_from(SimpleNamespace(data=99))
        shell.audio.state.lyrics = LINES[1:]  # another track's: what was picked in the last one's is void
        await view.on_play_from(SimpleNamespace(data=0))
        shell.audio.play_at.assert_awaited_once()


class FullViewTests(unittest.TestCase):
    def shell(self, panel="", subtitle=True):
        return SimpleNamespace(audio=SimpleNamespace(state=SimpleNamespace(panel=panel), has_subtitle=subtitle))

    def test_the_panel_shown_first(self):
        choice = audio_panels.panel_choice
        self.assertEqual(choice(self.shell(), cover=True), "cover")  # upright: the lines are under it
        self.assertEqual(choice(self.shell(), cover=False), "lyrics")
        self.assertEqual(choice(self.shell("lyrics"), cover=True), "lyrics")
        self.assertEqual(choice(self.shell(subtitle=False), cover=False), "queue")
        self.assertEqual(choice(self.shell("marks"), cover=False), "marks")
        self.assertEqual(choice(self.shell("cover"), cover=True), "cover")
        self.assertEqual(choice(self.shell("cover"), cover=False), "lyrics")  # the wide view shows it already

    def test_subtitles_chosen_show_where_the_lines_are_not_on_the_page(self):
        session = AudioSession(SimpleNamespace(page=Mock()), None)
        for panel, wanted in (("", ""), ("cover", "cover"), ("queue", "lyrics"), ("marks", "lyrics")):
            session.set_panel(panel)
            session.show_lines()
            self.assertEqual(session.state.panel, wanted)


class PlayAtTests(unittest.IsolatedAsyncioTestCase):
    async def test_a_line_picked_plays_also_when_paused_but_not_after_a_failed_seek(self):
        session = AudioSession(SimpleNamespace(page=Mock()), None)
        video = session.ref.current = SimpleNamespace(seek=AsyncMock(), play=AsyncMock())
        await session.play_at(3000)
        video.seek.assert_awaited_once_with(3000)
        video.play.assert_awaited_once()
        video.seek.side_effect = RuntimeError
        await session.play_at(4000)
        video.play.assert_awaited_once()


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
        rates = []
        for action in ("up", "up", "up", "up", "down", "down", "down", "down", "down", "down"):
            self.assertTrue(self.session.key_action(f"player_speed_{action}"))
            rates.append(self.session.state.rate)
        self.assertEqual(rates, [1.25, 1.5, 2, 2, 1.5, 1.25, 1, 0.75, 0.5, 0.5])
        self.assertFalse(self.session.key_action("player_fullscreen"))
        self.assertTrue(self.session.key_action("player_exit_fullscreen"))
        self.assertFalse(self.session.state.expanded)


class PictureTests(unittest.IsolatedAsyncioTestCase):
    async def test_arrows_keys_and_swipes_go_through_the_pictures_and_stop_at_the_ends(self):
        shown = tuple(SimpleNamespace(title=f"{n}.jpg", kind=IMAGE, file_id=n) for n in range(3))
        page = SimpleNamespace(width=900, height=700, show_dialog=lambda dialog: setattr(dialog, "open", True),
                               pop_dialog=Mock(), theme_mode=ft.ThemeMode.LIGHT, platform_brightness=ft.Brightness.LIGHT)
        shell = SimpleNamespace(page=page, key_capture=None, audio=SimpleNamespace(
            manager=None, backdrop=SimpleNamespace(available=False)))
        fetched = []
        with patch.object(asmr_pictures, "fetch", side_effect=lambda _w, node, *_a: fetched.append(node.file_id) or b"x"):
            viewer = asmr_pictures.PictureViewer(shell, 1, shown, 0)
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
