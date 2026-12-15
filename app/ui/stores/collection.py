"""Private pages of videos. Each shell owns its lists, including in Web server mode."""
from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

import flet as ft

from ...core.asmr import AsmrError
from ...core.hanime1 import HanimeError
from ...core.search.models import SearchVideo
from ...core.search.personal import CollectionError, CollectionPage
from ...i18n import tr
from ...presentation.media.cards import card_for
from .video_list import VideoListActions

Loader = Callable[[int], Awaitable[CollectionPage]]


@ft.observable
@dataclass
class CollectionState:
    loading: bool = False
    loaded: bool = False
    error: str = ""
    query: str = ""
    revision: int = 0
    selected: frozenset[str] = field(default_factory=frozenset)
    selecting: bool = False


class CollectionStore(VideoListActions):
    def __init__(self, shell, manager, *, paged_filter: bool = False):
        self.paged_filter = paged_filter
        self.shell = shell
        self.manager = manager
        self.state = CollectionState()
        self._generation = 0
        self._loader: Loader | None = None
        self.key: tuple = ()
        self.videos: dict[str, SearchVideo] = {}
        self.cards = []
        self.items = {}
        self.statuses = {}
        self.creators: tuple[str, ...] = ()
        self.playlists: tuple[tuple[str, str], ...] = ()
        self.next_page: int | None = None
        self._scroll_id = 0
        self._check_boundary = False
        self.stale = False

    @property
    def scroll_key(self) -> str:
        return f"collection:{id(self)}:{self._scroll_id}"

    def clear(self, *, keep_filter: bool = False) -> None:
        self._generation += 1
        if not keep_filter:
            self._loader = None
            self.key = ()
            self.state.query = ""
        self.videos.clear()
        self.cards, self.items, self.statuses = [], {}, {}
        self.creators = self.playlists = ()
        self.next_page = None
        self._check_boundary = False
        self.clear_selection()
        self.state.error = ""
        self.state.loaded = self.state.loading = self.stale = False
        self._scroll_id += 1
        self.state.revision += 1

    async def visit(self, key: tuple, loader: Loader) -> None:
        if self.key != key:
            # Changing a creator/playlist shouldn't make the picker disappear.
            choices = (self.creators, self.playlists) if len(key) == 3 and key[:2] == self.key[:2] else None
            self.clear()
            self.key = key
            if choices:
                self.creators, self.playlists = choices
        self._loader = loader
        if self.stale or not self.state.loaded:
            await self.load()
        else:
            await self.refresh_statuses()

    async def load(self, more: bool = False) -> None:
        page = self.next_page if more else 0
        if self._loader is None or self.state.loading or page is None:
            return
        self._generation += 1
        generation = self._generation
        self.state.loading = True
        self.state.error = ""
        self.stale = False
        overlap = []
        try:
            if more and self._check_boundary and page:
                # Offset pagination shifts when a like or save is removed. Re-read the
                # boundary only on continued scrolling so Back keeps all loaded pages.
                result = await self._loader(page - 1)
                if generation != self._generation:
                    return
                if result.next_page == page:
                    overlap = result.videos
                    result = await self._loader(page)
            else:
                result = await self._loader(page)
        except asyncio.CancelledError:
            if generation == self._generation:
                self.state.loading = False
            raise
        except Exception as exc:
            if generation == self._generation:
                self.state.loading = False
                self.state.error = str(exc) if isinstance(exc, (CollectionError, HanimeError, AsmrError)) else tr(
                    "Can't load this list. Try again.", "列表读取失败，请重试。", "リストを読み込めません。再試行してください。")
            return
        if generation != self._generation:
            return
        self._check_boundary = False
        if not more:
            self.videos.clear()
            self.clear_selection()
            self.statuses.clear()
            self._scroll_id += 1
        before = len(self.videos)
        for video in (*overlap, *result.videos):
            self.videos.setdefault(video.video_id, video)
        # A server can repeat page one in response to an unsupported page parameter.
        repeated = more and bool(result.videos) and len(self.videos) == before
        self.next_page = None if repeated else result.next_page
        filtered_creator = len(self.key) == 3 and self.key[1] == "updates" and self.key[2]
        if result.creators or (not more and not filtered_creator):
            self.creators = result.creators
        if not more or result.playlists:
            self.playlists = result.playlists
        self.state.loaded = True
        self.state.loading = False
        self._rebuild()
        await self.refresh_statuses()

    def filter(self, value: str) -> None:
        if self.state.query == value:
            return
        self.state.query = value
        self._scroll_id += 1
        self.clear_selection()
        if self.paged_filter and self._loader is not None:
            # Invalidate older pages immediately, including when the user clears the field.
            # Only a local database loader supports filtering before pagination.
            self.next_page = None
            self.state.error = ""
            self.videos.clear()
            self.statuses.clear()
            self._queue_query()
        self._rebuild()

    def _queue_query(self) -> None:
        self._generation += 1
        self.state.loading = self.stale = True
        self.shell.page.run_task(self._reload_query, self._generation)

    async def _reload_query(self, generation: int) -> None:
        if self.state.query:
            await asyncio.sleep(0.18)
        if self._generation == generation:
            self.state.loading = False
            await self.load()

    def _rebuild(self) -> None:
        term = "" if self.paged_filter else self.state.query.strip().casefold()
        self.items, self.cards = {}, []
        for video in self.videos.values():
            if term and not any(term in value.casefold() for value in
                                (video.title, video.author_name, video.author_username, *video.tags)):
                continue
            card = card_for(video)
            if card is not None:
                self.items[card.key] = video
                self.cards.append(card)
        self.state.revision += 1

    def changed(self, video_id: str, *, removed: bool) -> None:
        """Do not leave an unliked or unsaved item selectable when returning from details."""
        if self.state.loading:
            if self.paged_filter and not self.videos:
                # A save or Undo can finish during the debounce or the first database read.
                # Keep the current filter alive even if the mounted list is never revisited.
                self._queue_query()
                return
            # The outstanding page may still contain the removed video.
            self.stale = True
            self._generation += 1
            self.state.loading = False
        if not removed:
            self.stale = True
            return
        if self.videos.pop(video_id, None):
            self._check_boundary = self.next_page is not None
            self.statuses.pop(video_id, None)
            self._rebuild()
            self.state.selected &= frozenset(self.items)
            self.state.selecting = bool(self.state.selected)


class HanimeFeeds:
    """A saved video, a playlist and a subscription feed keep independent views."""

    def __init__(self, shell, manager):
        self._stores = {tab: CollectionStore(shell, manager) for tab in ("updates", "saves", "playlists")}

    def __getitem__(self, tab: str) -> CollectionStore:
        return self._stores[tab]

    def clear(self) -> None:
        for store in self._stores.values():
            store.clear()

    async def refresh_statuses(self) -> None:
        for store in self._stores.values():
            if store.cards:
                await store.refresh_statuses()

    def follow_changed(self, author: str, following: bool) -> None:
        updates = self["updates"]
        if not following and updates.key[2:] == (author,):
            updates.clear()
        else:
            updates.stale = True
