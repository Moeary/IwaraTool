"""The window's side of the local play history (``core/play_history.py``).

The players tell it when something starts, where it is (about once a second: it writes every
``WRITE_EVERY`` seconds, and at once when a play stops) and when it ends. It adds up the time really
listened (a position that moved on by about the time that passed), keeps out the sites Settings leaves
out, and bumps ``state.revision`` so the history page and the "Continue" rows read it again.
"""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field

import flet as ft

from ...config import app_config
from ...core.play_history import Entry, PlayHistory, Session
from ...logging_setup import get_logger
from ...presentation.play_history import write_csv

logger = get_logger(__name__)

WRITE_EVERY = 15.0  # seconds between progress writes while playing
IWARA = "iwara"


@ft.observable
@dataclass
class HistoryState:
    revision: int = 0


@dataclass
class _Play:
    """One item playing: the last position seen, when, and what is not written yet."""
    seen_at: float = 0.0
    position: int = 0
    duration: int = 0
    listened: int = 0  # ms not written yet
    written_at: float = 0.0
    part: tuple[str, str, int, int] | None = None
    playing: bool = False
    written: tuple | None = None  # (position, part)
    extra: dict = field(default_factory=dict)

    def is_written(self) -> bool:
        return not self.listened and self.written == (self.position, self.part)


def site_of(key: str) -> str:
    """The site an item comes from (its source's key; Iwara's own IDs carry no prefix)."""
    from ...core.media_sources import source_for

    source = source_for(key)
    return source.key if source is not None else IWARA


def site_label(site: str) -> str:
    from ...core.media_sources import SOURCES

    if site == IWARA:
        return "Iwara"
    return next((source.label for source in SOURCES if source.key == site), site)


def off_sites() -> set[str]:
    return {part.strip() for part in str(app_config.play_history_off_sites or "").split(",") if part.strip()}


def set_site_recorded(site: str, on: bool) -> None:
    sites = off_sites()
    (sites.discard if on else sites.add)(site)
    app_config.play_history_off_sites = ",".join(sorted(sites))


def recorded(site: str) -> bool:
    return bool(app_config.play_history_enabled) and site not in off_sites()


