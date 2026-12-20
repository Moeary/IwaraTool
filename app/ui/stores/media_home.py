"""Window-local Home of a Jellyfin or Emby server: shelves that load and retry on their own.

Continue watching (and the next episodes), what was added last (all libraries, or one: a tab
per library once they are known), the libraries themselves, and favorites. Each shelf reads
the server for the account in use; a sign-in change drops what they show.
"""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass

import flet as ft

from ...core import mediaserver
from ...core.home.feed import FeedSection, FeedTab
from ...core.mediaserver import browse
from ...core.mediaserver.models import ItemsPage
from ...core.search.models import SearchVideo
from ...i18n import tr
from ...logging_setup import get_logger
from ...presentation.home import section_feed as rules
from ...presentation.media.cards import video_card
from .home import HomeRows, RowControls

logger = get_logger(__name__)

CONTINUE, LATEST, LIBRARIES, FAVORITES = "continue", "latest", "libraries", "favorites"
RESUME, NEXT_UP, ALL = "resume", "next_up", "all"


@ft.observable
@dataclass
class HomeView:
    revision: int = 0  # the rows changed (the libraries became known)


def _tab(tab_id: str, label: str, value: str = "") -> FeedTab:
    return FeedTab(tab_id, label, "video", (("value", value),))


def sections(kind: str, libraries: tuple[tuple[str, str], ...] = ()) -> list[FeedSection]:
    prefix = kind
    latest = [_tab(ALL, tr("All libraries", "全部媒体库", "すべてのライブラリ"))]
    latest += [_tab(f"lib-{ident}", name, ident) for ident, name in libraries]
    # The libraries first, as the servers' own clients put "My media": the way into each one.
    return [
        FeedSection(f"{prefix}_{LIBRARIES}", tr("Libraries", "媒体库", "ライブラリ"), (
            _tab(LIBRARIES, tr("Libraries", "媒体库", "ライブラリ")),
        )),
        FeedSection(f"{prefix}_{CONTINUE}", tr("Continue watching", "继续观看", "続きを見る"), (
            _tab(RESUME, tr("Continue watching", "继续观看", "続きを見る")),
            _tab(NEXT_UP, tr("Next up", "接下来", "次のエピソード")),
        )),
        FeedSection(f"{prefix}_{LATEST}", tr("Recently added", "最近添加", "最近追加"), tuple(latest)),
        FeedSection(f"{prefix}_{FAVORITES}", tr("Favorites", "收藏", "お気に入り"), (
            _tab(FAVORITES, tr("Favorites", "收藏", "お気に入り")),
        )),
    ]


def section_kind(section: FeedSection) -> str:
    return section.id.split("_", 1)[1] if "_" in section.id else section.id


def load_shelf(kind: str, section: FeedSection, tab: FeedTab, start: int = 0,
               limit: int = browse.SHELF_SIZE) -> ItemsPage:
    """One page of a shelf (blocking)."""
    which = section_kind(section)
    value = dict(tab.params).get("value", "")
    if which == CONTINUE:
        return browse.next_up(kind, start, limit) if tab.id == NEXT_UP else browse.resume(kind, start, limit)
    if which == LATEST:
        if start:  # "latest" has no pages: the whole shelf comes at once
            return ItemsPage((), 0, start)
        return browse.latest(kind, value, limit)
    if which == LIBRARIES:
        found = browse.libraries(kind)
        return ItemsPage(found[start:start + limit], len(found), start)
    return browse.favorites(kind, start, limit)


def error_text(kind: str, exc: Exception) -> str:
    if isinstance(exc, mediaserver.MediaServerError):
        return str(exc)
    return tr("Check the connection and retry.", "请检查网络后重试。", "接続を確認して再試行してください。")


