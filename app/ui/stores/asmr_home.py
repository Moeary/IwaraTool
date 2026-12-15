"""Window-local ASMR.one Home: fixed shelves of works, each loading and retrying on its own."""
from __future__ import annotations

import asyncio
import time

from ...core import asmr
from ...core.home.feed import FeedSection, FeedTab
from ...core.rating import api_rating
from ...core.search.models import SearchFilters, SearchVideo
from ...i18n import tr
from ...logging_setup import get_logger
from ...presentation import preferences
from ...presentation.home import section_feed as rules
from ...presentation.media.cards import video_card
from .home import HomeRows, RowControls

logger = get_logger(__name__)


def _tab(sort: str, label: str, *, subtitle: bool = False) -> FeedTab:
    return FeedTab(sort, label, "video", (("sort", sort), ("subtitle", "1" if subtitle else "")))


def sections() -> list[FeedSection]:
    """Popular, newest, best rated, with subtitles and a random pick (not customizable yet)."""
    prefix = asmr.SOURCE
    if asmr.is_custom():  # a self-hosted Kikoeru: no recommender and no subtitle filter
        return [
            FeedSection(f"{prefix}_new", tr("Newest", "最新", "新着"), (
                _tab("create_date", tr("Newly added", "最新收录", "新着収録")),
                _tab("release", tr("Release date", "最新发售", "発売日順")),
            )),
            FeedSection(f"{prefix}_top", tr("Top rated", "高分", "高評価"), (
                _tab("rate_average_2dp", tr("Top rated", "评分最高", "評価順")),
                _tab("dl_count", tr("Most downloaded", "销量最多", "販売数順")),
            )),
            FeedSection(f"{prefix}_random", tr("Something to listen to", "随便听听", "おまかせ"), (
                _tab("random", tr("Random", "随机", "ランダム")),
            )),
        ]
    return [
        FeedSection(f"{prefix}_hot", tr("Popular", "热门", "人気"), (
            _tab("popular", tr("Recommended", "热门推荐", "おすすめ")),
            _tab("dl_count", tr("Most downloaded", "销量最多", "販売数順")),
        )),
        FeedSection(f"{prefix}_new", tr("Newest", "最新", "新着"), (
            _tab("create_date", tr("Newly added", "最新收录", "新着収録")),
            _tab("release", tr("Release date", "最新发售", "発売日順")),
        )),
        FeedSection(f"{prefix}_top", tr("Top rated", "高分", "高評価"), (
            _tab("rate_average_2dp", tr("Top rated", "评分最高", "評価順")),
            _tab("review_count", tr("Most reviewed", "评论最多", "レビュー数順")),
        )),
        FeedSection(f"{prefix}_subtitled", tr("With subtitles", "有字幕", "字幕あり"), (
            _tab("create_date", tr("Newly added", "最新收录", "新着収録"), subtitle=True),
            _tab("dl_count", tr("Most downloaded", "销量最多", "販売数順"), subtitle=True),
        )),
        FeedSection(f"{prefix}_random", tr("Something to listen to", "随便听听", "おまかせ"), (
            _tab("random", tr("Random", "随机", "ランダム")),
        )),
    ]


def tab_filters(tab: FeedTab) -> SearchFilters:
    params = dict(tab.params)
    return SearchFilters(sort=params.get("sort", "create_date"), rating=api_rating(preferences.current_rating()),
                         subtitle_only=bool(params.get("subtitle")), page_size=24)


class AsmrRow(RowControls):
    def __init__(self, store: "AsmrHomeStore", section: FeedSection):
        super().__init__(store, section, rules.RowPreferences(section))
        self.shell = store.shell
        self._fetching = False
        self._pending: list[SearchVideo] | None = None

    def queueable(self) -> list[SearchVideo]:
        # A work stands for its recommended files: the waiting list expands it (AsmrSource.expand).
        return [video for video in self.shown_videos() if video.downloadable and asmr.is_work_key(video.video_id)]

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

    def apply_pending(self) -> None:
        if self._pending is not None:
            self._show(self._pending)
            self.store.run(self.refresh_statuses)

    async def reload(self, force: bool = False, *, marks: bool = True) -> None:
        from ...core.asmr.search import run

        state = self.state
        if not self.shell.state.asmr or not asmr.enabled() or state.collapsed or self._fetching:
            return
        if not force and self.feed.saved_at and time.time() - self.feed.saved_at < self.store.ttl:
            self.refresh_age()
            return
        self._generation += 1
        self._fetching = True
        generation = self._generation
        filters = tab_filters(self.feed.tab)

        def current() -> bool:
            return generation == self._generation and self.shell.state.asmr and asmr.enabled()

        state.retry = False
        state.busy, state.loading = bool(state.cards), not state.cards
        if state.loading:
            state.message = rules.loading_text()
        try:
            async with self.store.slots:
                if not current():
                    return
                result = await asyncio.to_thread(run, filters, "videos", 0)
            if not current():
                return
            self.feed.saved_at = time.time()
            state.age, state.age_tooltip = self.feed.age_text(), ""
            if state.selected and [v.video_id for v in result.videos] != list(self.videos):
                self._pending, state.pending = result.videos, True
            else:
                self._show(result.videos)
        except Exception as exc:
            if current():
                message = str(exc) if isinstance(exc, asmr.AsmrError) else tr(
                    "Check the connection and retry.", "请检查网络后重试。", "接続を確認して再試行してください。")
                if not isinstance(exc, asmr.AsmrError):
                    logger.warning("ASMR.one home row %s failed (%s)", self.section.id, type(exc).__name__)
                if state.cards:
                    state.age, state.age_tooltip = rules.refresh_failed_text(), message
                else:
                    state.message, state.retry = rules.load_failed_text(message), True
            return
        finally:
            if generation == self._generation:
                self._fetching = False
                if not asyncio.current_task().cancelling():
                    state.loading = state.busy = False
        if marks:
            await self.refresh_statuses()


class AsmrHomeStore(HomeRows):
    ttl = 10 * 60
    preview_lines = 1

    def __init__(self, shell, manager):
        self.slots = asyncio.Semaphore(3)
        super().__init__(shell, manager)

    def sections(self) -> list[FeedSection]:
        return sections()

    def rebuild(self) -> None:
        self.close()
        self.rows = [AsmrRow(self, section) for section in self.sections()]
        self._fallback = []
        self.revision += 1

    def logged_in(self) -> bool:
        return True  # no private rows

    def set_rating(self, _rating: str) -> None:
        for row in self.rows:
            row.reset()
        if self.shell.state.asmr:
            self.run(self.reload_all)

    def account_changed(self) -> None:
        """A self-hosted server's sign-in came or went: what it lets in may differ."""
        self.set_rating("")

    def pause(self) -> None:
        for row in self.rows:
            row.cancel()

    def close(self) -> None:
        for row in getattr(self, "rows", ()):
            row.reset()
