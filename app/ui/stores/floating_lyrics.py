"""Floating lyrics: the line spoken, over other apps, while the audio queue plays.

On the desktop a transparent window shows it (``services/lyrics_window``); on Android the packaged
player draws it over the other apps (``PlayerVideo.floating_lyrics``, which needs the "display over
other apps" permission).  Whether it is on, its size, color, place and lock are remembered.
"""
from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass

import flet as ft

from ...config import app_config
from ...i18n import tr
from ...logging_setup import get_logger

logger = get_logger(__name__)

SAVED = "floating_lyrics"
DEFAULT_SIZE = 2
PHONE_SIZE = 0.62  # of the desktop window's sizes


@dataclass(frozen=True, slots=True)
class LyricView:
    """What it shows now."""

    text: str = ""
    following: str = ""
    playing: bool = False
    under: str | None = None  # its translation, when lines show with theirs ("": this one has none)


@ft.observable
@dataclass
class FloatingState:
    on: bool = False
    locked: bool = False  # clicks go through to what is behind it
    size: int = DEFAULT_SIZE  # an index of ``lyrics_window.SIZES``
    color: int = 0  # an index of ``lyrics_window.COLORS``
    following: bool = False  # the next line under the one spoken
    place: tuple[float, float] | None = None  # the desktop window's left / top; None: bottom middle


def view_of(audio) -> LyricView:
    """The line spoken and the next one; a track without subtitles shows its title."""
    state, track = audio.state, audio.track
    if not state.lyrics:
        return LyricView(track.name if track else state.work_title, "", state.playing)
    following = state.near + 1
    spoken = state.lyrics[state.lyric] if state.lyric >= 0 else None
    paired = any(line.under for line in state.lyrics)
    return LyricView(spoken.text if spoken else "",
                     state.lyrics[following].text if following < len(state.lyrics) else "", state.playing,
                     (spoken.under if spoken else "") if paired else None)