class MediaRow(RowControls):
    def __init__(self, store: "MediaHomeStore", section: FeedSection):
        super().__init__(store, section, rules.RowPreferences(section))
        self.shell = store.shell
        self.kind = store.kind
        self._fetching = False
        self._saved_at = 0.0

    def queueable(self) -> list[SearchVideo]:
        return []  # nothing from a media server is queued (yet)

    def cancel(self) -> None:
        self._generation += 1
        self._fetching = False
        self.state.loading = self.state.busy = False

    def reset(self) -> None:
        self.cancel()
        self._saved_at = 0.0
        self.feed.saved_at = 0
        self.videos = {}
        self.statuses = {}
        state = self.state
        state.cards = []
        state.selected = frozenset()
        state.pending = state.retry = state.login_required = False
        state.message = state.age = state.age_tooltip = ""

    def select_tab(self, tab_id: str) -> None:
        if tab_id != self.feed.tab_id:
            self.reset()
            super().select_tab(tab_id)

    def toggle(self, card) -> None:
        return  # no selection: nothing to queue

    def apply_pending(self) -> None:
        return

    def _show(self, page: ItemsPage) -> None:
        cards, self.videos = [], {}
        for item in page.items:
            video = item.search_video()
            card = video_card(video)
            if card.key not in self.videos:
                cards.append(card)
                self.videos[card.key] = video
        self.state.cards = cards
        self.state.selected = frozenset()
        self.state.message = "" if cards else self._empty()

    def _empty(self) -> str:
        which = section_kind(self.section)
        if which == CONTINUE:
            return tr("Nothing to continue.", "没有看到一半的内容。", "続きのある項目はありません。")
        if which == FAVORITES:
            return tr("No favorites on this account yet.", "此账号还没有收藏。", "このアカウントにはまだお気に入りがありません。")
        return rules.empty_text()

    async def refresh_statuses(self) -> None:
        return  # no download marks: nothing here is downloaded

    async def reload(self, force: bool = False, *, marks: bool = True) -> None:
        state = self.state
        session = self.shell.media_accounts[self.kind]
        if self.shell.state.provider != self.kind or not mediaserver.enabled(self.kind) or state.collapsed:
            return
        if not session.signed_in:
            self.reset()
            state.login_required = True
            state.message = tr(f"Sign in to {mediaserver.label(self.kind)} to see this.",
                               f"登录 {mediaserver.label(self.kind)} 后可见。",
                               f"{mediaserver.label(self.kind)} にログインすると表示されます。")
            return
        state.login_required = False
        if self._fetching:
            return
        if not force and self._saved_at and time.time() - self._saved_at < self.store.ttl:
            self.feed.saved_at = self._saved_at
            self.refresh_age()
            return
        self._generation += 1
        self._fetching = True
        generation = self._generation
        epoch = session.state.epoch
        section, tab = self.section, self.feed.tab

        def current() -> bool:
            return (generation == self._generation and self.shell.state.provider == self.kind
                    and session.state.epoch == epoch)

        state.retry = False
        state.busy, state.loading = bool(state.cards), not state.cards
        if state.loading:
            state.message = rules.loading_text()
        try:
            async with self.store.slots:
                if not current():
                    return
                page = await session.call(load_shelf, self.kind, section, tab)
            if not current():
                return
            self._saved_at = self.feed.saved_at = time.time()
            state.age, state.age_tooltip = self.feed.age_text(), ""
            self._show(page)
        except Exception as exc:
            if current():
                message = error_text(self.kind, exc)
                if not isinstance(exc, mediaserver.MediaServerError):
                    logger.warning("%s home row %s failed (%s)", self.kind, self.section.id, type(exc).__name__)
                if state.cards:
                    state.age, state.age_tooltip = rules.refresh_failed_text(), message
                else:
                    state.message, state.retry = rules.load_failed_text(message), True
        finally:
            if generation == self._generation:
                self._fetching = False
                task = asyncio.current_task()
                if task is None or not task.cancelling():
                    state.loading = state.busy = False


class MediaHomeStore(HomeRows):
    ttl = 5 * 60
    preview_lines = 1

    def __init__(self, shell, manager, kind: str):
        self.kind = kind
        self.slots = asyncio.Semaphore(3)
        self.view = HomeView()
        self.libraries: tuple[tuple[str, str], ...] = ()
        super().__init__(shell, manager)

    def sections(self) -> list[FeedSection]:
        return sections(self.kind, self.libraries)

    def rebuild(self) -> None:
        self.close()
        self.rows = [MediaRow(self, section) for section in self.sections()]
        self._fallback = []
        self.revision += 1
        self.view.revision += 1

    def logged_in(self) -> bool:
        return True  # signed out, each row says so itself

    async def _load_libraries(self) -> None:
        session = self.shell.media_accounts[self.kind]
        if not session.signed_in:
            return
        try:
            found = await session.call(browse.libraries, self.kind)
        except Exception:
            return  # the libraries row shows the failure itself
        named = tuple((item.id, item.name) for item in found if item.collection_type not in ("playlists", "boxsets"))
        if named != self.libraries and self.shell.state.provider == self.kind:
            self.libraries = named
            self.rebuild()  # (each row's saved tab, a library's included, is chosen again)

    async def reload_all(self, force: bool = False) -> None:
        if self.shell.state.provider != self.kind:
            return
        session = self.shell.media_accounts[self.kind]
        if not session.signed_in:
            await session.restore()  # (an account set by another window is taken up at once)
            if session.signed_in:
                return  # taking it up reloads the rows
        await self._load_libraries()
        await asyncio.gather(*(row.reload(force) for row in self.visible_rows()), return_exceptions=True)

    async def refresh_statuses(self) -> None:
        return

    def set_rating(self, _rating: str) -> None:
        return  # the server's own content: the app's filter does not apply

    def account_changed(self) -> None:
        """Another account (or none): nothing read for the last one stays."""
        self.libraries = ()
        self.rebuild()
        if self.shell.state.provider == self.kind:
            self.run(self.reload_all)

    def stale(self) -> None:
        """Something was played or marked: the shelves read the server again when Home shows next,
        and so do the library and folder pages kept for Back."""
        for row in self.rows:
            row._saved_at = 0.0
        views = getattr(self.shell, "media_views", None)
        if views is not None:
            views.stale(self.kind)

    def pause(self) -> None:
        for row in self.rows:
            row.cancel()

    def close(self) -> None:
        for row in getattr(self, "rows", ()):
            row.reset()
