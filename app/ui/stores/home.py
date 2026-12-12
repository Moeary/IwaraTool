"""Home rows: each row paints from the cache, re-checks when stale.

The decisions are ``presentation.home.section_feed.SectionFeed``'s; a
``HomeRow`` runs the loads off the loop and keeps an observable ``RowState``
for its view.  ``HomeStore`` lives on the shell, so switching away and back
shows the rows at once.
"""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any

import flet as ft

from ...config import app_config
from ...core.home.cache import owner_id, shared_cache
from ...core.home.feed import HOME_PAGE_LIMIT, FeedSection, HomeSectionSpec, home_sections, load_specs, section_from_spec
from ...core.home.loading import FeedResult, load_feed_page
from ...core.search.models import SearchVideo
from ...logging_setup import get_logger
from ...presentation import preferences
from ...presentation.home import section_feed as rules
from ...presentation.media.cards import CardView, video_card
from .video_list import refresh_marks

logger = get_logger(__name__)


@ft.observable
@dataclass
class RowState:
    cards: list[CardView] = field(default_factory=list)
    tab_id: str = ""
    collapsed: bool = False
    loading: bool = False  # nothing on screen while loading: skeleton / spinner
    busy: bool = False  # cards on screen, a re-check is running
    message: str = ""
    login_required: bool = False
    retry: bool = False
    age: str = ""
    age_tooltip: str = ""
    pending: bool = False
    selected: frozenset[str] = field(default_factory=frozenset)
    revision: int = 0


class RowControls:
    """Selections, display and fold actions are independent of the provider."""

    def __init__(self, store, section: FeedSection, feed: rules.RowPreferences):
        self.store = store
        self.section = section
        self.feed = feed
        self.state = RowState(tab_id=feed.tab_id, collapsed=feed.collapsed)
        self.videos: dict[str, SearchVideo] = {}
        self.statuses: dict = {}
        self._generation = 0

    async def refresh_statuses(self) -> None:
        await refresh_marks(self.store.shell, self.store.manager, (self,))

    # ── controls ─────────────────────────────────────────────────────────────

    def select_tab(self, tab_id: str) -> None:
        if self.feed.select_tab(tab_id):
            self.state.tab_id = self.feed.tab_id
            self.store.run(self.reload)

    def toggle_fold(self) -> None:
        self.set_folded(not self.feed.collapsed)

    def set_folded(self, folded: bool) -> None:
        if folded == self.feed.collapsed:
            return
        self.feed.set_collapsed(folded)
        self.state.collapsed = folded
        if not folded:
            self.store.run(self.reload)

    @property
    def cards(self) -> list[CardView]:
        return self.state.cards

    @property
    def items(self) -> dict[str, SearchVideo]:
        return self.videos

    def select_shown(self, cards: list[CardView]) -> None:
        self.state.selected = frozenset(card.key for card in cards if card.selectable)

    def toggle(self, card: CardView) -> None:
        if not card.selectable:
            return
        selected = set(self.state.selected)
        selected.symmetric_difference_update({card.key})
        self.state.selected = frozenset(selected)
        if not selected and self.state.pending:
            self.apply_pending()

    def clear_selection(self) -> None:
        self.state.selected = frozenset()
        if self.state.pending:
            self.apply_pending()

    def shown_videos(self) -> list[SearchVideo]:
        selected = self.state.selected
        return [self.videos[c.key] for c in self.state.cards if c.key in self.videos and (not selected or c.key in selected)]

    def queueable(self) -> list[SearchVideo]:
        ids = set(rules.queueable_ids(self.shown_videos()))
        return [video for video in self.shown_videos() if video.video_id in ids]

    def refresh_age(self) -> None:
        if self.state.cards and not self.state.age_tooltip:
            self.state.age = self.feed.age_text()


