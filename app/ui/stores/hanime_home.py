"""Window-local Hanime1 Home, with independent loading and retry for each shelf."""
from __future__ import annotations

import asyncio
import time

from ...core import hanime1
from ...core.hanime1 import client
from ...core.hanime1.account import Account
from ...core.home.feed import FeedSection
from ...core.search.models import SearchFilters, SearchVideo
from ...i18n import tr
from ...logging_setup import get_logger
from ...presentation.home import hanime as layout
from ...presentation.home import section_feed as rules
from ...presentation.media.cards import video_card
from .home import HomeRows, RowControls
from .video_list import VideoListActions

logger = get_logger(__name__)


class HanimeRow(RowControls, VideoListActions):
    def __init__(self, store: "HanimeHomeStore", section: FeedSection):
        super().__init__(store, section, rules.RowPreferences(section))
        self.shell = store.shell
        self.manager = store.manager
        self._generation = 0
        self._fetching = False
        self._pending: list[SearchVideo] | None = None

    @property
    def cards(self):
        return self.state.cards

    def queueable(self) -> list[SearchVideo]:
        return [video for video in self.shown_videos() if video.downloadable and hanime1.native_id(video.video_id)]

    def cancel(self) -> None:
        self._generation += 1
        self._fetching = False
        self.state.loading = self.state.busy = False

    def reset(self) -> None:
        self.cancel()
        self.feed.saved_at = 0
        self._pending = None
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

    def _show(self, videos: list[SearchVideo]) -> None:
        self._pending = None
        self.state.pending = False
        cards, self.videos = [], {}
        for video in videos:
            card = video_card(video)
            if card.key not in self.videos:
                cards.append(card)
                self.videos[card.key] = video
        self.state.cards = cards
        self.state.selected = self.state.selected.intersection(self.videos)
        self.state.message = "" if cards else rules.empty_text()
        if not cards and self.feed.tab.needs_login:
            self.state.message = tr("Follow a creator on a video page to see updates here.",
                                    "在视频详情中关注作者，就可以在这里看到更新。",
                                    "動画ページで作者をフォローすると新着が表示されます。")

    def apply_pending(self) -> None:
        if self._pending is not None:
            self._show(self._pending)
            self.store.run(self.refresh_statuses)

    async def _load(self, epoch: int) -> list[SearchVideo]:
        tab = self.feed.tab
        if tab.needs_login:
            page = await self.shell.hanime_account.call(epoch, Account.feed, "updates", "", 0)
        else:
            filters = SearchFilters(keyword=tab.value, genre=dict(tab.params)["genre"], sort=tab.sort)
            page = await asyncio.to_thread(client.search, filters, 0)
            if page.error:
                raise hanime1.HanimeError(page.error)
        return page.videos

    async def reload(self, force: bool = False) -> None:
        session = self.shell.hanime_account
        tab, state = self.feed.tab, self.state
        if not self.shell.state.hanime or not hanime1.enabled():
            return
        if tab.needs_login and not (session.signed_in and session.allowed):
            self.reset()
            return
        if state.collapsed or self._fetching:
            return
        if not force and self.feed.saved_at and time.time() - self.feed.saved_at < self.store.ttl:
            self.refresh_age()
            await self.refresh_statuses()
            return

        self._generation += 1
        self._fetching = True
        generation, epoch = self._generation, session.state.epoch

        def current():
            return (generation == self._generation and self.shell.state.hanime and hanime1.enabled()
                    and (not tab.needs_login or epoch == session.state.epoch and session.signed_in))

        state.retry = False
        state.busy, state.loading = bool(state.cards), not state.cards
        if state.loading:
            state.message = rules.loading_text()
        try:
            async with self.store.slots:
                if not current():
                    return
                items = await self._load(epoch)
            if not current():
                return
            self.feed.saved_at = time.time()
            state.age, state.age_tooltip = self.feed.age_text(), ""
            if state.selected and [v.video_id for v in items] != [v.video_id for v in self.videos.values()]:
                self._pending, state.pending = items, True
            else:
                self._show(items)
        except Exception as exc:
            if current():
                message = str(exc) if isinstance(exc, hanime1.HanimeError) else tr(
                    "Check the connection and retry.", "请检查网络后重试。", "接続を確認して再試行してください。")
                if not isinstance(exc, hanime1.HanimeError):
                    logger.warning("Home row %s failed (%s)", self.section.id, type(exc).__name__)
                if state.cards:
                    state.age, state.age_tooltip = rules.refresh_failed_text(), message
                else:
                    state.message, state.retry = rules.load_failed_text(message), True
            return
        finally:
            if generation == self._generation:
                self._fetching = False
                # The Flet page may already be gone during application shutdown.
                if not asyncio.current_task().cancelling():
                    state.loading = state.busy = False
        await self.refresh_statuses()


class HanimeHomeStore(HomeRows):
    # No disk cache. The next visit checks whether the in-memory rows have aged.
    ttl = 5 * 60
    preview_lines = 1

    def __init__(self, shell, manager):
        self.slots = asyncio.Semaphore(3)
        self._fallback: list[HanimeRow] = []
        super().__init__(shell, manager)

    def sections(self) -> list[FeedSection]:
        return [spec.section() for spec in layout.load_specs() if spec.enabled]

    def rebuild(self) -> None:
        self.close()
        self.rows = [HanimeRow(self, section) for section in self.sections()]
        self._fallback = []
        if all(row.feed.tab.needs_login for row in self.rows):
            # The saved layout may contain only the private feed. Don't rewrite it on sign-out.
            latest = layout.RowSpec("guest.latest", layout.LATEST)
            self._fallback.append(HanimeRow(self, latest.section()))
        self.revision += 1

    def visible_rows(self) -> list[HanimeRow]:
        session = self.shell.hanime_account
        if session.signed_in and session.allowed:
            return self.rows
        return [row for row in self.rows if not row.feed.tab.needs_login] or self._fallback

    def clear_private(self) -> None:
        for row in self.rows:
            if row.feed.tab.needs_login:
                row.reset()

    def pause(self) -> None:
        for row in (*self.rows, *self._fallback):
            row.cancel()

    def close(self) -> None:
        for row in (*self.rows, *self._fallback):
            row.reset()

    async def refresh_statuses(self) -> None:
        await asyncio.gather(*(row.refresh_statuses() for row in self.visible_rows() if row.cards))
