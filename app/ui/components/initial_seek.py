"""Seek once the media reports its duration, with one scoped Start over action."""
from __future__ import annotations

import asyncio

from ...i18n import tr
from ...logging_setup import get_logger
from ...presentation.formatting import _format_duration
from ..services.notify import notice

logger = get_logger(__name__)
SEEK_ATTEMPTS = 3


def milliseconds(value) -> int:
    if isinstance(value, (int, float)):
        return int(value)
    return int(getattr(value, "in_milliseconds", 0) or 0)


class InitialSeek:
    def __init__(self):
        self._generation = 0
        self._target = 0
        self._offer = False
        self._seeking = False
        self._notice = None

    @property
    def pending(self) -> bool:
        """A poll made while buffering must not overwrite an existing resume point with zero."""
        return bool(self._target or self._seeking)

    def schedule(self, position_ms: int, *, offer: bool = False) -> None:
        self.cancel()
        self._target = max(0, int(position_ms))
        self._offer = offer

    def cancel(self) -> None:
        self._generation += 1
        self._target = 0
        self._seeking = False
        bar, self._notice = self._notice, None
        if bar and bar.open and bar.parent:
            # A later dialog or unrelated notice may be above this one.
            bar.open = False
            try:
                bar.update()
            except RuntimeError:
                pass  # the window already closed

    async def loaded(self, page, video) -> None:
        if not self._target:
            return
        generation = self._generation
        try:
            duration = milliseconds(await video.get_duration())
        except Exception:
            return
        if duration <= 0 or not self._target or generation != self._generation:
            return  # media_kit may announce a zero length first
        target = min(self._target, max(0, duration - 1000))
        self._target = 0
        self._seeking = True
        try:
            for _ in range(SEEK_ATTEMPTS):
                before = milliseconds(await video.get_current_position())
                if generation != self._generation:
                    return
                await video.seek(target)
                await asyncio.sleep(0.5)
                if generation != self._generation:
                    return
                after = milliseconds(await video.get_current_position())
                if generation != self._generation:
                    return
                if target - 2000 <= after <= target + 3500:
                    break
                if not 0 <= after - before <= 3000:
                    return  # the viewer jumped elsewhere during buffering
            else:
                return  # the stream ignored the seek
        except Exception:
            logger.debug("Seeking to %s ms failed", target, exc_info=True)
            return
        finally:
            if generation == self._generation:
                self._seeking = False
        if not self._offer or not target:
            return

        async def restart():
            if generation == self._generation:
                await video.seek(0)

        stamp = _format_duration(target / 1000)
        self._notice = notice(page, "info", tr(f"Continuing from {stamp}", f"已从 {stamp} 继续播放", f"{stamp} から再生を続けます"),
                              action=tr("Start over", "从头播放", "最初から"),
                              on_action=lambda: page.run_task(restart), duration_ms=5000)
