"""Translating the subtitles that play: the run, what is translated so far, and which of the texts show.

``core/translation`` asks the service the listener set up (``ai_service.py``).  A run goes on when the track or the page
changes.  Every answer is written down at once: a stop or an error loses nothing that was translated.
"""
from __future__ import annotations

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass

import flet as ft

from ...config import app_config
from ...core.asmr import lyrics as asmr_lyrics
from ...core.asmr import tree as asmr_tree
from ...core.asmr.lyrics import Line
from ...core.asmr.playback import Track
from ...core.cancellation import CancelToken
from ...core.openai_api import Service, ServiceError, quoted
from ...core.translation import Language, language, lines, run
from ...core.translation.store import SubtitleTranslations, key_of
from ...i18n import tr
from ...logging_setup import get_logger
from .ai_service import AiService

logger = get_logger(__name__)

VIEW, LANGUAGE = "translation_view", "translation_language"  # remembered choices


@ft.observable
@dataclass
class TranslationState:
    view: str = lines.TRANSLATED
    language: str = ""  # "": the interface's
    # of the subtitle shown
    words: int = 0  # lines with words in them
    found: int = 0  # translated ones
    made_by: str = ""  # the model
    # what a run would take
    whole: bool = False  # every track of the queue, not only the one that plays
    counting: bool = False
    ahead: int = 0  # lines
    subtitles: int = 0
    # the run
    running: bool = False
    stopping: bool = False
    name: str = ""  # the track whose lines it is at
    done: int = 0
    total: int = 0
    report: str = ""  # how the last one ended
    failed: bool = False


@dataclass
class Piece:
    """One subtitle to translate."""

    name: str
    key: str
    texts: tuple[str, ...]
    known: dict[int, str]
    start: int = 0

    @property
    def wanted(self) -> list[int]:
        return lines.wanted(self.texts, self.known)


