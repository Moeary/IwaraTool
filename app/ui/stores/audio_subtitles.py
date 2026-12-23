"""The audio session's subtitle lines: which file they come from and which line is spoken."""
from __future__ import annotations

import asyncio

from ...core.asmr import lyrics as asmr_lyrics
from ...core.asmr.playback import Track, subtitle_lines, subtitle_lines_at
from ...logging_setup import get_logger

logger = get_logger(__name__)


class SubtitleLines:
    async def _load_lyrics(self, index: int, track: Track) -> None:
        from ...core.asmr import parse_key
        from ...core.playback import video_player

        node = track.subtitle
        work_id, _file = parse_key(track.key)
        key = f"{work_id}/{node.file_id}"
        lines = self._lyrics.get(key)
        if lines is None:
            def work():
                from ...core.remote import connection

                # The copy the track itself plays from: on the NAS while one is paired, else here.
                copy = video_player.downloaded_target(f"asmr-{work_id}-{node.file_id}", self.manager)
                remote = connection.active()
                if copy and video_player.is_url(copy) and remote is not None:
                    return subtitle_lines_at(remote.client.session, copy, node.ext)
                return subtitle_lines(work_id, node, copy if copy and not video_player.is_url(copy) else "")

            try:
                lines = await asyncio.to_thread(work)
            except Exception:
                logger.debug("Subtitles did not load", exc_info=True)
                if self.state.index == index and self.track is track:
                    self.state.lyrics_state = "failed"  # not kept: playing the track again retries
                return
            self._lyrics[key] = lines
            if len(self._lyrics) > 64:
                self._lyrics.pop(next(iter(self._lyrics)))
        if self.state.index == index and self.track is track:
            self.state.lyrics_state = "" if lines else "none"
            self.state.lyrics = tuple(lines)
            self._show_line(self.state.position)

    def _show_line(self, position: int) -> None:
        state = self.state
        if not state.lyrics:
            return
        line, near = asmr_lyrics.line_at(state.lyrics, position), asmr_lyrics.begun_at(state.lyrics, position)
        if line != state.lyric:
            state.lyric = line
        if near != state.near:
            state.near = near