class FloatingLyrics:
    def __init__(self, shell):
        self.shell = shell
        self.view = LyricView()
        self.state = FloatingState(**self._saved())
        self._window = None
        self._active = False  # a queue is there to show
        self._saving: asyncio.TimerHandle | None = None

    # ── remembered ───────────────────────────────────────────────────────────

    @staticmethod
    def _saved() -> dict:
        from ..services.lyrics_window import COLORS, SIZES

        try:
            data = json.loads(str(app_config.get_ui_value(SAVED, "") or "{}"))
            place = data.get("place")
            return {"on": bool(data.get("on")), "locked": bool(data.get("locked")),
                    "size": min(len(SIZES) - 1, max(0, int(data.get("size", DEFAULT_SIZE)))),
                    "color": int(data.get("color", 0)) % len(COLORS), "following": bool(data.get("following")),
                    "place": (float(place[0]), float(place[1])) if place else None}
        except (ValueError, TypeError, AttributeError, IndexError):
            return {}

    def _save(self) -> None:
        state = self.state
        app_config.set_ui_value(SAVED, json.dumps({
            "on": state.on, "locked": state.locked, "size": state.size, "color": state.color, "following": state.following,
            "place": state.place}))

    def _changed(self) -> None:
        self._save()
        if self._window is not None:
            self._window.show()

    def two_rows(self, view: LyricView) -> bool:
        return self.state.following or view.under is not None

    def second(self, view: LyricView) -> str:
        """Under the line: its translation when they are shown together, else the next line when that is wanted."""
        return view.under if view.under is not None else view.following if self.state.following else ""

    def overlay(self, view: LyricView) -> str:
        """What Android draws; nothing elsewhere or while it is off."""
        if not (self.state.on and self.available and self.shell.caps.mobile):
            return ""
        from ..services.lyrics_window import COLORS, SIZES

        return json.dumps({"text": view.text, "next": self.second(view), "locked": self.state.locked,
                           "size": round(SIZES[self.state.size] * PHONE_SIZE, 1), "color": COLORS[self.state.color]},
                          ensure_ascii=False)

    # ── switches ─────────────────────────────────────────────────────────────

    @property
    def available(self) -> bool:
        return self.shell.caps.floating_lyrics

    async def turn_on(self) -> None:
        if not self.available or self.state.on:
            return
        if self.shell.caps.mobile and not await self._allowed_on_android():
            return
        self.state.on = True
        self._save()
        self._refresh()

    async def turn_off(self) -> None:
        self.state.on = self.state.locked = False
        self._save()
        self._refresh()

    async def lock(self) -> None:
        self.state.locked = True
        self._changed()

    async def unlock(self) -> None:
        self.state.locked = False
        self._changed()

    async def smaller(self) -> None:
        self.state.size = max(0, self.state.size - 1)
        self._changed()

    async def larger(self) -> None:
        from ..services.lyrics_window import SIZES

        self.state.size = min(len(SIZES) - 1, self.state.size + 1)
        self._changed()

    async def next_color(self) -> None:
        from ..services.lyrics_window import COLORS

        self.state.color = (self.state.color + 1) % len(COLORS)
        self._changed()

    async def toggle_next(self) -> None:
        self.state.following = not self.state.following
        self._changed()

    async def reset_place(self) -> None:
        self.state.place = None
        self._save()
        if self._window is not None:
            self._window.reset_place()
        elif self.shell.caps.mobile and self.shell.audio.ref.current is not None:
            await self.shell.audio.ref.current.reset_floating_lyrics()

    async def _allowed_on_android(self) -> bool:
        """The system's own switch: opened when it is off (it is a settings page, not a prompt)."""
        from ..services.notify import notice

        video = self.shell.audio.ref.current
        try:
            if video is None or await video.floating_lyrics_allowed(ask=True):
                return video is not None
        except Exception:
            logger.debug("Floating lyrics are not in this client", exc_info=True)
            return False
        notice(self.shell.page, "info", tr("Allow “Display over other apps”", "请允许“显示在其他应用上层”",
                                           "「他のアプリの上に重ねて表示」を許可してください"),
               tr("Turn it on for IwaraTool on the page that opened, then switch the floating lyrics on again.",
                  "在打开的系统页面里为 IwaraTool 开启后，再打开一次悬浮歌词。",
                  "開いた画面で IwaraTool を許可してから、もう一度フローティング歌詞をオンにしてください。"))
        return False

    # ── following the queue ──────────────────────────────────────────────────

    def sync(self, active: bool, view: LyricView) -> None:
        """From the audio host: what plays now (``active``: there is a queue)."""
        self._active = active
        changed, self.view = view != self.view, view
        if self._window is not None and changed and active:
            self._window.show()
        self._refresh()

    def _refresh(self) -> None:
        """Open or close the desktop window to match."""
        if not self.shell.caps.desktop or not self.available:
            return
        wanted = self.state.on and self._active
        if wanted and self._window is None:
            from ..services.lyrics_window import LyricsWindow

            self._window = window = LyricsWindow(self)
            self.shell.page.run_task(self._open, window)
        elif not wanted and self._window is not None:
            window, self._window = self._window, None
            self.shell.page.run_task(window.close)

    async def _open(self, window) -> None:
        if await window.open() or self._window is not window:
            return
        self._window = None
        self.state.on = False  # not saved: the next start tries again
        from ..services.notify import notice

        notice(self.shell.page, "warning", tr("The desktop lyrics could not open", "无法打开桌面歌词",
                                              "デスクトップ歌詞を開けませんでした"))

    # ── from the window ──────────────────────────────────────────────────────

    def run(self, action) -> None:
        """A button of the window: its work belongs to the main window's page."""
        self.shell.page.run_task(action)

    async def toggle(self) -> None:
        await self.shell.audio.toggle()

    async def previous(self) -> None:
        await self.shell.audio.step(-1)

    async def following(self) -> None:
        await self.shell.audio.step(1)

    def window_moved(self, left: float, top: float) -> None:
        async def moved() -> None:
            self.state.place = (left, top)
            if self._saving is not None:
                self._saving.cancel()
            self._saving = asyncio.get_running_loop().call_later(0.6, self._save)

        self.run(moved)

    def window_gone(self, window) -> None:
        """Closed by the system or crashed: off, until switched on again."""
        async def gone() -> None:
            if self._window is window:
                self._window = None
                await window.close()
                await self.turn_off()

        self.run(gone)

    def close(self) -> None:
        if self._saving is not None:
            self._saving.cancel()
            self._save()
        window, self._window = self._window, None
        if window is not None:
            window.kill()
