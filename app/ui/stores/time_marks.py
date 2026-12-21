"""The window's side of the marked moments (``core/time_marks.py``); ``state.revision`` moves with them."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass

import flet as ft

from ...core.time_marks import TimeMark, TimeMarks
from ...logging_setup import get_logger

logger = get_logger(__name__)


@ft.observable
@dataclass
class MarksState:
    revision: int = 0


class MarkStore:
    def __init__(self, history):
        self.core = TimeMarks(history)
        self.state = MarksState()

    async def _change(self, work, *args):
        result = await asyncio.to_thread(work, *args)
        self.state.revision += 1
        return result

    async def add(self, key: str, position_ms: int, note: str = "") -> bool:
        return await self._change(self.core.add, key, position_ms, note)

    async def note(self, mark_id: int, note: str) -> None:
        await self._change(self.core.note, mark_id, note)

    async def delete(self, mark_id: int) -> None:
        await self._change(self.core.delete, mark_id)

    async def of(self, keys) -> list[TimeMark]:
        try:
            return await asyncio.to_thread(self.core.of, keys)
        except Exception:
            logger.warning("Reading the marked moments failed", exc_info=True)
            return []
