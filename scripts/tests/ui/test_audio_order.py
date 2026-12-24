"""The audio queue's order: once, repeating or shuffled, while the track that plays goes on (no window)."""
from __future__ import annotations

import asyncio
import random
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import flet as ft

from app.core.asmr.models import AUDIO, Node
from app.ui.components import audio_controls, player
from app.ui.stores.audio import AudioSession
from app.ui.stores.audio_order import ORDERS

NODES = tuple(Node(AUDIO, f"{at:02d}.mp3", ("MP3",), str(at), stream_url=f"https://x/{at}", duration=100.0)
              for at in range(8))
WORK = SimpleNamespace(key="asmr-7", work_id=7, title="Rain", circle=None, thumbnail="", cover="", adult=False)
NAMES = [node.title.removesuffix(".mp3") for node in NODES]


class Player:
    """flet-video's player as the session sees it: a list of addresses, one of which plays."""

    def __init__(self, sources, packaged=True):
        self.list, self.packaged = list(sources), packaged
        self.at, self.playing, self.position = 0, False, 0
        self.during = None  # what happens while it puts the list in another order

    async def arrange(self, order):
        if not self.packaged:
            raise RuntimeError("Unknown Video method: arrange_playlist")
        now, self.list = self.list[self.at], [self.list[at] for at in order]
        self.at = self.list.index(now)
        if self.during:
            await self.during()
        return self.at

    async def jump_to(self, index):
        self.at, self.playing, self.position = index, True, 0

    async def play(self):
        self.playing = True

    async def pause(self):
        self.playing = False

    async def seek(self, position):
        self.position = position

    async def get_duration(self):
        return 100_000


class OrderTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch("app.ui.stores.audio.resolve", side_effect=lambda _m, tracks, _s, _o, held, _a: [
            (track, f"/{track.name}.mp3") for track in tracks if held.append(track.key) is None]))
        self.enterContext(patch("app.core.asmr.enabled", return_value=True))
        for name in ("release", "_keep_volume"):
            self.enterContext(patch.object(player, name))
        self.enterContext(patch.object(AudioSession, "_follow", AsyncMock()))
        self.enterContext(patch.object(AudioSession, "_settle", AsyncMock()))
        random.seed(3)
        self.tasks: list[asyncio.Task] = []
        self.page = SimpleNamespace(run_task=lambda fn, *args: self.tasks.append(asyncio.create_task(fn(*args))),
                                    theme_mode=ft.ThemeMode.DARK, platform_brightness=ft.Brightness.DARK)
        self.addCleanup(player.forget_page, self.page)
        self.shell = SimpleNamespace(page=self.page, state=SimpleNamespace(rating="all"), stop_mini=Mock(),
                                     progress=SimpleNamespace(resume_position=AsyncMock(return_value=0), remember=Mock()))
        self.session = self.shell.audio = AudioSession(self.shell, None)
        self.state = self.session.state

    async def start(self, at=0, packaged=True):
        """The work plays from this track on, ten seconds in."""
        with patch("app.ui.stores.provenance.current_trail", return_value=()):
            await self.session.play(WORK, NODES, NODES[at])
        await self.mount(packaged)
        self.state.playing, self.state.position = True, 10_000
        self.video.position = 10_000

    async def mount(self, packaged=True):
        self.video = self.session.ref.current = Player(self.state.sources, packaged)
        self.serial = self.state.serial
        await self.session.loaded()
        await self.session.track_changed(self.video.at)
        await self.session.duration_known()

    def names(self):
        """The queue as shown; the player has the same."""
        self.assertEqual([source[1:-4] for source in self.state.sources], [track.name for track in self.state.tracks])
        self.assertEqual(self.video.list, list(self.state.sources))
        self.assertEqual(self.video.at, self.state.index)
        return [track.name for track in self.state.tracks]

    async def test_shuffling_keeps_the_track_going_and_the_works_order_comes_back(self):
        await self.start(3)
        self.state.lyrics = ("line",)
        self.assertEqual((self.names(), self.session.track.name), (NAMES, "03"))
        await self.session.set_order("shuffle")
        names = self.names()
        self.assertEqual((names[0], sorted(names), self.session.track.name), ("03", NAMES, "03"))
        self.assertNotEqual(names[1:], [name for name in NAMES if name != "03"])
        # The sound went on: the same player, where it was, with the same lines and the same length.
        self.assertEqual((self.state.serial, self.video.position, self.state.position), (self.serial, 10_000, 10_000))
        self.assertEqual((self.state.lyrics, self.session._duration_for), (("line",), 0))
        self.assertEqual((self.session.order, self.state.loop, self.session.place), ("shuffle", "all", 3))
        for order in ("one", "shuffle", "all", "shuffle", "off"):
            await self.session.set_order(order)
            self.assertEqual((self.session.order, self.session.track.name), (order, "03"))
            self.assertEqual(self.names() == NAMES, order != "shuffle")
        self.assertEqual((self.state.serial, self.video.position), (self.serial, 10_000))

    async def test_a_player_that_cannot_do_that_opens_again_at_the_same_moment(self):
        for playing in (True, False):
            await self.start(3, packaged=False)
            self.state.playing = playing
            for order, at in (("shuffle", 0), ("all", 3)):
                await self.session.set_order(order)
                self.assertEqual((self.state.serial, self.session.ref.current), (self.serial + 1, None))
                self.assertEqual((self.state.start_index, self.state.index, self.session.track.name), (at, at, "03"))
                await self.mount(packaged=False)
                self.names()
                self.assertEqual((self.video.position, self.video.playing), (10_000, playing))
                self.state.playing, self.state.position = playing, 10_000
            self.session.stop()

    async def test_before_and_after_go_round_in_a_queue_that_repeats(self):
        await self.start(7)
        self.state.position = 0
        ends = {}
        for order in ORDERS:
            await self.session.set_order(order)
            ends[order] = self.session.neighbour(1)
        self.assertEqual(ends, {"off": -1, "all": 0, "one": -1, "shuffle": 1})
        await self.session.set_order("all")
        for offset, name in ((1, "00"), (-1, "07"), (-1, "06")):
            await self.session.step(offset)
            await self.session.track_changed(self.video.at)
            self.assertEqual(self.session.track.name, name)
        await self.session.set_order("off")
        await self.session.jump(7)
        await self.session.track_changed(7)
        await self.session.step(1)
        self.assertEqual(self.video.at, 7)

    async def test_a_new_queue_plays_the_track_chosen_first_and_finds_the_others_where_they_are(self):
        await self.session.set_order("shuffle")  # nothing plays yet
        await self.start(5)
        names = self.names()
        self.assertEqual((names[0], sorted(names), self.state.start_index), ("05", NAMES, 0))
        with patch("app.ui.stores.provenance.current_trail", return_value=()):
            await self.session.play(WORK, NODES, NODES[2])  # another track of the same work
        await self.session.track_changed(self.video.at)
        self.assertEqual((self.session.track.name, self.names()), ("02", names))
        self.assertEqual(self.session.place, 2)
        await self.session.play_from(WORK, NODES, "asmr-7-6", 4_000)  # a bookmark
        await self.session.track_changed(self.video.at)
        await self.session.duration_known()
        self.assertEqual((self.session.track.name, self.video.position), ("06", 4_000))
        self.assertEqual(self.state.serial, self.serial)

    async def test_a_short_queue_never_comes_out_as_it_was(self):
        for count, wanted in ((1, {(0,)}), (2, {(0, 1)}), (3, {(0, 2, 1)})):
            self.state.tracks, self.state.index, self.state.shuffle = NODES[:count], 0, True
            self.assertEqual({tuple(self.session._wanted_order()) for _ in range(20)}, wanted)

    async def test_what_happens_while_the_player_is_at_it(self):
        await self.start(3)

        async def goes_on():
            """The track ends: the player moves to the next one and says so, by its new place."""
            self.video.at += 1
            await self.session.track_changed(self.video.at)
            await self.session.step(1)  # and the listener's button, whose place no longer counts

        self.video.during = goes_on
        await self.session.set_order("shuffle")
        self.assertEqual(self.session.track.name, self.names()[1])

        async def changed_back():
            self.video.during = None
            await self.session.set_order("all")

        self.video.during = None
        await self.session.set_order("off")
        self.video.during = changed_back
        await self.session.set_order("shuffle")
        self.assertEqual((self.session.order, self.names()), ("all", NAMES))
        self.session._duration_for = self.session._jump_target = -1
        self.video.during = AsyncMock(side_effect=self.session.stop)
        await self.session.set_order("shuffle")
        self.assertEqual((self.state.tracks, self.state.sources), ((), ()))

    async def test_each_round_of_a_shuffled_queue_is_another(self):
        for packaged in (True, False):
            await self.start(0, packaged)
            await self.session.set_order("shuffle")
            if not packaged:
                await self.mount(packaged)
            first = self.names()
            for index in (*range(1, 8), 0):
                self.video.at, self.state.position = index, 90_000
                await self.session.track_changed(index)
            await asyncio.gather(*self.tasks)
            again = self.names()
            self.assertEqual((again[0], sorted(again)), (first[0], NAMES))
            self.assertEqual(again != first, packaged)  # (not worth a gap where the player has to open again)
            self.assertEqual(self.state.serial, self.serial)
            await self.session.set_order("off")
            self.session.stop()

    async def test_the_menu_names_the_order(self):
        self.session.set_order = AsyncMock()
        seen = []
        for shuffle, loop in ((False, "off"), (False, "all"), (False, "one"), (True, "all")):
            self.state.shuffle, self.state.loop = shuffle, loop
            menu = audio_controls.order_menu(self.shell)
            seen.append((menu.icon, [item.checked for item in menu.items].index(True)))
        self.assertEqual([at for _icon, at in seen], [0, 1, 2, 3])
        self.assertEqual(len({icon for icon, _at in seen}), 3)
        menu.items[2].on_click(None)
        await asyncio.gather(*self.tasks)
        self.session.set_order.assert_awaited_once_with("one")
        self.assertEqual([value for value, _label in audio_controls.order_choices()], list(ORDERS))


if __name__ == "__main__":
    unittest.main()
