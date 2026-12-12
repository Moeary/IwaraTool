"""A window's per-site searches, stored on the device or in this browser session."""
from __future__ import annotations

import asyncio

from ...config import app_config
from ...core import providers
from ...presentation.search.history_entries import query_key
from ...presentation.search.presets import (
    SearchPreset,
    clean_name,
    decode_presets,
    encode_presets,
    name_issue,
    savable_entry,
)


def _key(site: str) -> str:
    if site not in providers.BROWSE_SITES:
        raise ValueError("Unknown search site")
    return f"saved_searches_v1_{site}"


class SearchPresets:
    def __init__(self, *, persistent: bool):
        self.persistent = persistent
        self._items: dict[str, tuple[SearchPreset, ...]] = {}
        self._lock = asyncio.Lock()

    def items(self, site: str) -> tuple[SearchPreset, ...]:
        if site not in self._items:
            raw = app_config.get_ui_value(_key(site), "[]") if self.persistent else []
            self._items[site] = decode_presets(site, raw)
        return self._items[site]

    async def save(self, site: str, name: str, entry: dict[str, str], *, previous: SearchPreset | None = None) -> None:
        """Create, rename or explicitly replace a single search without evicting others."""
        async with self._lock:
            items = self.items(site)
            clean = savable_entry(site, entry)
            if clean is None or name_issue(name, items, previous):
                raise ValueError("Invalid search or duplicate name")
            if any(item != previous and query_key(item.entry) == query_key(clean) for item in items):
                raise ValueError("Search already saved")
            updated = SearchPreset(clean_name(name), clean)
            if previous is None:
                pending = (updated, *items)
            else:
                index = items.index(previous)
                pending = (*items[:index], updated, *items[index + 1:])
            await self._write(site, pending)

    async def remove(self, site: str, item: SearchPreset) -> None:
        async with self._lock:
            items = self.items(site)
            if item in items:
                await self._write(site, tuple(other for other in items if other != item))

    async def _write(self, site: str, items: tuple[SearchPreset, ...]) -> None:
        if self.persistent:
            await asyncio.to_thread(app_config.set_ui_value, _key(site), encode_presets(items))
        self._items[site] = items
