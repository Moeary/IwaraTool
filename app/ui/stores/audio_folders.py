"""Adding audio folders of this device to the library: what a folder holds, what is chosen, and the run.

``core/asmr/folder_import.py`` does the work in a thread, one audio work after the other, so a run can be
stopped between two of them (or while it waits for the site).  The store lives with the library's: leaving the
page keeps a run going.
"""
from __future__ import annotations

import asyncio
import contextvars
import time
from dataclasses import dataclass, field

import flet as ft

from ...core import asmr
from ...core.asmr import folder_import, local_works
from ...core.asmr.folder_import import Candidate, Outcome
from ...core.cancellation import CancelToken, cancel_scope
from ...core.net_policy import RequestCancelled
from ...logging_setup import get_logger

logger = get_logger(__name__)

SCAN, ADD = "scan", "add"
GIVE_UP = 2  # works in a row the site did not answer for: the connection is gone, not the works
_TELL_EVERY = 0.15  # seconds between two reports of a run: some works take only milliseconds


@ft.observable
@dataclass
class AudioFoldersState:
    folder: str = ""
    busy: str = ""  # SCAN, ADD or ""
    looked: bool = False  # the folder was looked through
    unreadable: int = 0
    ask_site: bool = True
    works: list[Candidate] = field(default_factory=list)
    chosen: frozenset[str] = field(default_factory=frozenset)  # the works' folders
    results: dict[str, Outcome | str] = field(default_factory=dict)  # by folder; a text: why it failed
    report: str = ""  # why the last run ended early


@ft.observable
@dataclass
class AudioFoldersProgress:
    folders: int = 0  # looked into
    works: int = 0  # found
    done: int = 0
    total: int = 0
    title: str = ""  # the work being added
    stopping: bool = False


