"""Temporary copies: what the search and detail pages downloaded under the temporary rule.

Those files keep no history row, so the library cannot list them; this store
lists the temporary rules' folders on disk instead (``manager.list_temporary_copies``).
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any

import flet as ft

from ...logging_setup import get_logger

logger = get_logger(__name__)


@ft.observable
@dataclass
class TemporaryState:
    loaded: bool = False
    loading: bool = False
    error: str = ""
    copies: list[dict[str, Any]] = field(default_factory=list)
    selected: frozenset[str] = field(default_factory=frozenset)  # file paths


class TemporaryCopies:
    def __init__(self, manager: Any):
        self.manager = manager
        self.state = TemporaryState()

    async def load(self) -> None:
        state = self.state
        state.loading = True
        try:
            copies = await asyncio.to_thread(self.manager.list_temporary_copies)
            state.error = ""
        except Exception as exc:
            logger.exception("Listing temporary copies failed")
            copies, state.error = state.copies, str(exc)
        paths = {copy["path"] for copy in copies}
        state.copies = list(copies)
        state.selected = frozenset(path for path in state.selected if path in paths)
        state.loading = False
        state.loaded = True

    def toggle(self, path: str) -> None:
        self.state.selected = self.state.selected ^ {path}

    def select_all(self) -> None:
        self.state.selected = frozenset(copy["path"] for copy in self.state.copies)

    def clear_selection(self) -> None:
        self.state.selected = frozenset()

    def total_size(self, paths=None) -> int:
        wanted = None if paths is None else set(paths)
        return sum(int(c.get("size", 0) or 0) for c in self.state.copies if wanted is None or c["path"] in wanted)

    async def delete(self, paths: list[str]) -> tuple[int, list[str]]:
        result = await asyncio.to_thread(self.manager.delete_temporary_copies, list(paths))
        await self.load()
        return result

    async def open_folder(self, path: str) -> tuple[bool, str]:
        import os

        return await asyncio.to_thread(self.manager._open_system_path, os.path.dirname(path))
