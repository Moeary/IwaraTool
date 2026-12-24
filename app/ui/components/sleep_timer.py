"""The sleep timer: playback stops after some minutes, or at the end of what plays.

One timer per page, not per player: it outlives the video page's player when the mini player takes over, and
one browser tab's timer must not pause another's videos.  Audio works grow quiet over the last seconds: a sudden
silence wakes whoever fell asleep to them.
"""
from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable

from ...i18n import tr
from ...logging_setup import get_logger
from ..services.notify import notice
from ..services.per_page import for_page

logger = get_logger(__name__)

SLEEP_MINUTES = (15, 30, 60)  # few: the menu is also the fullscreen one, and a dialog would open behind it
SLEEP_AUDIO_MINUTES = (15, 30, 45, 60, 90)
SLEEP_END_OF_VIDEO = -1
FADE_SECONDS = 20

_SLEEP: dict[int, dict] = {}
# page -> the audio queue's: ``pause()``, and before it ``fade(seconds, running)``, which takes that long and
# puts the sound back when ``running()`` says that the timer was changed.
_HOOKS: dict[int, tuple[Callable[[], Awaitable], Callable[..., Awaitable]]] = {}


def _timer(page) -> dict:
    return for_page(_SLEEP, page, lambda: {"minutes": 0, "deadline": 0.0, "serial": 0})


def sleep_choice(page) -> int:
    """The page's running timer: minutes, ``SLEEP_END_OF_VIDEO``, or 0 when off."""
    return int(_timer(page)["minutes"])


def sleep_minutes_left(page, now: float) -> int:
    timer = _timer(page)
    return max(1, round((timer["deadline"] - now) / 60)) if timer["minutes"] > 0 else 0


def set_sleep_timer(page, minutes: int) -> None:
    """Start (or with 0 cancel) the page's timer; ``SLEEP_END_OF_VIDEO`` waits for the playing video to end."""
    timer = _timer(page)
    timer["serial"] += 1
    timer["minutes"] = minutes
    timer["deadline"] = 0.0
    if minutes > 0:
        timer["deadline"] = asyncio.get_running_loop().time() + minutes * 60
        page.run_task(_sleep_after, page, timer["serial"], minutes * 60)


def on_sleep(page, pause, fade) -> None:
    """The audio queue's part (coroutine functions, see ``_HOOKS``).  ``pause`` runs beside the pausing of every
    player: a queue still being prepared has none yet and must not start afterwards."""
    _HOOKS[id(page)] = pause, fade


async def _sleep_after(page, serial: int, seconds: float) -> None:
    from .player import _pause_all

    def running() -> bool:
        timer = _SLEEP.get(id(page))  # gone with a closed tab
        return timer is not None and timer["serial"] == serial

    await asyncio.sleep(seconds - FADE_SECONDS)
    pause, fade = _HOOKS.get(id(page), (None, None))
    if running():
        await (fade(FADE_SECONDS, running) if fade is not None else asyncio.sleep(FADE_SECONDS))
    if not running():
        return
    set_sleep_timer(page, 0)
    await _pause_all(page)
    if pause is not None:
        try:
            await pause()
        except Exception:
            logger.debug("Pausing on the sleep timer failed", exc_info=True)
    notice(page, "info", tr("Sleep timer: playback paused", "定时停止：已暂停播放", "スリープタイマー：再生を一時停止しました"))


def sleep_at_end(page) -> bool:
    """A video ended: True (and the page's timer is spent) when the timer was waiting for it."""
    timer = _timer(page)
    if timer["minutes"] != SLEEP_END_OF_VIDEO:
        return False
    timer["serial"] += 1
    timer["minutes"] = 0
    return True


def forget(page) -> None:
    _SLEEP.pop(id(page), None)
    _HOOKS.pop(id(page), None)
