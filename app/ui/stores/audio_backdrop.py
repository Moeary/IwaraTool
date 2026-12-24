"""The picture behind the audio player's page: finding it, and what is chosen for a work or for all of them.

``core/backdrops.py`` has the order in which the choices count, ``core/backdrop_pictures.py`` the files.
"""
from __future__ import annotations

import asyncio
import threading
import weakref
from dataclasses import dataclass, replace

import flet as ft

from ...config import app_config
from ...core import backdrop_pictures, backdrops
from ...core.asmr.models import Node
from ...core.backdrop_pictures import Picture, WorkPictures
from ...core.backdrops import COVER, DEFAULT, DEVICE, NONE, TONES, UNSET, WORK, Backdrop, WorkBackdrops
from ...core.play_history import PlayHistory
from ...logging_setup import get_logger
from ..components import lyrics_view

logger = get_logger(__name__)

PATIENCE = 0.25  # seconds without anything before the cover stands in for a picture still loading

_files = threading.Lock()  # a picture of the device is copied and chosen, or the unused copies go
# The browsers' pages on a server: what they chose for a work is known to them only.
_pages: weakref.WeakSet[AudioBackdrop] = weakref.WeakSet()


@ft.observable
@dataclass
class BackdropState:
    work_key: str = ""  # the work the rest is about
    picture: Picture = Picture(NONE)
    pictures: tuple[Node, ...] = ()  # the work's, to choose from
    loading: bool = False
    own: Backdrop = Backdrop()  # chosen for this work
    everywhere: Backdrop = Backdrop()  # chosen for every work
    blur: int = DEFAULT.blur
    dim: int = UNSET  # by the picture's tones
    tones: tuple[int, int] = TONES