class AudioFolders:
    def __init__(self, shell, library):
        self.shell = shell
        self.library = library
        self.state = AudioFoldersState()
        self.progress = AudioFoldersProgress()
        self._token: CancelToken | None = None

    @property
    def _history(self):
        return self.library.manager.history

    @property
    def asks_site(self) -> bool:
        return self.state.ask_site and asmr.enabled()

    def choosable(self, candidate: Candidate) -> bool:
        if candidate.state == folder_import.PLAIN:
            return self.asks_site  # the site may tell more about it
        return candidate.state != folder_import.KNOWN

    # ── choosing ─────────────────────────────────────────────────────────────

    def toggle(self, folder: str) -> None:
        self.state.chosen = self.state.chosen ^ {folder}

    def choose_all(self) -> None:
        self.state.chosen = frozenset(c.work.folder for c in self.state.works if self.choosable(c))

    def choose_none(self) -> None:
        self.state.chosen = frozenset()

    def set_ask_site(self, value: bool) -> None:
        self.state.ask_site = bool(value)
        self._choose_what_is_new()

    def _choose_what_is_new(self) -> None:
        """Everything there is something to do for, but a second copy of a work: that is for the user to say."""
        self.state.chosen = frozenset(c.work.folder for c in self.state.works
                                      if self.choosable(c) and c.state != folder_import.ELSEWHERE)

    # ── running ──────────────────────────────────────────────────────────────

    def stop(self) -> None:
        """End the run with the request or the folder it is at."""
        if self._token is not None:
            self.progress.stopping = True
            self._token.cancel("stopped")

    def close(self) -> None:
        """The window closes: a thread at work must not keep the app open."""
        if self._token is not None:
            self._token.cancel("closing")

    def _begin(self, busy: str) -> CancelToken:
        self._token = CancelToken()
        self.state.busy = busy
        self.state.report = ""
        for name, value in vars(AudioFoldersProgress()).items():
            if not name.startswith("_"):
                setattr(self.progress, name, value)
        return self._token

    def _end(self) -> None:
        self._token = None
        self.state.busy = ""

    async def look(self, folder: str) -> None:
        """Look through ``folder`` for works."""
        state = self.state
        if state.busy or not folder:
            return
        state.folder, state.looked, state.unreadable = folder, False, 0
        state.works, state.chosen, state.results = [], frozenset(), {}
        token = self._begin(SCAN)
        tell = self._teller()

        def work() -> tuple[local_works.Scan, list[Candidate]]:
            with cancel_scope(token):
                scan = local_works.scan(folder, tell)
                return scan, self._review(scan.works)

        try:
            scan, found = await asyncio.to_thread(work)
            state.works, state.unreadable = found, scan.unreadable
            state.looked = not scan.stopped or bool(found)
            self._choose_what_is_new()
        except Exception as exc:
            logger.exception("Looking for audio works failed")
            state.report = str(exc)
        self._end()

    def _review(self, works: list[local_works.LocalWork]) -> list[Candidate]:
        """What there is to do first, each group in the order of the folders.  Blocking."""
        order = (folder_import.NEW, folder_import.MOVED, folder_import.MORE, folder_import.PLAIN,
                 folder_import.ELSEWHERE, folder_import.KNOWN)
        return sorted(folder_import.review(self._history, works), key=lambda found: order.index(found.state))

    def _teller(self):
        """Reports a scan's progress on the loop, a few times a second."""
        loop, context, last = asyncio.get_running_loop(), contextvars.copy_context(), [0.0]

        def show(folders: int, works: int) -> None:
            self.progress.folders, self.progress.works = folders, works

        def tell(folders: int, works: int) -> None:
            if time.monotonic() - last[0] >= _TELL_EVERY:
                last[0] = time.monotonic()
                loop.call_soon_threadsafe(show, folders, works, context=context.copy())

        return tell

    async def add(self) -> tuple[list[Outcome], int]:
        """Add the chosen works: what came of each that was added, and how many failed."""
        state, progress = self.state, self.progress
        works = [c for c in state.works if c.work.folder in state.chosen and self.choosable(c)]
        if state.busy or not works:
            return [], 0
        token, ask_site = self._begin(ADD), self.asks_site
        progress.total = len(works)
        results: dict[str, Outcome | str] = {}
        silent, told = 0, 0.0

        def bring_in(candidate: Candidate) -> Outcome:
            with cancel_scope(token):
                return folder_import.bring_in(self._history, candidate.work, ask_site=ask_site)

        for index, candidate in enumerate(works):
            if token.cancelled:
                break
            if ask_site or time.monotonic() - told >= _TELL_EVERY:
                told = time.monotonic()
                progress.done, progress.title = index, candidate.title
                state.results = {**state.results, **results}
            try:
                result: Outcome | str = await asyncio.to_thread(bring_in, candidate)
                silent = 0
            except RequestCancelled:
                break
            except asmr.AsmrError as exc:
                result, silent = str(exc), silent + 1
            except Exception as exc:
                logger.exception("Adding an audio folder failed")
                result = str(exc) or type(exc).__name__
            results[candidate.work.folder] = result
            if silent >= GIVE_UP:
                state.report = str(result)
                break
        state.results = {**state.results, **results}
        state.works = await asyncio.to_thread(self._reviewed, state.works)
        outcomes = {folder: result for folder, result in results.items() if isinstance(result, Outcome)}
        if any(outcome.completed or outcome.relinked for outcome in outcomes.values()):
            self.shell.progress.read_again()
        state.chosen = frozenset(c.work.folder for c in state.works if self.choosable(c)
                                 and c.work.folder in state.chosen and c.work.folder not in outcomes)
        self._end()
        return list(outcomes.values()), len(results) - len(outcomes)

    async def refresh(self) -> None:
        """The page shows again: the library may have changed since (works removed, or downloaded)."""
        state = self.state
        if state.busy or not state.works:
            return
        listed = state.works
        works = await asyncio.to_thread(self._reviewed, listed)
        if state.busy or state.works is not listed:
            return
        changed = {new.work.folder for old, new in zip(listed, works) if old.state != new.state}
        if changed:
            state.works = works
            state.results = {folder: result for folder, result in state.results.items() if folder not in changed}
            self._choose_what_is_new()

    def _reviewed(self, found: list[Candidate]) -> list[Candidate]:
        """The list against what the library has now, each work where it stood."""
        try:
            folder_import.forget_covers(self._history)
            return folder_import.review(self._history, [candidate.work for candidate in found])
        except Exception:
            logger.exception("Reading the library after adding audio folders failed")
            return found
