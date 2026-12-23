"""The audio session's subtitle lines: which file they come from, their timing, and the line spoken.

A track shows the subtitle of its work matched by name.  The listener can take another of the work's
files, move the lines earlier or later (both kept for the track, ``core/asmr/subtitle_choices.py``), or
try a file of the device, which counts until the app closes.
"""
from __future__ import annotations

import asyncio

from ...core.asmr import lyrics as asmr_lyrics
from ...core.asmr import tree as asmr_tree
from ...core.asmr.models import Node, files
from ...core.asmr.playback import Track, subtitle_lines, subtitle_lines_at
from ...core.asmr.subtitle_choices import SubtitleChoice, SubtitleChoices
from ...logging_setup import get_logger

logger = get_logger(__name__)

KEPT = 64  # files whose lines stay in memory


class SubtitleLines:
    def _reset_subtitles(self) -> None:
        """No lines: another track or queue."""
        self._subtitle_load += 1
        self._raw_lyrics = ()
        state = self.state
        state.lyrics, state.lyric, state.near, state.lyrics_state = (), -1, -1, ""
        state.subtitle, state.subtitle_from, state.subtitle_id, state.shift = "", "auto", "", 0

    @property
    def has_subtitle(self) -> bool:
        """There are lines, or some are on their way."""
        track = self.track
        return bool(self.state.subtitle or track and track.subtitle)

    def subtitle_files(self) -> tuple[Node, ...]:
        """The work's subtitle files, in its own order."""
        return tuple(node for node in files(self._nodes) if node.is_subtitle)

    # ── loading ──────────────────────────────────────────────────────────────

    async def _choice(self, track: Track) -> SubtitleChoice:
        choices = self._choices()
        if choices is None:
            return SubtitleChoice()
        try:
            return await asyncio.to_thread(choices.get, track.key)
        except Exception:
            logger.warning("Reading the chosen subtitle failed", exc_info=True)
            return SubtitleChoice()

    def _choices(self) -> SubtitleChoices | None:
        history = getattr(self.shell, "play_history", None)
        return SubtitleChoices(history.core) if history is not None else None

    async def _load_lyrics(self, index: int, track: Track) -> None:
        self._subtitle_load += 1
        load = self._subtitle_load

        def current() -> bool:
            return load == self._subtitle_load and self.state.index == index and self.track is track

        own = self._device_subtitles.get(track.key)
        if own is not None:
            self._show_subtitle(own[1], own[0], "device", "", own[2])
            return
        choice = await self._choice(track)
        node = asmr_tree.find(self._nodes, choice.file_id) if choice.file_id else None
        source = "work" if node is not None else "auto"
        node = node or track.subtitle
        if not current():
            return
        if node is None:
            self.state.lyrics_state = "none"
            return
        try:
            lines = await self._lines_of(track, node)
        except Exception:
            logger.debug("Subtitles did not load", exc_info=True)
            if current():
                self.state.lyrics_state = "failed"  # not kept: playing the track again retries
            return
        if current():
            self._show_subtitle(lines, node.title, source, node.file_id, choice.shift_ms)

    async def _lines_of(self, track: Track, node: Node) -> list:
        from ...core.asmr import file_key, parse_key
        from ...core.playback import video_player

        work_id, _file = parse_key(track.key)
        key = f"{work_id}/{node.file_id}"
        if key in self._lyrics:
            return self._lyrics[key]

        def work():
            from ...core.remote import connection

            # The copy the track itself plays from: on the NAS while one is paired, else here.
            copy = video_player.downloaded_target(file_key(work_id, node.file_id), self.manager)
            remote = connection.active()
            if copy and video_player.is_url(copy) and remote is not None:
                return subtitle_lines_at(remote.client.session, copy, node.ext)
            return subtitle_lines(work_id, node, copy if copy and not video_player.is_url(copy) else "")

        lines = self._lyrics[key] = await asyncio.to_thread(work)
        if len(self._lyrics) > KEPT:
            self._lyrics.pop(next(iter(self._lyrics)))
        return lines

    def _show_subtitle(self, lines, name: str, source: str, file_id: str, shift: int) -> None:
        state = self.state
        self._raw_lyrics = tuple(lines)
        state.subtitle, state.subtitle_from, state.subtitle_id, state.shift = name, source, file_id, shift
        state.lyrics_state = "" if lines else "none"
        self._place_lines()

    def _place_lines(self) -> None:
        state = self.state
        state.lyrics = asmr_lyrics.shifted(self._raw_lyrics, state.shift)
        state.lyric = state.near = -1
        self._show_line(state.position)

    def _show_line(self, position: int) -> None:
        state = self.state
        if not state.lyrics:
            return
        line, near = asmr_lyrics.line_at(state.lyrics, position), asmr_lyrics.begun_at(state.lyrics, position)
        if line != state.lyric:
            state.lyric = line
        if near != state.near:
            state.near = near

    # ── the listener's choice ────────────────────────────────────────────────

    async def _keep_choice(self, track: Track, choice: SubtitleChoice) -> None:
        choices = self._choices()
        if choices is None:
            return
        try:
            async with self._choice_lock:  # quick steps are written in their order
                await asyncio.to_thread(choices.save, track.key, choice)
        except Exception:
            logger.warning("Keeping the chosen subtitle failed", exc_info=True)

    async def choose_subtitle(self, node: Node | None) -> None:
        """Show another of the work's subtitle files with this track (None: the one matched by name)."""
        track, index = self.track, self.state.index
        if track is None:
            return
        self._device_subtitles.pop(track.key, None)
        automatic = node is None or track.subtitle is not None and node.file_id == track.subtitle.file_id
        await self._keep_choice(track, SubtitleChoice("" if automatic else node.file_id))
        if self.track is track:
            self._reset_subtitles()
            await self._load_lyrics(index, track)

    def use_subtitle_file(self, name: str, data: bytes) -> bool:
        """Show a file of the device with this track until the app closes; False when it has no timed lines."""
        track = self.track
        lines = asmr_lyrics.parse_any(asmr_lyrics.decode(data), name.rpartition(".")[2])
        if track is None or not lines:
            return False
        self._subtitle_load += 1  # one still loading must not replace it
        self._device_subtitles[track.key] = (name, lines, 0)
        self._show_subtitle(lines, name, "device", "", 0)
        return True

    async def shift_subtitle(self, shift_ms: int) -> None:
        """Move the lines to ``shift_ms`` later than the file says (below 0: earlier)."""
        track, state = self.track, self.state
        if track is None or not self._raw_lyrics:
            return
        state.shift = shift_ms
        self._place_lines()
        if state.subtitle_from == "device":
            self._device_subtitles[track.key] = (state.subtitle, self._raw_lyrics, shift_ms)
        else:
            await self._keep_choice(track, SubtitleChoice(
                state.subtitle_id if state.subtitle_from == "work" else "", shift_ms))
