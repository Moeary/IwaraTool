"""Resolve Oreno3D cards to Iwara videos within the originating search only."""
from __future__ import annotations

import asyncio
from typing import Any

from ...core.cancellation import CancelToken
from ...core.search.limits import configured_resolution_concurrency
from ...core.search.resolution import OrenoLinkResolver, apply_oreno_link
from ...logging_setup import get_logger
from ...presentation.media.cards import card_for
from ...presentation.search import options

logger = get_logger(__name__)


class OrenoLinks:
    async def _resolve_oreno(self, videos: list, generation: int, token: CancelToken) -> None:
        candidates = [v for v in videos if v.source_kind == "oreno3d" and not v.iwara_url and not v.download_video_id]
        if not candidates:
            return
        loop = asyncio.get_running_loop()

        def on_item(event: dict[str, Any]) -> None:
            loop.call_soon_threadsafe(self._on_link, event, generation)

        def on_progress(done: int, total: int) -> None:
            loop.call_soon_threadsafe(self._on_resolve_progress, done, total, generation)

        resolver = OrenoLinkResolver(
            self.manager,
            generation,
            candidates,
            concurrency=configured_resolution_concurrency(),
            hydrate_metadata=True,
            on_item=on_item,
            on_progress=on_progress,
            should_stop=lambda: token.cancelled,
        )
        try:
            await asyncio.to_thread(resolver.run)
        except Exception:
            logger.exception("Resolving Oreno3D results failed")
        if generation == self._generation:
            self.state.status = self.found_text()
            await self.refresh_statuses()

    async def resolve_one(self, video) -> tuple[str, str] | None:
        """Find one Oreno3D result on Iwara now (a click when results resolve on demand).

        Return (history_id, error), or None when the originating query is no longer active.
        """
        token = self._token
        events: list[dict[str, Any]] = []
        resolver = OrenoLinkResolver(self.manager, self._generation, [video], concurrency=1, hydrate_metadata=True,
                                     on_item=events.append, should_stop=lambda: token.cancelled)
        try:
            result = await asyncio.to_thread(resolver.run)
        except Exception as exc:
            if token.cancelled:
                return None
            logger.exception("Resolving an Oreno3D result failed")
            return "", str(exc)
        if token.cancelled:
            return None
        for event in events:
            link = event.get("link")
            if isinstance(link, dict):
                apply_oreno_link(video, link)
        self._rebuild_cards()
        self.state.revision += 1
        card = card_for(video)
        history_id = card.history_id if card is not None else ""
        errors = result.get("errors") or []
        return history_id, "" if history_id else (str(errors[0]) if errors else "")

    def _on_resolve_progress(self, done: int, total: int, generation: int) -> None:
        if generation == self._generation and total and done < total:
            self.state.status = options.resolving_ids_text(done, total)

    def _on_link(self, event: dict[str, Any], generation: int) -> None:
        if generation != self._generation:
            return
        # Looked up among all results, not the visible cards: an Oreno3D result whose stats are not known yet
        # is hidden by a post filter (minimum likes …) until this link brings them.
        video_id = str(event.get("video_id") or "")
        video = next((v for v in self.results.videos if v.video_id == video_id), None) if video_id else None
        link = event.get("link")
        if video is None or not isinstance(link, dict) or not apply_oreno_link(video, link):
            return
        self._schedule_bump()

    def _schedule_bump(self) -> None:
        """Many links land at once: rebuild the cards at most every 200 ms."""
        generation = self._generation
        if self._bump_generation == generation:
            return
        self._bump_generation = generation

        async def bump() -> None:
            await asyncio.sleep(0.2)
            if generation != self._generation:
                return
            self._bump_generation = None
            self._rebuild_cards()
            if self.post_filter_applies() and not self.state.loading:
                self.state.status = self.found_text()
            self.state.revision += 1

        self.shell.page.run_task(bump)
