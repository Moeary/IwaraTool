"""A window's built-in player and its covers share one set of resume points."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass

import flet as ft

from ...config import app_config
from ...core.playback import positions


@ft.observable
@dataclass
class ProgressState:
    revision: int = 0


class PlaybackProgress:
    """A browser session never reads the host's or another visitor's playback file."""

    def __init__(self, *, persistent: bool):
        self.persistent = persistent
        self.enabled = app_config.playback_resume_enabled
        self.state = ProgressState()
        self._points: dict[str, positions.Progress] = {}
        self._loaded = not persistent

    @property
    def count(self) -> int:
        return len(self._points)

    def set_enabled(self, enabled: bool) -> None:
        if self.persistent:
            app_config.playback_resume_enabled = enabled
        self.enabled = enabled
        self.state.revision += 1

    async def prepare(self, *, include_hidden: bool = False) -> None:
        if self._loaded or (not self.enabled and not include_hidden):
            return
        points = await asyncio.to_thread(positions.snapshot)
        if not self._loaded:  # another read, clear or player cleanup may have finished first
            self._loaded = True
            self._points = points
            if points:
                self.state.revision += 1

    def get(self, video_id: str) -> positions.Progress | None:
        return self._points.get(video_id) if self.enabled and video_id else None

    async def resume_position(self, video_id: str) -> int:
        await self.prepare()
        point = self.get(video_id)
        return point.position_ms if point else 0

    def remember(self, video_id: str, position_ms: int, duration_ms: int) -> None:
        if not self.enabled or not video_id:
            return
        if self.persistent:
            # Player cleanup also runs during app shutdown. Finish the small atomic write here.
            positions.remember(video_id, position_ms, duration_ms)
            if not self._loaded:
                self._points = positions.snapshot()
                self._loaded = True
                self.state.revision += 1
                return
        previous = self._points.pop(video_id, None)
        point = positions.checkpoint(position_ms, duration_ms, video_id)
        if point:
            self._points[video_id] = point
            while len(self._points) > positions.KEEP:
                self._points.pop(next(iter(self._points)))
        if point != previous:
            self.state.revision += 1

    def read_again(self) -> None:
        """Files go by other keys now (``positions.rename``)."""
        if self.persistent and self._loaded:
            self._points = positions.snapshot()
            self.state.revision += 1

    def clear(self) -> bool:
        if self.persistent and not positions.clear():
            return False
        self._points.clear()
        self._loaded = True
        self.state.revision += 1
        return True