class HomeRow(RowControls):
    def __init__(self, store: "HomeStore", section: FeedSection):
        feed = rules.SectionFeed(section, store.cache)
        feed.set_rating(preferences.current_rating())
        super().__init__(store, section, feed)

    # ── loading ──────────────────────────────────────────────────────────────

    def _show(self, rows: list[dict], saved_at: float, key: str) -> None:
        items = rules.items_for(self.feed, rows)
        self.feed.mark_shown(rows, saved_at, key)
        cards, videos = [], {}
        for item in items:
            card = video_card(item)
            if card.key not in videos:
                videos[card.key] = item
                cards.append(card)
        self.videos = videos
        self.state.pending = False
        self.state.cards = cards
        self.state.selected = self.state.selected.intersection(videos)
        self.state.message = "" if cards else rules.empty_text()
        self.state.age = self.feed.age_text()

    def _clear(self) -> None:
        self._generation += 1
        self.statuses = {}
        self.videos = {}
        self.state.cards = []
        self.state.selected = frozenset()
        self.state.pending = False
        self.feed.clear_shown()

    async def reload(self, force: bool = False, *, marks: bool = True) -> None:
        state = self.state
        state.retry = False
        plan = self.feed.plan_reload(force=force, logged_in=self.store.logged_in(), has_items=bool(state.cards))
        if plan.login_required:
            self._clear()
            state.login_required = True
            state.message = rules.login_prompt()
            state.age = ""
            return
        state.login_required = False
        if plan.clear:
            self._clear()
        if plan.show is not None:
            self._show(*plan.show)
        else:
            state.age = self.feed.age_text()
        if plan.fetch:
            await self._fetch(keep_cards=plan.keep_cards)
        if marks and not state.collapsed and self.cards:
            await self.refresh_statuses()

    async def _fetch(self, *, keep_cards: bool) -> None:
        token, tab, params = self.feed.begin_fetch()
        state = self.state
        if keep_cards:
            state.busy = True
        else:
            state.loading = True
            state.message = rules.loading_text()
        try:
            result = await asyncio.to_thread(
                load_feed_page, self.store.manager, tab.kind, params, 0, HOME_PAGE_LIMIT,
                mode=tab.mode, value=tab.value, rating=self.feed.rating, token=token,
            )
        except Exception as exc:
            logger.exception("Loading a Home row failed")
            result = FeedResult(token=token, error=str(exc))
        self._apply(result)

    def _apply(self, result: FeedResult) -> None:
        state = self.state
        outcome = self.feed.on_result(result, has_items=bool(state.cards), has_selection=bool(state.selected))
        if outcome.action == rules.IGNORE:
            return
        state.busy = False
        state.loading = False
        if outcome.action == rules.STASHED:
            return
        if outcome.action == rules.ERROR_KEPT:
            state.age, state.age_tooltip = rules.refresh_failed_text(), outcome.error
            return
        if outcome.action == rules.ERROR:
            state.message = rules.load_failed_text(outcome.error)
            state.retry = True
            return
        state.age_tooltip = ""
        if outcome.action == rules.UNCHANGED:
            state.age = self.feed.age_text()
        elif outcome.action == rules.PENDING:
            state.pending = True
        else:
            self._show(outcome.rows or [], time.time(), self.feed.cache_key())

    def apply_pending(self) -> None:
        rows = self.feed.take_pending()
        self.state.pending = False
        if rows is not None:
            self._show(rows, time.time(), self.feed.cache_key())
            self.store.run(self.refresh_statuses)


class HomeRows:
    preview_lines = 2

    def __init__(self, shell, manager: Any):
        self.shell = shell
        self.manager = manager
        self.rows: list[RowControls] = []
        self._fallback: list[RowControls] = []
        self.revision = 0
        self.rebuild()

    def sections(self) -> list[FeedSection]:
        raise NotImplementedError

    def sync_layout(self) -> None:
        if self.sections() != [row.section for row in self.rows]:
            self.rebuild()

    def rebuild(self) -> None:
        raise NotImplementedError

    def run(self, coroutine_fn, *args) -> None:
        self.shell.page.run_task(coroutine_fn, *args)

    def row(self, section_id: str) -> RowControls | None:
        return next((row for row in self.rows if row.section.id == section_id), None)

    def logged_in(self) -> bool:
        raise NotImplementedError

    def visible_rows(self) -> list[RowControls]:
        """Keep the configured order while hiding account feeds from guests."""
        if self.logged_in():
            return self.rows
        return [row for row in self.rows if not row.feed.tab.needs_login] or self._fallback

    async def refresh_statuses(self) -> None:
        await refresh_marks(self.shell, self.manager, (row for row in self.visible_rows() if not row.state.collapsed))

    async def reload_all(self, force: bool = False) -> None:
        await asyncio.gather(*(row.reload(force, marks=False) for row in self.visible_rows()), return_exceptions=True)
        await self.refresh_statuses()

    def fold_all(self, folded: bool) -> None:
        for row in self.visible_rows():
            row.set_folded(folded)

    def refresh_ages(self) -> None:
        for row in self.visible_rows():
            row.refresh_age()


class HomeStore(HomeRows):
    def __init__(self, shell, manager: Any):
        self.cache = shared_cache()
        super().__init__(shell, manager)

    def logged_in(self) -> bool:
        return bool(self.shell.state.logged_in)

    def sections(self) -> list[FeedSection]:
        return list(home_sections(load_specs()))

    def rebuild(self) -> None:
        """Rows from the saved layout (after Settings changed it)."""
        self.rows = [HomeRow(self, section) for section in self.sections()]
        self._fallback = []
        if all(row.feed.tab.needs_login for row in self.rows):
            self._fallback.append(HomeRow(self, section_from_spec(HomeSectionSpec("hot_videos"))))
        self.revision += 1

    def set_rating(self, rating: str) -> None:
        for row in (*self.rows, *self._fallback):
            row.feed.set_rating(rating)
        self.run(self.reload_all)

    def on_login_changed(self) -> None:
        """Sign-in, sign-out or another account: rows of the old account must not stay.

        The account rows drop what they show and any fetch still running (its
        token no longer matches).  Cached account rows are kept only for the
        account that saved them, so restoring the same login at start-up still
        paints from the cache, while another account starts empty.
        """
        rows = [row for row in self.rows if row.feed.tab.needs_login]
        for row in rows:
            row.feed.token += 1
            row.feed.invalidate()  # a dropped re-check must not hold back the next one
            row._clear()
            row.state.selected = frozenset()
            row.state.loading = row.state.busy = False
        if self.logged_in():
            self.cache.claim_account(owner_id(app_config.username))
        else:
            rows.extend(self._fallback)
        if rows:
            self.run(self._reload_rows, rows)

    async def _reload_rows(self, rows: list[HomeRow]) -> None:
        await asyncio.gather(*(row.reload() for row in rows), return_exceptions=True)
