"""Repeating a part of what plays."""
from __future__ import annotations

import asyncio
import time
import unittest
from types import SimpleNamespace

from app.ui.components.ab_loop import ABLoop, loop_text


class Player:
    """Plays in real time from ``base``."""

    def __init__(self):
        self.base, self.since, self.seeks = 0.0, time.monotonic(), []

    def now(self) -> int:
        return int(self.base + (time.monotonic() - self.since) * 1000)

    async def get_current_position(self):
        return self.now()

    async def get_duration(self):
        return 100_000

    async def seek(self, position):
        self.seeks.append((self.now(), position))
        self.base, self.since = position, time.monotonic()


class ABLoopTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.player = Player()
        page = SimpleNamespace(run_task=lambda fn, *args: asyncio.ensure_future(fn(*args)))
        self.loop = ABLoop(page, SimpleNamespace(current=self.player))
        self.addCleanup(self.loop.clear)

    async def test_the_button_sets_a_then_b_then_ends(self):
        await self.player.seek(10_000)
        await self.loop.step()
        self.assertEqual(loop_text(self.loop.state), "A 0:10 – …")
        await self.player.seek(5_000)
        await self.loop.step()  # before A: that is the new A
        self.assertFalse(self.loop.state.on)
        await self.player.seek(8_000)
        await self.loop.step()
        self.assertEqual(loop_text(self.loop.state), "A 0:05 – B 0:08")
        await self.loop.step()
        self.assertEqual(loop_text(self.loop.state), "")

    async def test_it_goes_back_on_time_and_leaves_a_listener_who_seeks_past_alone(self):
        await self.player.seek(1_000)
        self.player.seeks.clear()
        self.loop.set(1_000, 1_600)
        await asyncio.sleep(1.45)
        self.assertGreaterEqual(len(self.player.seeks), 2)
        for left_at, target in self.player.seeks:
            self.assertEqual(target, 1_000)
            self.assertAlmostEqual(left_at, 1_600, delta=120)
        await self.player.seek(50_000)
        self.player.seeks.clear()
        await asyncio.sleep(0.5)
        self.assertEqual(self.player.seeks, [])

    async def test_b_stays_before_the_end(self):
        self.loop.set(90_000, 100_000, 100_000)
        self.assertLess(self.loop.state.end, 100_000)


if __name__ == "__main__":
    unittest.main()
