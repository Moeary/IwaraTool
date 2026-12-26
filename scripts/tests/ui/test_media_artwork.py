"""The cover in Android's media controls: only there, only out of privacy mode, and never another work's."""
from __future__ import annotations

import asyncio
import os
import re
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from app.config import AppConfig, app_config
from app.ui.components import media_artwork
from app.ui.platform import privacy

TOOLS = Path(__file__).resolve().parents[2] / "tools"


class Hooks:
    """flet's hooks for one component, by the order they are called in."""

    def __init__(self):
        self.cells, self.place, self.effects = [], 0, []

    def render(self, function, *args):
        self.place, self.effects = 0, []
        return function(*args)

    def _cell(self, make):
        if self.place == len(self.cells):
            self.cells.append(make())
        self.place += 1
        return self.cells[self.place - 1]

    def use_state(self, initial):
        cell = self._cell(lambda: [initial])
        return cell[0], lambda value: cell.__setitem__(0, value)

    def use_ref(self, initial=None):
        return self._cell(lambda: SimpleNamespace(current=initial))

    def use_effect(self, setup, _dependencies):
        self.effects.append(setup)


class ArtworkTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.hooks = Hooks()
        self.enterContext(patch.object(media_artwork, "ft", self.hooks))
        self.enterContext(patch.object(media_artwork, "subscribe"))
        self.shell = SimpleNamespace(caps=SimpleNamespace(picture_in_picture=True),
                                     images=SimpleNamespace(get=AsyncMock(side_effect=lambda _k, key, _u: f"{key}.jpg")))

    def draw(self, key="asmr-7", private=False) -> str:
        with patch.object(privacy, "enabled", return_value=private):
            return self.hooks.render(media_artwork.use_artwork, self.shell, key, "https://example.com/cover")

    async def settle(self) -> None:
        for effect in list(self.hooks.effects):
            await effect()

    async def test_the_cover_comes_once_it_is_on_the_device(self):
        self.assertEqual(self.draw(), "")
        await self.settle()
        self.assertEqual(self.draw(), os.path.abspath("asmr-7.jpg"))
        await self.settle()
        self.shell.images.get.assert_awaited_once()

    async def test_privacy_mode_takes_it_away_at_once_and_asks_for_none(self):
        self.draw(private=True)
        await self.settle()
        self.shell.images.get.assert_not_awaited()
        self.draw()
        await self.settle()
        self.assertTrue(self.draw())
        self.assertEqual(self.draw(private=True), "")

    async def test_the_next_work_never_shows_the_cover_of_the_last(self):
        first = asyncio.Event()

        async def get(_kind, key, _url):
            if key == "asmr-7":
                await first.wait()
            return f"{key}.jpg"

        self.shell.images.get = get
        self.draw()
        slow = asyncio.ensure_future(self.settle())
        await asyncio.sleep(0)
        self.assertEqual(self.draw("asmr-8"), "")
        await self.settle()
        first.set()
        await slow
        self.assertEqual(self.draw("asmr-8"), os.path.abspath("asmr-8.jpg"))

    def test_other_systems_ask_for_nothing(self):
        self.shell.caps.picture_in_picture = False
        self.assertEqual(self.draw(), "")
        self.assertEqual(self.hooks.effects, [])


class PrivacyTests(unittest.IsolatedAsyncioTestCase):
    def test_it_is_on_until_switched_off(self):
        self.assertIs(AppConfig._DEFAULTS["privacy_mode"], True)

    async def test_a_switch_is_told_to_what_plays(self):
        before = privacy.state.switched
        with patch.object(type(app_config), "privacy_mode", False):
            await privacy.set_enabled(True)
        self.assertEqual(privacy.state.switched, before + 1)


class WiringTests(unittest.TestCase):
    def test_what_the_player_sends_is_what_android_reads(self):
        dart = (TOOLS / "player_android.dart").read_text(encoding="utf-8")
        kotlin = (TOOLS / "android" / "PlaybackBridge.kt").read_text(encoding="utf-8")
        sent = set(re.findall(r"^      '(\w+)': ", dart[dart.index("invokeMethod('update'"):dart.index("Updating playback")], re.M))
        self.assertIn("artwork", sent)
        self.assertEqual(sent, set(re.findall(r'args\["(\w+)"\]', kotlin)))
        self.assertIn("control.getString('media_artwork', '')", dart)


if __name__ == "__main__":
    unittest.main()
