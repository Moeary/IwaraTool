"""Translating the subtitles that play: the run, what is translated so far, and which of the texts show.

``core/translation`` asks Claude with the listener's own key (``claude_key.py``).  A run goes on when the track or the
page changes.  Every answer is written down at once: a stop or an error loses nothing that was paid for.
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
from ...core.translation import Language, Model, TranslationError, claude, language, lines, model, run
from ...core.translation.store import SubtitleTranslations, key_of
from ...i18n import tr
from ...logging_setup import get_logger
from .claude_key import ClaudeKey

logger = get_logger(__name__)

VIEW, LANGUAGE, MODEL = "translation_view", "translation_language", "translation_model"  # remembered choices


@ft.observable
@dataclass
class TranslationState:
    view: str = lines.TRANSLATED
    language: str = ""  # "": the interface's
    model: str = ""
    # of the subtitle shown
    words: int = 0  # lines with words in them
    found: int = 0  # translated ones
    made_by: str = ""  # the model
    # what a run would take
    whole: bool = False  # every track of the queue, not only the one that plays
    counting: bool = False
    ahead: int = 0  # lines
    subtitles: int = 0
    dollars_ahead: float = 0.0
    # the run
    running: bool = False
    stopping: bool = False
    name: str = ""  # the track whose lines it is at
    done: int = 0
    total: int = 0
    dollars: float = 0.0  # so far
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
        self.key = ClaudeKey(session.shell)
        view = str(app_config.get_ui_value(VIEW, "") or "")
        self.state = TranslationState(view=view if view in lines.VIEWS else lines.TRANSLATED,
                                      language=str(app_config.get_ui_value(LANGUAGE, "") or ""),
                                      model=str(app_config.get_ui_value(MODEL, "") or ""))
        self._texts: tuple[str, ...] = ()  # of the lines shown
        self._lines_key = ""
        self._found: dict[int, str] = {}
        self._translations: SubtitleTranslations | None = None
        self._token: CancelToken | None = None
        self._counted = 0

    @property
    def language(self) -> Language:
        return language(self.state.language)

    @property
    def model(self) -> Model:
        return model(self.state.model)

    def _store(self) -> SubtitleTranslations:
        if self._translations is None:
            shell = self.session.shell
            history = shell.play_history.core
            if shell.caps.server:
                # A browser window's play history ends with it.  What was paid for stays, on the server.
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

    def set_model(self, key: str) -> None:
        self.state.model = key
        app_config.set_ui_value(MODEL, key)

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
            piece = await self._piece_of(other)
            if piece is not None and all(piece.key != known.key for known in found):
                found.append(piece)
        return found

    async def _piece_of(self, track: Track) -> Piece | None:
        session = self.session
        choice = await session._choice(track)
        node = (asmr_tree.find(session._nodes, choice.file_id) if choice.file_id else None) or track.subtitle
        if node is None:
            return None
        try:
            texts = tuple(line.text for line in await session._lines_of(track, node))
            return Piece(track.name, key_of(texts), texts, await self._known(key_of(texts))) if texts else None
        except Exception:
            logger.debug("Reading %s failed", node.title, exc_info=True)
            return None

    async def _known(self, key: str) -> dict[int, str]:
        """The lines of a subtitle translated before."""
        wanted = self.language.key
        return (await asyncio.to_thread(lambda: self._store().get(key, wanted)))[0]

    async def count(self) -> None:
        """Work out what a run would send, and about what it would cost."""
        self._counted += 1
        turn, state = self._counted, self.state
        state.counting = True
        pieces = [piece for piece in await self._pieces() if piece.wanted]
        if turn == self._counted:
            state.counting = False
            state.subtitles, state.ahead = len(pieces), sum(len(piece.wanted) for piece in pieces)
            state.dollars_ahead = sum(lines.estimate(piece.texts, piece.wanted, self.model) for piece in pieces)

    def already_there(self) -> bool:
        """The subtitle shown seems to be in the language wanted."""
        return lines.already_in(self._texts, self.language)

    # ── the run ──────────────────────────────────────────────────────────────

    async def start(self) -> None:
        state = self.state
        if state.running:
            return
        chosen, wanted, token = self.model, self.language, CancelToken()
        self._token = token
        state.running, state.stopping, state.report, state.failed = True, False, "", False
        state.name, state.done, state.total, state.dollars = "", 0, 0, 0.0
        outcome = None
        error = ""
        try:
            key = await self.key.value()
            pieces = [piece for piece in await self._pieces() if piece.wanted]
            state.total = sum(len(piece.wanted) for piece in pieces)
            outcome = await asyncio.to_thread(self._work, key, chosen, wanted, pieces, token)
        except TranslationError as raised:
            error = str(raised)
            if raised.kind == claude.KEY:
                await self.key.forget(error)
        except Exception:
            logger.warning("Translating failed", exc_info=True)
            error = tr("Something went wrong while translating.", "翻译时出现错误。", "翻訳中に問題が発生しました。")
        if token.reason == "closing":
            return  # the window is gone
        self._token = None
        self._ended(outcome, error, stopped=token.cancelled)

    def _work(self, key: str, chosen: Model, wanted: Language, pieces: list[Piece], token: CancelToken) -> run.Outcome:
        """The requests, on a worker thread."""
        total = run.Outcome()
        with claude.connected(key) as client:
            for piece in pieces:
                before = total.usage.dollars

                def tell(found: dict[int, str], usage: claude.Usage, piece=piece, before=before) -> None:
                    if found:
                        piece.known.update(found)
                        self._store().save(piece.key, wanted.key, piece.known, chosen.id)
                    self._on_loop(self._take, piece, wanted.key, chosen.id, found, before + usage.dollars)

                self._on_loop(self._begin, piece)
                part = run.translate_all(client, chosen, wanted, piece.texts, piece.known, piece.start, token, tell)
                total.missing += part.missing
                total.declined += part.declined
                total.usage.dollars += part.usage.dollars
                total.gave_up = part.gave_up
                if token.cancelled or part.gave_up:
                    break
        return total

    def _on_loop(self, function, *args) -> None:
        try:
            self.session.shell.loop.call_soon_threadsafe(function, *args)
        except RuntimeError:
            pass  # the window is closing

    def _begin(self, piece: Piece) -> None:
        self.state.name = piece.name

    def _take(self, piece: Piece, wanted: str, made_by: str, found: dict[int, str], dollars: float) -> None:
        self.state.done += len(found)
        self.state.dollars = dollars
        if found:
            self._show(piece.key, wanted, found, made_by)

    def _ended(self, outcome: run.Outcome | None, error: str, *, stopped: bool) -> None:
        state = self.state
        state.running = state.stopping = False
        kept = tr("What is translated is kept.", "已译好的部分会保留。", "翻訳済みの行は保存されています。") if state.done else ""
        if stopped:
            state.report = " ".join(filter(None, (tr("Stopped.", "已停止。", "停止しました。"), kept)))
        elif error:
            state.report, state.failed = " ".join(filter(None, (error, kept))), True
        elif outcome is not None and outcome.gave_up:
            state.report, state.failed = " ".join(filter(None, (tr(
                "Claude declined to translate these lines, so the rest was not sent.", "Claude 拒绝翻译这些内容，其余部分未再发送。",
                "Claude がこれらの行の翻訳を断ったため、残りは送信していません。"), kept))), True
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
        """The window closes: the request at work ends with its next piece of answer."""
        if self._token is not None:
            self._token.cancel("closing")
