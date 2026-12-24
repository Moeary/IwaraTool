"""The order the audio queue plays in: the work's own, or shuffled, with the track that plays first.

``state.tracks`` and ``state.sources`` are always in the order they play, and the player has them so too: it
goes on by itself, also with the screen off.  Another order therefore moves the entries in the player.  The
packaged clients do that while the track goes on (``PlayerVideo.arrange``); Flet's stock player has no such
thing, so the queue is opened anew there at the same moment.
"""
from __future__ import annotations

import random

from ...logging_setup import get_logger

logger = get_logger(__name__)

ORDERS = ("off", "all", "one", "shuffle")  # once in order, the queue again, one track again, at random


class PlayOrder:
    @property
    def order(self) -> str:
        """How the queue goes on, one of ``ORDERS``."""
        return "shuffle" if self.state.shuffle else self.state.loop

    @property
    def place(self) -> int:
        """Where the track is in the work's own order, whatever order the queue plays in."""
        track = self.track
        return self._places.get(track.key, self.state.index) if track is not None else 0

    def neighbour(self, offset: int) -> int:
        """The track before or after this one; -1 past the queue's ends, which one that repeats does not have."""
        count, index = len(self.state.tracks), self.state.index + offset
        if self.state.loop == "all" and count > 1:
            return index % count
        return index if 0 <= index < count else -1

    async def set_order(self, order: str) -> None:
        """A shuffled queue plays every track once, and then again: it is a queue that repeats."""
        shuffle = order == "shuffle"
        self.set_loop("all" if shuffle else order)
        if shuffle != self.state.shuffle:
            self.state.shuffle = shuffle
            await self._arrange()

    def _queue_ready(self, tracks, sources, index: int) -> None:
        """The queue, prepared: ``tracks`` in the work's own order, the one at ``index`` to begin with."""
        state = self.state
        state.tracks, state.sources = tuple(tracks), tuple(sources)
        state.index = state.start_index = index
        self._places = {track.key: at for at, track in enumerate(tracks)}
        if state.shuffle:
            self._take(self._wanted_order())

    def _wanted_order(self) -> list[int]:
        """The queue as it should play: the present places of its tracks."""
        tracks, index = self.state.tracks, self.state.index
        if not self.state.shuffle:
            return sorted(range(len(tracks)), key=lambda at: self._places.get(tracks[at].key, at))
        others = [at for at in range(len(tracks)) if at != index]
        shuffled = others[:]
        while shuffled == others and len(others) > 1:  # (a short queue would often come out as it was)
            random.shuffle(shuffled)
        return [index, *shuffled]

    def _take(self, order: list[int]) -> None:
        """Take the queue in this order, with everything that names a track by its place."""
        state = self.state
        index = order.index(state.index)
        if self._duration_for == state.index:
            self._duration_for = index
        if self._pending_seek is not None:
            self._pending_seek = (index, self._pending_seek[1]) if self._pending_seek[0] == state.index else None
        if self._jump_target >= 0:
            self._jump_target = order.index(self._jump_target)
        state.tracks = tuple(state.tracks[at] for at in order)
        state.sources = tuple(state.sources[at] for at in order)
        state.index = state.start_index = index

    async def _arrange(self, *, again: bool = False) -> None:
        """Bring the queue into the order wanted.  ``again``: only where the sound goes on meanwhile."""
        state, video, session = self.state, self.ref.current, self._session
        if state.loading or not state.sources or self._arranging:
            return  # one being prepared takes its order when it is ready; one being arranged looks again below
        order, shuffle = self._wanted_order(), state.shuffle
        if order == sorted(order):
            return
        place = -1
        if video is not None and self._loaded == state.serial and not self._starting:
            self._arranging = True
            try:
                place = await video.arrange(order)
            except Exception:
                logger.debug("This player cannot change the order of its queue", exc_info=True)
            self._arranging = False
            if session != self._session:
                return
        if place >= 0:
            self._take(order)
            if place != state.index:
                await self.track_changed(place)  # it went on to the next track meanwhile
        elif not again:
            await self._open_anew(order)
        if shuffle != state.shuffle and session == self._session:
            await self._arrange()  # changed back while the player was at it

    async def _open_anew(self, order: list[int]) -> None:
        """Another player with the queue in this order, at the moment this one is at."""
        state, track = self.state, self.track
        self._remember()
        began = self._loaded == state.serial and self._duration_for == state.index
        if began:  # (else it starts as it was going to)
            self._autoplay, self._moment = state.playing, (track.key, state.position)
        self.ref.current = None
        self._take(order)
        self._duration_for = self._jump_target = -1
        self._starting = state.index != 0
        state.serial += 1
        await self._prepare_track(state.index)

    async def _shuffle_again(self) -> None:
        """The shuffled queue began again: the tracks after this one come in another order this time."""
        await self._arrange(again=True)
