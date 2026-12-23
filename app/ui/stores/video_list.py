"""Selection and download marks shared by search, home and account video grids."""
from __future__ import annotations

import asyncio
from typing import Any

from ...core import works
from ...core.remote.client import RemoteError
from ...logging_setup import get_logger
from ...presentation.media.cards import CardView
from ...presentation.search.download_status import query_download_statuses, statuses_from_states

logger = get_logger(__name__)


def _downloads(key: str) -> bool:
    site = works.site_of(key)
    return site is None or site.downloads  # nothing of DLsite Play is ever here or on the NAS: not asked


async def refresh_marks(shell, manager, grids) -> None:
    """Read a page of shelves in one batch, even if the same post occurs in several."""
    pending = []
    ticket = object()
    for grid in grids:
        ids = [card.history_id for card in grid.cards if card.history_id and _downloads(card.history_id)]
        grid._mark_request = ticket
        if ids:
            pending.append((grid, grid.cards, grid._generation, ids))
        elif grid.statuses:
            grid.statuses.clear()
            grid.state.revision += 1
    if not pending:
        return
    ids = list(dict.fromkeys(key for _, _, _, keys in pending for key in keys))
    downloads = getattr(shell, "downloads", None)
    backend = downloads.manager if downloads is not None else manager
    try:
        if getattr(backend, "remote", False):
            # Connected to a NAS: what it downloaded, never this device's own records.
            states = await asyncio.to_thread(backend.download_states, ids)
            statuses = statuses_from_states(states, ids)
        else:
            statuses = await asyncio.to_thread(query_download_statuses, manager.history, ids)
    except RemoteError as exc:
        logger.info("The NAS did not say what it downloaded: %s", exc)
        statuses = {}
    except Exception:
        logger.exception("Could not read download states for video cards")
        statuses = {}
    if downloads is not None and backend is not downloads.manager:
        return
    for grid, cards, generation, keys in pending:
        if grid._mark_request is not ticket or grid.cards is not cards or grid._generation != generation:
            continue
        found = {key: statuses[key] for key in keys if key in statuses}
        if found != grid.statuses:
            grid.statuses = found
            grid.state.revision += 1


class VideoListActions:
    async def refresh_statuses(self) -> None:
        await refresh_marks(self.shell, self.manager, (self,))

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
