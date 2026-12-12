"""A window's recents. Browser sessions never load or update the host's query list."""
from __future__ import annotations

import asyncio
from contextlib import nullcontext

from ...config import app_config
from ...core import site as sites
from ...presentation.search.history_entries import (
    read_search_history,
    record_search,
    remember_query,
    without_searches,
    write_search_history,
)
from ...presentation.settings.values import set_search_history_limit


class SearchHistory:
    def __init__(self, state, *, persistent: bool):
        self.state = state
        self.persistent = persistent
        self.limit = app_config.search_history_limit
        self._lock = asyncio.Lock()
        if persistent:
            state.history = read_search_history()

    async def record(self, site: str, *args) -> None:
        async with self._lock:
            with sites.site_scope(site) if site in sites.SITES else nullcontext():
                if self.persistent:
                    self.state.history = await asyncio.to_thread(record_search, *args)
                else:
                    self.state.history = remember_query(self.state.history, self.limit, *args)

    async def remove(self, site: str, entry: dict[str, str] | None) -> None:
        async with self._lock:
            history = without_searches(self.state.history, site, entry)
            if self.persistent:
                await asyncio.to_thread(write_search_history, history)
            self.state.history = history

    async def resize(self, limit: int) -> None:
        async with self._lock:
            limit = max(1, min(100, limit))
            if self.persistent:
                limit = await asyncio.to_thread(set_search_history_limit, limit)
            self.limit = limit
            self.state.history = self.state.history[:limit]