class AudioBackdrop:
    def __init__(self, session):
        self.session = session
        self.state = BackdropState()
        self._turn = 0
        self._unreadable: set[str] = set()  # files this client could not decode

    @property
    def available(self) -> bool:
        """The WebAssembly page has no folder to keep pictures in: it shows the cover."""
        return not self.session.shell.caps.wasm

    def _works(self) -> WorkBackdrops | None:
        history = getattr(self.session.shell, "play_history", None)
        return WorkBackdrops(history.core) if history is not None else None

    # ── showing ──────────────────────────────────────────────────────────────

    async def show(self, work_key: str) -> None:
        """The player's page opened, or another work plays behind it."""
        state = self.state
        if work_key != state.work_key:
            self._turn += 1
            state.work_key, state.picture, state.pictures = work_key, Picture(NONE), ()
        if not self.available:
            state.picture = Picture(COVER)
            return
        works = self._works()
        if works is not None and not works.persistent:
            _pages.add(self)
        turn = self._turn
        own, everywhere = await asyncio.to_thread(lambda: (self._own(work_key), backdrops.everywhere()))
        if turn == self._turn:
            state.own, state.everywhere = own, everywhere
            await self._look()

    def _own(self, work_key: str) -> Backdrop:
        works = self._works()
        try:
            return works.get(work_key) if works is not None else Backdrop()
        except Exception:
            logger.warning("Reading the work's backdrop failed", exc_info=True)
            return Backdrop()

    async def _look(self) -> None:
        """Find the picture that counts now; until then the one before stays (the cover, for another work)."""
        self._turn += 1
        turn, state = self._turn, self.state
        look = backdrops.look(state.own, state.everywhere)
        state.blur, state.dim = look.blur, look.dim
        state.loading = True
        pictures = WorkPictures(state.work_key, self.session.nodes, self.session.manager)
        finding = asyncio.ensure_future(asyncio.to_thread(
            backdrop_pictures.find, look.tries, pictures, frozenset(self._unreadable)))
        done, _waiting = await asyncio.wait({finding}, timeout=PATIENCE)
        if not done and turn == self._turn and state.picture.source == NONE:
            state.picture = Picture(COVER)
        try:
            found = await finding
        except Exception:
            logger.warning("The picture behind the player was not found", exc_info=True)
            found = Picture(COVER)
        if turn != self._turn:
            return
        state.picture, state.loading = found, False
        shown = tuple(await asyncio.to_thread(lambda: pictures.shown))  # (the library's queue asks the site)
        if turn == self._turn:
            state.pictures = shown

    def dim(self, dark: bool, chosen: int | None = None) -> int:
        """How much of the page's color lies over the picture now (or with ``chosen``), 0–100."""
        chosen = self.state.dim if chosen is None else chosen
        return chosen if chosen >= 0 else backdrops.dimming(self.state.tones, dark)

    def measured(self, tones) -> None:
        """The client has the picture and says how dark and how bright it is."""
        try:
            dark, bright = (int(tone) for tone in tones)
        except (TypeError, ValueError):
            return
        self.state.tones = dark, bright

    async def unreadable(self, path: str) -> bool:
        """The client cannot decode ``path``: on to what counts next.  True: it was chosen by hand."""
        picture = self.state.picture
        if not path or path != picture.path or path in self._unreadable:
            return False
        self._unreadable.add(path)
        await self._look()
        return picture.source in (DEVICE, WORK)

    # ── choosing ─────────────────────────────────────────────────────────────

    def chosen(self, everywhere: bool) -> Backdrop:
        return self.state.everywhere if everywhere else self.state.own

    async def choose(self, everywhere: bool, source: str, picture: str = "") -> None:
        """Show this kind of picture, for every work or the one playing; ``source`` "": as the next place says."""
        await self._save(everywhere, replace(self.chosen(everywhere), source=source, picture=picture))
        await self._changed()

    async def reset(self, everywhere: bool) -> None:
        """Nothing of its own any more: picture, blur and dimming."""
        await self._save(everywhere, Backdrop())
        await self._changed()

    async def _changed(self) -> None:
        await self._look()
        await asyncio.to_thread(self._forget_unused, tuple(_pages))

    async def use_device_picture(self, everywhere: bool, data: bytes) -> None:
        """``ValueError`` for a file that is no picture."""
        system, before = lyrics_view.available(self.session.shell.caps), self.chosen(everywhere)
        works, work_key = self._works(), self.state.work_key

        def copy() -> Backdrop:
            with _files:
                name = backdrop_pictures.keep_device_picture(data, system=system)
                chosen = replace(before, source=DEVICE, picture=name)
                self._keep(works, everywhere, work_key, chosen)
                return chosen

        chosen = await asyncio.to_thread(copy)
        if work_key == self.state.work_key:
            self._set(everywhere, chosen)
            await self._look()
        elif everywhere:  # another work plays by now: its own choice and this one are read anew
            self._turn += 1
            await self.show(self.state.work_key)
        await asyncio.to_thread(self._forget_unused, tuple(_pages))

    async def use_work_picture(self, work_key: str, node: Node, data: bytes = b"") -> None:
        """One of a work's pictures behind its own player, also before the work plays; ``data``: the file."""
        if data:
            await asyncio.to_thread(backdrop_pictures.store, work_key, node, data)
        if work_key == self.state.work_key:
            await self.choose(False, WORK, node.file_id)
            return
        works = self._works()
        if works is not None:
            own = replace(await asyncio.to_thread(self._own, work_key), source=WORK, picture=node.file_id)
            await asyncio.to_thread(works.save, work_key, own)

    async def set_level(self, everywhere: bool, *, keep: bool = True, **level: int) -> None:
        """``blur`` or ``dim`` (0–100); ``keep``: remember it (not each step of a drag)."""
        chosen = replace(self.chosen(everywhere), **{name: round(value) for name, value in level.items()})
        if keep:
            await self._save(everywhere, chosen)
        else:
            self._set(everywhere, chosen)
        look = backdrops.look(self.state.own, self.state.everywhere)
        self.state.blur, self.state.dim = look.blur, look.dim

    def _set(self, everywhere: bool, chosen: Backdrop) -> None:
        if everywhere:
            self.state.everywhere = chosen
        else:
            self.state.own = chosen

    async def _save(self, everywhere: bool, chosen: Backdrop) -> None:
        self._set(everywhere, chosen)
        await asyncio.to_thread(self._keep, self._works(), everywhere, self.state.work_key, chosen)

    @staticmethod
    def _keep(works: WorkBackdrops | None, everywhere: bool, work_key: str, chosen: Backdrop) -> None:
        try:
            if everywhere:
                backdrops.save_everywhere(chosen)
            elif works is not None and work_key:
                works.save(work_key, chosen)
        except Exception:
            logger.warning("Keeping the player's backdrop failed", exc_info=True)

    def _forget_unused(self, pages: tuple[AudioBackdrop, ...]) -> None:
        """Copies of the device's pictures that nothing shows any more go.  ``pages``: ``_pages``, which change on
        the loop."""
        works = self._works()
        if works is None:
            return
        if not works.persistent:  # the folder may have been a window's before
            works = WorkBackdrops(PlayHistory(app_config.history_db_path))
        try:
            with _files:
                used = {backdrops.everywhere().picture} | works.device_pictures()
                for page in pages:
                    used |= {page.state.everywhere.picture} | page._works().device_pictures()
                backdrop_pictures.forget_device_pictures(used)
        except Exception:
            logger.debug("Tidying the kept pictures failed", exc_info=True)

    def close(self) -> None:
        """A browser's page closes: nobody sees again what was picked there for a work."""
        if self in _pages:
            _pages.discard(self)
            self._forget_unused(tuple(_pages))
