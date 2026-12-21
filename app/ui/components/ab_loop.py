"""Repeating a part (A-B) of a video or a track: one button sets A, then B, then ends it.

The players of every platform take the same few calls, so the loop is kept here: it sleeps until B is
due and seeks back to A. A listener who seeks well past B has left the part: it plays on from there.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass

import flet as ft

from ...i18n import tr
from ...logging_setup import get_logger
from ...presentation.play_history import clock
from .initial_seek import milliseconds

logger = get_logger(__name__)

SHORTEST_MS = 500
POLL_SECONDS = 0.4
PAST_MS = 2000  # this far past B was a seek, not a late look
END_ROOM_MS = 300  # B stays this far before the end: the next track must not start first


@ft.observable
@dataclass
class LoopRange:
    start: int = -1
    end: int = -1

    @property
    def on(self) -> bool:
        return self.start >= 0 and self.end > self.start


class ABLoop:
    """``ref.current`` is the mounted player; ``rate()`` its speed."""

    def __init__(self, page, ref, rate=lambda: 1.0):
        self.page, self.ref, self.rate = page, ref, rate
        self.state = LoopRange()
        self._run_id = 0

    async def position(self) -> int:
        video = self.ref.current
        return milliseconds(await video.get_current_position()) if video is not None else 0

    async def step(self) -> None:
        """The button: A here, then B here, then no loop."""
        state = self.state
        if state.on:
            self.clear()
            return
        try:
            now = await self.position()
            length = milliseconds(await self.ref.current.get_duration()) if self.ref.current is not None else 0
        except Exception:
            logger.debug("No position for the loop", exc_info=True)
            return
        if state.start < 0 or now <= state.start + SHORTEST_MS:
            state.start = now  # (B at or before A: that is the new A)
            return
        self.set(state.start, now, length)

    def set(self, start: int, end: int, length: int = 0) -> None:
        if length:
            end = min(end, length - END_ROOM_MS)
        if end - start < SHORTEST_MS:
            return
        self.state.start, self.state.end = max(0, int(start)), int(end)
        self._run_id += 1
        self.page.run_task(self._run, self._run_id)

    def clear(self) -> None:
        self._run_id += 1
        self.state.start = self.state.end = -1

    async def _run(self, run_id: int) -> None:
        while self._run_id == run_id:
            wait = POLL_SECONDS
            try:
                now = await self.position()
                if self._run_id != run_id:
                    return
                left = self.state.end - now
                if -PAST_MS < left <= 15:
                    await self.ref.current.seek(self.state.start)
                    wait = 0.15  # the player still reports the old place for a moment
                elif left > 15:
                    wait = min(POLL_SECONDS, left / 1000 / max(0.25, float(self.rate() or 1)))
            except Exception:
                logger.debug("The loop missed a turn", exc_info=True)
            await asyncio.sleep(max(0.01, wait))


def loop_label(state: LoopRange) -> str:
    """What the button does next."""
    if state.on:
        return tr("End the A-B loop", "结束 A-B 循环", "A-B リピートを終了")
    if state.start >= 0:
        return tr("A-B loop: end here (B)", "A-B 循环：在此设终点 B", "A-B リピート：ここを終点 B に")
    return tr("A-B loop: start here (A)", "A-B 循环：在此设起点 A", "A-B リピート：ここを始点 A に")


def loop_text(state: LoopRange) -> str:
    """"A 1:05 – B 1:20", "A 1:05 – …", or nothing."""
    if state.start < 0:
        return ""
    return f"A {clock(state.start)} – " + (f"B {clock(state.end)}" if state.on else "…")
