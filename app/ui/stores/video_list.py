"""Selection and download marks shared by search, home and account video grids."""
from __future__ import annotations

import asyncio
from typing import Any

from ...core.remote.client import RemoteError
from ...logging_setup import get_logger
from ...presentation.media.cards import CardView
from ...presentation.search.download_status import query_download_statuses, statuses_from_states

logger = get_logger(__name__)


class VideoListActions:
    async def refresh_statuses(self) -> None:
        ids = [card.history_id for card in self.cards if card.history_id]
        if not ids:
            return
        generation = self._generation
        downloads = getattr(self.shell, "downloads", None)
        backend = downloads.manager if downloads is not None else self.manager
        try:
            if getattr(backend, "remote", False):
                # Connected to a NAS: what it downloaded, never this device's own records.
                states = await asyncio.to_thread(backend.download_states, ids)
                statuses = statuses_from_states(states, ids)
            else:
                statuses = await asyncio.to_thread(query_download_statuses, self.manager.history, ids)
        except RemoteError as exc:
            logger.info("The NAS did not say what it downloaded: %s", exc)
            statuses = {}
        except Exception:
            logger.exception("Could not read download states for video cards")
            return
        if downloads is not None and backend is not downloads.manager:
            return  # The user disconnected or switched NAS while the request was in flight.
        if generation == self._generation and statuses != self.statuses:
            self.statuses = statuses
            self.state.revision += 1

    def toggle(self, card: CardView) -> None:
        if not card.selectable:
            return
        selected = set(self.state.selected)
        selected.symmetric_difference_update({card.key})
        self.state.selected = frozenset(selected)
        self.state.selecting = bool(selected)

    def select_all(self) -> None:
        self.state.selected = frozenset(card.key for card in self.cards if card.selectable)
        self.state.selecting = bool(self.state.selected)

    def clear_selection(self) -> None:
        self.state.selected = frozenset()
        self.state.selecting = False

    def selected_values(self) -> list[dict[str, Any]]:
        values = []
        for card in self.cards:
            if card.key in self.state.selected:
                kind = "playlist" if card.kind == "playlist" else "video"
                values.append({"kind": kind, "key": card.key, "data": self.items[card.key]})
        return values
