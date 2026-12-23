"""The audio session starts somewhere in a work: at a bookmark, or where the last session stopped."""
from __future__ import annotations

import asyncio
import time

from ...core import dlsite, works
from ...core.asmr import tree as asmr_tree
from ...core.asmr.playback import queue
from ...i18n import tr
from ...logging_setup import get_logger

logger = get_logger(__name__)

RESTORE_DAYS = 14  # an older queue is not put back at start-up


class Resuming:
    async def play_from(self, work, nodes, track_key: str, position_ms: int) -> None:
        """A work from a moment in one of its tracks (a time bookmark), in the very file marked."""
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
                          if node.is_audio and node.key(work.work_id) == track_key), None)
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
        from .play_history import recorded

        history = getattr(self.shell, "play_history", None)
        # The history may be off, or keep no plays of a site.
        sites = [site for site in works.SITES if site.enabled() and recorded(site.key)]
        if history is None or not app_config.audio_restore_queue or not sites:
            return
        token = self.requests
        try:
            entries = [entry for site in sites for entry in await history.recent(site=site.key, limit=1)]
        except Exception:
            return
        last = max(entries, key=lambda entry: entry.last_played, default=None)
        if (last is None or not last.resumable or not last.part_key
                or time.time() - last.last_played > RESTORE_DAYS * 86400):
            return
        site = works.site_of(last.key)
        if site is None:
            return
        work_id, _file = site.parse(last.key)
        try:
            if site.key == dlsite.SOURCE and not await self.shell.dlsite_account.ready():
                return  # nothing plays without the account
            work, nodes = await asyncio.gather(asyncio.to_thread(site.work, work_id),
                                               asyncio.to_thread(site.tracks, work_id))
        except Exception:
            logger.info("The last audio queue could not be put back", exc_info=True)
            return
        if self.requests != token or self.active or getattr(self.shell, "_closed", False):
            return  # something was played while it loaded
        if work.adult and getattr(self.shell.state, "rating", "") == "general":
            return
        await self.play(work, nodes, None, at=last.part_key, quiet=True)
