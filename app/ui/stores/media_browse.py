"""A paged list of media server items for one grid (a shelf in full, a library, a folder…).

The page hands it a blocking loader ``(start, limit) -> ItemsPage``; it loads the first page,
then the next one as the grid nears its end. A sign-in change, or another loader (a new sort or
filter), drops a page still on its way.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

import flet as ft

from ...core import mediaserver
from ...core.mediaserver import browse
from ...core.mediaserver.models import Item, ItemsPage
from ...core.search.models import SearchVideo
from ...i18n import tr
from ...logging_setup import get_logger
from ...presentation.media.cards import CardView, video_card

logger = get_logger(__name__)

Loader = Callable[[int, int], ItemsPage]


@ft.observable
@dataclass
class ListState:
    cards: list[CardView] = field(default_factory=list)
    loading: bool = False  # the first page
    more: bool = False  # a next page is on its way
    error: str = ""
    total: int = 0
    has_more: bool = False
    loaded: bool = False


class ItemList:
    def __init__(self, shell, kind: str, page_size: int = browse.PAGE_SIZE):
        self.shell = shell
        self.kind = kind
        self.page_size = page_size
        self.state = ListState()
        self.videos: dict[str, SearchVideo] = {}
        self.items: dict[str, Item] = {}
        self._loader: Loader | None = None
        self.source: object = None  # what the page loaded the list for (its query), to keep it on return
        self._token = 0
        self._next = 0

    @property
    def session(self):
        return self.shell.media_accounts[self.kind]

    def _current(self, token: int, epoch: int) -> bool:
        return token == self._token and epoch == self.session.state.epoch

    async def load(self, loader: Loader) -> None:
        """Start over with ``loader`` (a first page)."""
        self._token += 1
        token, epoch = self._token, self.session.state.epoch
        self._loader, self._next = loader, 0
        state = self.state
        state.loading, state.more, state.error = True, False, ""
        state.cards, state.total, state.has_more, state.loaded = [], 0, False, False
        self.videos, self.items = {}, {}
        try:
            page = await self.session.call(loader, 0, self.page_size)
        except Exception as exc:
            if self._current(token, epoch):
                state.loading, state.error = False, self._message(exc)
            return
        if self._current(token, epoch):
            self._add(page)
            state.loading, state.loaded = False, True

    async def load_more(self) -> None:
        state = self.state
        if self._loader is None or state.loading or state.more or not state.has_more:
            return
        token, epoch = self._token, self.session.state.epoch
        state.more = True
        try:
            page = await self.session.call(self._loader, self._next, self.page_size)
        except Exception as exc:
            if self._current(token, epoch):
                state.more, state.error = False, self._message(exc)
            return
        if self._current(token, epoch):
            self._add(page)
            state.more = False

    def _add(self, page: ItemsPage) -> None:
        cards = list(self.state.cards)
        for item in page.items:
            video = item.search_video()
            card = video_card(video)
            if card.key in self.videos:
                continue
            self.videos[card.key] = video
            self.items[card.key] = item
            cards.append(card)
        self._next = page.start + len(page.items)
        self.state.cards = cards
        self.state.total = page.total
        self.state.has_more = page.has_more and bool(page.items)
        self.state.error = ""

    def _message(self, exc: Exception) -> str:
        if isinstance(exc, mediaserver.MediaServerError):
            return str(exc)
        logger.warning("Loading a %s list failed (%s)", self.kind, type(exc).__name__)
        return tr("Could not load the list. Check the connection and retry.", "列表加载失败，请检查网络后重试。",
                  "リストを読み込めません。接続を確認して再試行してください。")

    async def retry(self) -> None:
        if self._loader is not None:
            if self.state.cards:
                self.state.error = ""
                await self.load_more()
            else:
                await self.load(self._loader)