class AudioTranslation:
    def __init__(self, session):
        self.session = session
        self.ai = AiService(session.shell)
        view = str(app_config.get_ui_value(VIEW, "") or "")
        self.state = TranslationState(view=view if view in lines.VIEWS else lines.TRANSLATED,
                                      language=str(app_config.get_ui_value(LANGUAGE, "") or ""))
        self._texts: tuple[str, ...] = ()  # of the lines shown
        self._lines_key = ""
        self._found: dict[int, str] = {}
        self._translations: SubtitleTranslations | None = None
        self._token: CancelToken | None = None
        self._counted = 0

    @property
    def language(self) -> Language:
        return language(self.state.language)

    def _store(self) -> SubtitleTranslations:
        if self._translations is None:
            shell = self.session.shell
            history = shell.play_history.core
            if shell.caps.server:
                # A browser window's play history ends with it.  What was translated stays, on the server.
                from ...core.play_history import PlayHistory

                history = PlayHistory(app_config.history_db_path)
            self._translations = SubtitleTranslations(history)
        return self._translations

    # ── the lines shown ──────────────────────────────────────────────────────

    def lines_changed(self) -> None:
        """Another subtitle shows (or none, while a track's loads): a translation made before is looked up."""
        texts = tuple(line.text for line in self.session._raw_lyrics)
        if texts != self._texts:
            self._texts = texts
            self._lines_key = key_of(texts) if texts else ""
            self.state.words = len(lines.wanted(texts))
            if not self.state.running:
                self.state.report, self.state.failed = "", False  # (of the lines before)
            self._look_again()

    def _look_again(self) -> None:
        self._found = {}
        self.state.found, self.state.made_by = 0, ""
        if self._texts:
            self.session.shell.page.run_task(self._look_up, self._lines_key, self.language.key)

    async def _look_up(self, key: str, wanted: str) -> None:
        try:
            found, made_by = await asyncio.to_thread(lambda: self._store().get(key, wanted))
        except Exception:
            logger.debug("Looking for a translation failed", exc_info=True)
            return
        if found:
            self._show(key, wanted, {**found, **self._found}, made_by)  # (a run may have been quicker)

    def _show(self, key: str, wanted: str, found: dict[int, str], made_by: str) -> None:
        """Take in translated lines, when they are of the subtitle and in the language shown."""
        if key != self._lines_key or wanted != self.language.key:
            return
        self._found = {**self._found, **found}
        self.state.found, self.state.made_by = len(self._found), made_by
        self.session._place_lines()

    def composed(self, shown: Sequence[Line]) -> tuple[Line, ...]:
        return lines.composed(shown, self._found, self.state.view)

    def set_view(self, view: str) -> None:
        self.state.view = view
        app_config.set_ui_value(VIEW, view)
        self.session._place_lines()

    def set_language(self, key: str) -> None:
        self.state.language = key
        app_config.set_ui_value(LANGUAGE, key)
        self._look_again()
        self.session._place_lines()  # (the other language's go)

    async def drop(self) -> None:
        """Forget the translation of the subtitle shown (to make another)."""
        key, wanted = self._lines_key, self.language.key
        await asyncio.to_thread(lambda: self._store().delete(key, wanted))
        if (key, wanted) == (self._lines_key, self.language.key):
            self._look_again()
            self.session._place_lines()

    async def kept(self) -> int:
        """How many translations are saved."""
        return await asyncio.to_thread(lambda: self._store().count())

    async def clear(self) -> None:
        await asyncio.to_thread(lambda: self._store().clear())
        self._look_again()
        self.session._place_lines()

    # ── what a run takes ─────────────────────────────────────────────────────

    def set_whole(self, whole: bool) -> None:
        self.state.whole = whole

    async def _pieces(self) -> list[Piece]:
        """The subtitle shown, and with ``whole`` those of the queue's other tracks, the ones to come first."""
        session = self.session
        track, tracks, index = session.track, session.state.tracks, session.state.index
        found: list[Piece] = []
        if self._texts and track is not None:
            at = asmr_lyrics.begun_at(session._raw_lyrics, session.state.position - session.state.shift)
            piece = Piece(track.name, self._lines_key, self._texts, dict(self._found), max(0, at))
            piece.known.update(await self._known(piece.key))  # (the look-up for the panel may still be on its way)
            found.append(piece)
        for other in (*tracks[index + 1:], *tracks[:index]) if self.state.whole else ():
            if self._token is not None and self._token.cancelled:
                break
            piece = await self._piece_of(other)
            if piece is not None and all(piece.key != known.key for known in found):
                found.append(piece)
        return found

    async def _piece_of(self, track: Track) -> Piece | None:
        try:
            texts = tuple(line.text for line in await self._lines_with(track))
            return Piece(track.name, key_of(texts), texts, await self._known(key_of(texts))) if texts else None
        except Exception:
            logger.debug("Reading the subtitles of %s failed", track.name, exc_info=True)
            return None

    async def _lines_with(self, track: Track) -> Sequence[Line]:
        """The subtitle the player shows when it comes to the track."""
        session = self.session
        own = session._device_subtitles.get(track.key)
        if own is not None:
            return own[1]
        choice = await session._choice(track)
        node = (asmr_tree.find(session._nodes, choice.file_id) if choice.file_id else None) or track.subtitle
        return await session._lines_of(track, node) if node is not None else ()

    async def _known(self, key: str) -> dict[int, str]:
        """The lines of a subtitle translated before."""
        wanted = self.language.key
        return (await asyncio.to_thread(lambda: self._store().get(key, wanted)))[0]

    async def count(self) -> None:
        """Work out what a run would send."""
        self._counted += 1
        turn, state = self._counted, self.state
        state.counting = True
        pieces = [piece for piece in await self._pieces() if piece.wanted]
        if turn == self._counted:
            state.counting = False
            state.subtitles, state.ahead = len(pieces), sum(len(piece.wanted) for piece in pieces)

    def already_there(self) -> bool:
        """The subtitle shown seems to be in the language wanted."""
        return lines.already_in(self._texts, self.language)

    # ── the run ──────────────────────────────────────────────────────────────

    async def start(self) -> None:
        state = self.state
        if state.running:
            return
        model, wanted, token = self.ai.state.model, self.language, CancelToken()
        self._token = token
        state.running, state.stopping, state.report, state.failed = True, False, "", False
        state.name, state.done, state.total = "", 0, 0
        outcome = None
        error = ""
        try:
            service = await self.ai.service()
            pieces = [piece for piece in await self._pieces() if piece.wanted]
            state.total = sum(len(piece.wanted) for piece in pieces)
            outcome = await asyncio.to_thread(self._work, service, model, wanted, pieces, token)
        except ServiceError as raised:
            error = str(raised)
        except Exception:
            logger.warning("Translating failed", exc_info=True)
            error = tr("Something went wrong while translating.", "翻译时出现错误。", "翻訳中に問題が発生しました。")
        if token.reason == "closing":
            return  # the window is gone
        self._token = None
        self._ended(outcome, error, stopped=token.cancelled)

    def _work(self, service: Service, model: str, wanted: Language, pieces: list[Piece], token: CancelToken) -> run.Outcome:
        """The requests, on a worker thread."""
        total = run.Outcome()
        for piece in pieces:

            def tell(found: dict[int, str], piece=piece) -> None:
                piece.known.update(found)
                self._store().save(piece.key, wanted.key, piece.known, model)
                self._on_loop(self._take, piece, wanted.key, model, found)

            self._on_loop(self._begin, piece)
            run.translate_all(service, model, wanted, piece.texts, piece.known, piece.start, token, tell, total)
            if token.cancelled or total.gave_up:
                break
        return total

    def _on_loop(self, function, *args) -> None:
        try:
            self.session.shell.loop.call_soon_threadsafe(function, *args)
        except RuntimeError:
            pass  # the window is closing

    def _begin(self, piece: Piece) -> None:
        self.state.name = piece.name

    def _take(self, piece: Piece, wanted: str, made_by: str, found: dict[int, str]) -> None:
        self.state.done += len(found)
        self._show(piece.key, wanted, found, made_by)

    def _ended(self, outcome: run.Outcome | None, error: str, *, stopped: bool) -> None:
        state = self.state
        state.running = state.stopping = False
        kept = tr("What is translated is kept.", "已译好的部分会保留。", "翻訳済みの行は保存されています。") if state.done else ""
        if stopped:
            state.report = " ".join(filter(None, (tr("Stopped.", "已停止。", "停止しました。"), kept)))
        elif error:
            state.report, state.failed = " ".join(filter(None, (error, kept))), True
        elif outcome is not None and (outcome.gave_up or outcome.missing and not state.done):
            state.report, state.failed = " ".join(filter(None, (tr(
                "The model hands over no translation of these lines; nothing more was sent.",
                "模型没有交回这些台词的译文，其余部分未再发送。",
                "モデルからこれらの行の翻訳が返らないため、残りは送信していません。") + quoted(outcome.said), kept))), True
        elif outcome is not None and outcome.missing:
            state.report = tr(f"Done. {outcome.missing} lines were left as they are.",
                              f"翻译完成，有 {outcome.missing} 行未译，保留原文。",
                              f"完了しました。{outcome.missing} 行は原文のままです。")
        else:
            state.report = tr("The subtitles are translated.", "字幕已翻译完成。", "字幕の翻訳が完了しました。")
        self._tell()

    def _tell(self) -> None:
        """How it ended, for someone who is not looking at the sheet."""
        from ..services.dialogs import dialog_open
        from ..services.notify import notice

        page, state = self.session.shell.page, self.state
        if not dialog_open(page):
            notice(page, "warning" if state.failed else "success", state.report)

    def stop(self) -> None:
        if self._token is not None:
            self.state.stopping = True
            self._token.cancel("stopped")

    def close(self) -> None:
        """The window closes, without waiting for the request at work."""
        if self._token is not None:
            self._token.cancel("closing")