class HistoryStore:
    def __init__(self, shell, db_path: str | None):
        self.shell = shell
        self.core = PlayHistory(db_path)
        self.state = HistoryState()
        self._plays: dict[str, _Play] = {}
        self._anew: set[str] = set()
        self._parts: dict[str, tuple[str, tuple[str, str, int, int]] | None] = {}  # (see as_part)

    # ── from the players ─────────────────────────────────────────────────────

    def started(self, key: str, *, title: str = "", author: str = "", cover: str = "", trail=None) -> None:
        """``trail``: the way to it (provenance.py); None: the pages behind the one showing now."""
        self._anew.discard(key)
        site = site_of(key)
        if not key or not self._recorded(key):
            return
        from .provenance import current_trail, from_history

        if trail is None:
            trail = current_trail(self.shell)
        if from_history(trail):
            trail = ()  # played again from the history: the way to it stays what it was
        self._plays[key] = _Play(seen_at=time.monotonic(), written_at=time.monotonic())
        self._run(self.core.started, self._kept_as(key)[0], site, title=title, author=author, cover=cover, trail=trail)

    def as_part(self, key: str, whole: str, part: tuple[str, str, int, int] | None) -> None:
        """``key``, which plays as a video of its own, is a track of ``whole``: the history keeps that, at this
        track.  Without a ``part`` it is no track to continue at, and the history leaves it out."""
        self._parts[key] = (whole, part) if part is not None else None

    def _recorded(self, key: str) -> bool:
        return recorded(site_of(key)) and self._parts.get(key, ()) is not None

    def _kept_as(self, key: str, part=None) -> tuple:
        return self._parts.get(key) or (key, part)

    def anew(self, key: str) -> None:
        """Its player will go on from another item's second (a film's other version): a play of its own."""
        self._anew.add(key)

    def continued(self, key: str) -> bool:
        """The same play goes on in another player (the mini player and back): not counted again.
        False: it is a play of its own, to be ``started``."""
        if key in self._anew:
            return False
        if key and key not in self._plays and self._recorded(key):
            self._plays[key] = _Play(seen_at=0.0, written_at=time.monotonic())
        return True

    def progress(self, key: str, position_ms: int, duration_ms: int, *, playing: bool = True,
                 part: tuple[str, str, int, int] | None = None) -> None:
        play = self._plays.get(key)
        if play is None or not recorded(site_of(key)):
            return
        now = time.monotonic()
        if playing and play.seen_at:
            moved, passed = position_ms - play.position, (now - play.seen_at) * 1000
            if 0 < moved <= passed * 2.5 + 1500:  # playing along (a jump or a seek is not listening)
                play.listened += int(min(passed, moved * 2))  # the time it took (2× speed: half the media)
        play.seen_at, play.position, play.duration, play.part = now, int(position_ms), int(duration_ms), part
        paused, play.playing = play.playing and not playing, playing
        if paused or now - play.written_at >= WRITE_EVERY:
            self._write(key, play)

    def stopped(self, key: str) -> None:
        """The player closed (or moved on): where it stopped is written now."""
        play = self._plays.pop(key, None)
        if play is not None and recorded(site_of(key)) and (play.duration or play.part):
            self._write(key, play, bump=True)

    def finished(self, key: str) -> None:
        play = self._plays.pop(key, None)
        if play is None or not recorded(site_of(key)):
            return
        listened = play.listened
        whole, part = self._kept_as(key, play.part)
        # The end of one track is the work's only when it is the last one (the core tells).
        self._run(self.core.progress, whole, play.duration, play.duration, listened_ms=listened, part=part,
                  finished=None if key in self._parts else True, bump=True)

    def _write(self, key: str, play: _Play, *, bump: bool = False) -> None:
        """Only what is new: a paused queue does not take the work back from the player that went on with it."""
        play.written_at = time.monotonic()
        if play.is_written():
            if bump:
                self.state.revision += 1
            return
        listened, play.listened, play.written = play.listened, 0, (play.position, play.part)
        whole, part = self._kept_as(key, play.part)

        def failed() -> None:  # the next look at it writes it
            play.written, play.listened = None, play.listened + listened

        self._run(self.core.progress, whole, play.position, play.duration, listened_ms=listened, part=part, bump=bump,
                  failed=failed)

    # ── from the pages ───────────────────────────────────────────────────────

    async def recent(self, **kwargs) -> list[Entry]:
        return await asyncio.to_thread(self.core.recent, **kwargs)

    async def sessions(self, **kwargs) -> list[Session]:
        return await asyncio.to_thread(self.core.sessions, **kwargs)

    async def resumable(self, **kwargs) -> list[Entry]:
        return await asyncio.to_thread(self.core.resumable, **kwargs)

    async def get(self, key: str) -> Entry | None:
        return await asyncio.to_thread(self.core.get, key)

    async def sites(self) -> dict[str, int]:
        return await asyncio.to_thread(self.core.sites)

    async def export(self, path: str, *, plays: bool, site: str = "", query: str = "") -> int:
        """Write what the page finds, all of it, as CSV: a row for each item, or for each play."""
        found = await (self.sessions if plays else self.recent)(site=site, query=query, limit=-1)
        await asyncio.to_thread(write_csv, path, found, plays=plays)
        return len(found)

    async def delete(self, keys) -> None:
        await asyncio.to_thread(self.core.delete, list(keys))
        self.state.revision += 1

    async def clear(self, site: str = "") -> int:
        removed = await asyncio.to_thread(self.core.clear, site)
        self.state.revision += 1
        return removed

    def _run(self, fn, *args, bump: bool = True, failed=lambda: None, **kwargs) -> None:
        async def work() -> None:
            try:
                await asyncio.to_thread(fn, *args, **kwargs)
            except Exception:
                logger.warning("Could not write the play history", exc_info=True)
                failed()
                return
            if bump:
                self.state.revision += 1

        try:
            self.shell.page.run_task(work)
        except Exception:
            logger.debug("No page to write the play history from", exc_info=True)
            failed()

    def close(self) -> None:
        for key in list(self._plays):
            play = self._plays.pop(key)
            if play.is_written() or not (play.duration or play.part):  # (still opening: the last position stays)
                continue
            whole, part = self._kept_as(key, play.part)
            try:  # the window is going: written here, not on the loop
                self.core.progress(whole, play.position, play.duration, listened_ms=play.listened, part=part)
            except Exception:
                pass
        self.core.close()
