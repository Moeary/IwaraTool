"""The audio session starts somewhere in a work: at a bookmark, or where the last session stopped."""
from __future__ import annotations

import asyncio
import time

from ...core.asmr import tree as asmr_tree
from ...core.asmr.playback import queue
from ...i18n import tr
from ...logging_setup import get_logger

logger = get_logger(__name__)

RESTORE_DAYS = 14  # an older queue is not put back at start-up


class Resuming:
    async def play_from(self, work, nodes, track_key: str, position_ms: int) -> None:
        """A work from a moment in one of its tracks (a time bookmark), in the very file marked."""
        from ...core.asmr import file_key

        track = self.track
        here = self.state.work_key == work.key
        if here and self.ref.current is not None and not self.state.loading:
            if track is not None and track.key == track_key and self._duration_for == self.state.index:
                self.claim()  # a work still loading to play must not take over
                await self.seek_to(position_ms)
                if not self.state.playing:
                    await self.toggle()
                return
            index = next((i for i, item in enumerate(self.state.tracks) if item.key == track_key), -1)
            if index >= 0:
                self.claim()
                await self.jump(index, position_ms)
                return
        start = None
        if all(item.key != track_key for item in queue(work.work_id, nodes)[0]):
            # Another version of the track than the work's own queue takes: with its folder, as if picked by hand.
            start = next((node for node in asmr_tree.files(nodes)
                          if node.is_audio and file_key(work.work_id, node.file_id) == track_key), None)
            if start is None:
                from ..services.notify import notice

                notice(self.shell.page, "warning", tr("That track is no longer in the work", "作品里已没有这条音轨",
                                                      "このトラックは作品にもうありません"))
                return
        await self.play(work, nodes, start, at=track_key, offline=here and self._offline, moment=position_ms)

    async def restore(self) -> None:
        """Start-up: the work last left part-way (within ``RESTORE_DAYS``) waits in the bar, paused at
        its track, as Settings → History and privacy allows. Anything played meanwhile wins."""
        from ...config import app_config
        from ...core import asmr
        from ...core.asmr import client

        history = getattr(self.shell, "play_history", None)
        from .play_history import recorded

        if (history is None or not app_config.audio_restore_queue or not asmr.enabled()
                or not recorded(asmr.SOURCE)):  # the history is off (or keeps no ASMR.one plays)
            return
        token = self.requests
        try:
            entries = await history.recent(site=asmr.SOURCE, limit=1)
        except Exception:
            return
        last = entries[0] if entries else None
        if (last is None or not last.resumable or not last.part_key
                or time.time() - last.last_played > RESTORE_DAYS * 86400):
            return
        work_id, _file = asmr.parse_key(last.key)
        if not work_id:
            return
        try:
            work, nodes = await asyncio.gather(asyncio.to_thread(client.work, work_id),
                                               asyncio.to_thread(client.tracks, work_id))
        except Exception:
            logger.info("The last audio queue could not be put back", exc_info=True)
            return
        if self.requests != token or self.active or getattr(self.shell, "_closed", False):
            return  # something was played while it loaded
        if work.adult and getattr(self.shell.state, "rating", "") == "general":
            return
        await self.play(work, nodes, None, at=last.part_key, quiet=True)
