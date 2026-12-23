"""Keep a window's device lists separate from account sign-in, sign-out and expiry."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass

import flet as ft

from ...core.bookmarks import BookmarkIndex, Bookmarks
from ...core.search.models import SearchVideo
from ...i18n import tr
from .collection import CollectionStore


@ft.observable
@dataclass
class BookmarkState:
    index: BookmarkIndex | None = None
    selected: str = ""
    writing: bool = False
    error: str = ""


class BookmarkStores:
    """Each browsing site keeps its own selection, filters and pending work."""

    def __init__(self, shell, manager, path: str | None):
        self.shell = shell
        self.manager = manager
        self.path = path
        self._sites: dict[str, BookmarkStore] = {}

    @property
    def current(self) -> BookmarkStore:
        key = self.shell.state.browse_site.key
        if key not in self._sites:
            self._sites[key] = BookmarkStore(self.shell, self.manager, key, self.path)
        return self._sites[key]

    def account_changed(self, site: str) -> None:
        """The works of followed creators were read with the account signed in there before (DLsite Play)."""
        if site in self._sites:
            self._sites[site].creator.clear()  # what is followed and saved is this device's: it stays

    def close(self) -> None:
        for local in self._sites.values():
            local.close()


class BookmarkStore:
    def __init__(self, shell, manager, site: str, path: str | None):
        self.shell = shell
        self.records = Bookmarks(site, path)
        self.persistent = path is not None
        self.state = BookmarkState()
        self.saved = CollectionStore(shell, manager, paged_filter=True)
        self.creator = CollectionStore(shell, manager)
        self._lock = asyncio.Lock()
        self._closed = False

    @property
    def active(self) -> bool:
        site = self.records.site
        return not self._closed and self.shell.state.browse_site.key == site.key and site.enabled()

    async def prepare(self, force: bool = False) -> bool:
        async with self._lock:
            if not self.active:
                return False
            old = self.state.index
            if old is not None and not force:
                return True
            try:
                index = await asyncio.to_thread(self.records.index)
            except Exception:
                self.state.error = tr("Could not read the local lists.", "无法读取本地列表。", "ローカルのリストを読み込めません。")
                return False
            if not self.active:
                return False
            if old and old.videos != index.videos:
                self.saved.clear()
            self._show(index)
            return True

    def _show(self, index: BookmarkIndex) -> None:
        if self.state.selected not in index.creators:
            self.state.selected = index.creators[0] if index.creators else ""
            self.creator.clear()
        self.state.error = ""
        self.state.index = index

    async def change(self, item: SearchVideo | str, wanted: bool) -> bool:
        """Apply the requested state once, including for repeated clicks and Undo."""
        return await self._change(item, wanted) is not None

    async def change_many(self, videos: tuple[SearchVideo, ...], wanted: bool) -> int | None:
        """Return the actual number of changes. None means the action failed or became stale."""
        return await self._change(videos, wanted) if videos else 0

    async def _change(self, item: SearchVideo | str | tuple[SearchVideo, ...], wanted: bool) -> int | None:
        async with self._lock:
            if not self.active:
                return None
            self.state.writing = True
            try:
                if isinstance(item, tuple):
                    count = await asyncio.to_thread(self.records.save_many, item, wanted)
                elif isinstance(item, SearchVideo):
                    count = await asyncio.to_thread(self.records.save, item, wanted)
                else:
                    item = item.strip()
                    await asyncio.to_thread(self.records.follow, item, wanted)
                    count = 1
                if self._closed:
                    return None
                index = await asyncio.to_thread(self.records.index)
                if self._closed:
                    return None
                if isinstance(item, tuple):
                    # A whole page can disappear. Restart pagination under the same filter.
                    if self.state.index is None or self.state.index.videos != index.videos:
                        self.saved.clear(keep_filter=bool(index.videos))
                elif isinstance(item, SearchVideo):
                    self.saved.changed(item.video_id, removed=not wanted)
                elif wanted:
                    self.state.selected = item
                self._show(index)
                return count if self.active else None
            except Exception:
                self.state.error = tr("Could not update the local lists.", "无法更新本地列表。", "ローカルのリストを更新できません。")
                return None
            finally:
                self.state.writing = False

    @property
    def saved_key(self) -> tuple[str, str, str]:
        site = self.records.site
        return (site.key, "bookmarks", site.fixed_rating or self.shell.state.rating)

    async def visit_saved(self) -> None:
        if self.active:
            key = self.saved_key

            async def load(page):
                return await asyncio.to_thread(self.records.saved, page, rating=key[2], query=self.saved.state.query)

            await self.saved.visit(key, load)

    async def visit_creator(self, name: str, loader) -> None:
        if self.active and name and name == self.state.selected:
            async def load(page):
                return await asyncio.to_thread(loader, name, page)

            await self.creator.visit(self.creator_key(name), load)

    def creator_key(self, name: str) -> tuple:
        """The list a followed creator shows: its works are fetched under the rating, so it is part of it."""
        from ...core import asmr, providers
        from ...presentation import preferences

        site = self.records.site
        # ASMR.one and DLsite Play list a followed creator's works under the rating (Hanime1's rating is
        # fixed). ASMR.one's come from the server chosen in Settings, DLsite Play's from the account's purchases.
        source = asmr.custom_server() if site.provider == providers.ASMR else ""
        if site.provider == providers.DLSITE:
            source = self.shell.dlsite_account.state.epoch
        return site.key, "creators", name, preferences.current_rating() if not site.fixed_rating else "", source

    async def refresh_statuses(self) -> None:
        for store in (self.saved, self.creator):
            if store.cards:
                await store.refresh_statuses()

    def close(self) -> None:
        self._closed = True
        self.saved.clear()
        self.creator.clear()
        self.records.close()
