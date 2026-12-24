"""The audio session follows the player: position, spoken line, play history and resume points."""
from __future__ import annotations

import asyncio
import time

from ...core.asmr import lyrics as asmr_lyrics

POLL_SECONDS = 0.5
SAVE_EVERY = 10  # polls between progress checkpoints


class Following:
    def _set_position(self, position: int) -> None:
        state = self.state
        state.position = position = max(0, position)  # media_kit reports a hair below 0 after a seek
        self._sampled = (position, time.monotonic()) if state.playing else None
        self._show_line(position)

    async def _until_poll(self, session: int) -> None:
        """Sleep to the next poll, changing the line on time when that falls between two polls."""
        end = time.monotonic() + POLL_SECONDS
        reached = 0  # a timer may go off early (Windows' clock moves on every 15 ms): the same line is not due again
        while (left := end - time.monotonic()) > 0:
            sampled, pace = self._sampled, 1000 * self.state.rate  # ms of the track a second
            change = -1
            if sampled is not None and self.state.lyrics:
                position = max(reached, sampled[0] + int((time.monotonic() - sampled[1]) * pace))
                change = asmr_lyrics.next_change(self.state.lyrics, position)
            if change < 0 or (change - position) / pace >= left:
                await asyncio.sleep(left)
                return
            await asyncio.sleep((change - position) / pace)
            if session != self._session:
                return
            reached = 0
            if self._sampled is sampled and not self._starting:
                reached = change
                self._show_line(change)  # (of the lines there now: a translation may have come)

    async def _follow(self, session: int) -> None:
        from ..components.initial_seek import milliseconds

        polls = 0
        while session == self._session:
            await self._until_poll(session)
            self._sync_volume()
            video = self.ref.current
            if session != self._session or video is None:
                continue
            index = self.state.index  # a sample taken across a track change belongs to neither
            try:
                position = milliseconds(await video.get_current_position())
                duration = milliseconds(await video.get_duration())
                playing = bool(await video.is_playing())
            except Exception:
                continue
            if session != self._session:
                return
            state = self.state
            if state.index != index or self._starting:
                continue  # across a track change, or the opening track before the start jump
            if playing != state.playing:
                state.playing = playing
                self._sampled = None
            history = getattr(self.shell, "play_history", None)
            if history is not None and state.work_key:
                if playing and self._history_meta is not None:  # counted once a track really plays
                    meta, self._history_meta = self._history_meta, None
                    history.started(state.work_key, **meta)
                track = self.track
                if track is not None and duration:
                    history.progress(state.work_key, position, duration, playing=playing,
                                     part=(track.key, track.name, self.place, len(state.tracks)))
            if playing and self._to_mark:  # an unmarked work becomes "Listening" once it plays
                (work_id, epoch), self._to_mark = self._to_mark, None
                account = getattr(self.shell, "asmr_account", None)
                if account is not None and account.signed_in:
                    self.shell.page.run_task(account.played, work_id, epoch)
            if duration and duration != state.duration:
                state.duration = duration
            pending = self._pending_seek
            if pending is not None and pending[0] != state.index:
                self._pending_seek = pending = None  # left over from another track
            if pending is not None and duration > 0:
                # Tracks of the same length send no duration change: the poll has the length too.
                self._duration_for = state.index
                await self._apply_pending_seek()
            elif pending is None:
                self._set_position(position)
            polls += 1
            if polls % SAVE_EVERY == 0 and playing:
                self._remember()

    def _remember(self) -> None:
        track = self.track
        state = self.state
        if track is not None and state.duration and state.position:
            self.shell.progress.remember(track.key, state.position, state.duration)
