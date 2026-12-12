"""The search page's state and its work.

``SearchStore`` lives on the shell, so a search survives switching away and
back.  Each new search cancels the previous one's token; every blocking call
(``run_search``, the history lookup, Oreno3D resolution) runs off the loop and
only results of the current generation are kept.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any

import flet as ft

from ...config import app_config
from ...core import hanime1, providers, site as sites
from ...core.hanime1.catalog import Refinements
from ...core.hanime1.parsing import parse_search_link
from ...core.cancellation import CancelToken
from ...core.rating import api_rating
from ...core.search.limits import configured_resolution_concurrency, resolution_mode
from ...core.search.models import SearchFilters, SearchPageResult
from ...core.search.post_filter import PostFilter, apply_post_filter
from ...core.search.resolution import OrenoLinkResolver, apply_oreno_link
from ...core.search.service import run_search
from ...i18n import tr
from ...logging_setup import get_logger
from ...presentation import preferences
from ...presentation.media.cards import CardView, card_for
from ...presentation.search import options, tag_completion
from ...presentation.search.download_status import SearchDownloadStatus
from ...presentation.search.history_entries import read_search_history, record_search
from ...presentation.search.request import PROBLEM_WARNING, ResultSet, page_size, request_problem
from .video_list import VideoListActions

AUTO_SEARCH_NEEDS_KEYWORD = frozenset({"authors", "tags", "playlists"})

logger = get_logger(__name__)


@ft.observable
@dataclass
class SearchState:
    keyword: str = ""
    source: str = options.SOURCE_IWARA
    scope: str = "videos"
    sort: str = "date"
    genre: str = ""
    hanime: Refinements = field(default_factory=Refinements)
    loading: bool = False
    status: str = ""
    searched: bool = False
    revision: int = 0  # results or their download states changed
    selected: frozenset[str] = field(default_factory=frozenset)
    selecting: bool = False
    current_page: int = 0
    last_page: int | None = None
    has_next: bool = False
    history: list[dict[str, str]] = field(default_factory=list)
    post_filter: PostFilter = field(default_factory=PostFilter)
    suggestions: list[tuple[str, str, str]] = field(default_factory=list)  # (tag key, label, tooltip)
    options_open: bool = True  # scope / sort / filter row under the query bar


@dataclass
class _SavedSearch:
    keyword: str
    scope: str
    sort: str
    genre: str
    hanime: Refinements
    post_filter: PostFilter
    request: tuple[SearchFilters, str, str] | None
    results: ResultSet
    starts: list[int]
    scroll_id: int
    options_open: bool
    pinned: bool
    auto_routed: bool


class SearchStore(VideoListActions):
    def __init__(self, shell, manager: Any, *, start_hanime: bool = False, hanime_home: bool = False):
        self.shell = shell
        self.manager = manager
        self.hanime_home = hanime_home
        default = str(app_config.search_default_source or options.SOURCE_ORENO3D)
        if default == options.SOURCE_ORENO3D and not options.oreno3d_available():
            default = options.SOURCE_IWARA
        if default == hanime1.SOURCE:
            default = options.SOURCE_IWARA
        self.iwara_source = default
        if hanime_home or (start_hanime and self.hanime_available()):
            default = hanime1.SOURCE
        self.state = SearchState(source=default, history=[] if hanime_home else read_search_history())
        if hanime_home:
            self.state.sort, self.state.genre = hanime1.home_defaults()
        self.results = ResultSet()
        self.items: dict[str, Any] = {}  # card key -> SearchVideo / SearchAuthor / SearchPlaylist
        self.cards: list[CardView] = []
        self.statuses: dict[str, SearchDownloadStatus] = {}
        self._token = CancelToken()
        self._page_starts: list[int] = []  # where each earlier screen of the pager started
        self._generation = 0
        self._scroll_id = 0
        self._request: tuple[SearchFilters, str, str] | None = None
        self._source_pinned = False
        self._auto_routed = False
        self._bump_pending = False
        self._suggest_serial = 0
        self._saved: dict[str, _SavedSearch] = {}

    # ── query controls ───────────────────────────────────────────────────────

    def set_keyword(self, text: str) -> None:
        self.state.keyword = str(text or "")
        self._fix_sort()
        self._schedule_suggestions()

    # ── tag suggestions (the "tags" scope) ───────────────────────────────────

    def _schedule_suggestions(self) -> None:
        self._suggest_serial += 1
        if self.state.scope != "tags" or not self.state.keyword.strip():
            if self.state.suggestions:
                self.state.suggestions = []
            return
        page = getattr(self.shell, "page", None)
        if page is not None:
            page.run_task(self._suggest, self._suggest_serial)

    async def _suggest(self, serial: int) -> None:
        await asyncio.sleep(0.15)  # typing: wait for a pause
        if serial != self._suggest_serial:
            return
        state = self.state
        try:
            found = await asyncio.to_thread(
                tag_completion.suggestions_for, self.manager, state.keyword, scope=state.scope, source=state.source
            )
        except Exception:
            logger.exception("Tag suggestions failed")
            found = []
        if serial == self._suggest_serial:
            state.suggestions = [(s.key, s.display_text, tag_completion.suggestion_tooltip(s)) for s in found]

    def apply_suggestion(self, key: str) -> None:
        self.state.keyword = tag_completion.complete(self.state.keyword, key, self.state.source)
        self._suggest_serial += 1
        self.state.suggestions = []

    def hanime_available(self) -> bool:
        return preferences.can_browse_hanime(active=getattr(self.shell.state, "hanime", False))

    def switch_site(self, target: providers.BrowseSite) -> None:
        if not target.enabled():
            return
        source = target.provider
        if source == providers.IWARA:
            source = self.iwara_source
            if source == options.SOURCE_ORENO3D and not options.oreno3d_available():
                source = options.SOURCE_IWARA
        self._switch_context(source)

    def recent(self) -> list[dict[str, str]]:
        """Keep the two providers' menus separate, including when both sites are enabled."""
        hanime = self.state.source == hanime1.SOURCE
        if hanime and not self.hanime_available():
            return []
        return [item for item in self.state.history if (item.get("source") == hanime1.SOURCE) == hanime
                and (item.get("source") != options.SOURCE_ORENO3D or options.oreno3d_available())]

    def _switch_context(self, source: str) -> bool:
        """Keep Hanime1 searches separate. Switching sites never submits the other site's query."""
        state = self.state
        if providers.search_provider(source) == providers.search_provider(state.source):
            return False
        self._restart()
        self._suggest_serial += 1
        self._saved[state.source] = _SavedSearch(
            state.keyword, state.scope, state.sort, state.genre, state.hanime, state.post_filter,
            self._request if not state.loading and not self.notice_text() else None, self.results, self._page_starts,
            self._scroll_id, state.options_open, self._source_pinned, self._auto_routed,
        )
        saved = self._saved.pop(source, None)
        if providers.search_provider(state.source) == providers.IWARA:
            self.iwara_source = state.source
        state.source = source
        state.keyword = saved.keyword if saved else ""
        state.scope = saved.scope if saved else "videos"
        state.sort = saved.sort if saved else "date"
        state.genre = saved.genre if saved else ""
        state.hanime = saved.hanime if saved else Refinements()
        state.post_filter = saved.post_filter if saved else PostFilter()
        state.options_open = saved.options_open if saved else True
        self._source_pinned = saved.pinned if saved else False
        self._auto_routed = saved.auto_routed if saved else False
        self._scroll_id = saved.scroll_id if saved else self._generation
        self._request = saved.request if saved else None
        self.results = saved.results if saved and self._request else ResultSet()
        self._page_starts = saved.starts if saved and self._request else []
        self.statuses.clear()
        self.clear_selection()
        self._rebuild_cards()
        state.loading = False
        state.suggestions = []
        state.searched = self._request is not None
        state.current_page = self.results.current_page
        state.last_page = self.results.last_page
        state.has_next = state.searched and self.results.next_page is not None
        state.status = self.found_text() if state.searched else ""
        state.revision += 1
        changed = getattr(self.shell, "browsing_changed", None)
        if changed is not None:
            changed(providers.search_provider(source))
        if self.cards:
            self.shell.page.run_task(self.refresh_statuses)
        return state.searched

    def disable_hanime(self) -> None:
        if self.hanime_home:
            self._restart()
            self._request = None
            self.results.clear()
            self.cards = []
            self.items.clear()
            self.statuses.clear()
            self.clear_selection()
            self.state.loading = self.state.searched = False
            self.state.status = ""
            return
        if self.state.source == hanime1.SOURCE:
            self._switch_context(self.iwara_source)
        self._saved.pop(hanime1.SOURCE, None)

    def set_source(self, source: str, *, auto: bool = True) -> None:
        if source == options.SOURCE_ORENO3D and not options.oreno3d_available():
            return
        if source == hanime1.SOURCE and not self.hanime_available():
            return
        if hanime1.SOURCE not in (self.state.source, source):
            self._source_pinned = True
            self._auto_routed = False
        if self._switch_context(source):
            return
        self.state.source = source
        if self.state.scope not in options.supported_scopes(source):
            self.state.scope = "videos"
        self._fix_sort()
        if auto:
            self.auto_search()

    def set_genre(self, genre: str) -> None:
        self.state.genre = genre if genre in hanime1.GENRES else ""
        self.auto_search()

    def search_for(self, source: str, keyword: str, scope: str = "videos") -> None:
        """One explicit search from a post, without intermediate auto-searches."""
        self.apply_history({"source": source, "keyword": keyword, "scope": scope})

    def browse_hanime(self, *, keyword: str = "", genre: str = "", sort: str = "date",
                      filters: Refinements = Refinements()) -> None:
        """Commit all picks together. A category, a chart or a tag is itself a search."""
        self.apply_history({"source": hanime1.SOURCE, "keyword": keyword, "genre": genre,
                            "sort": sort, **filters.history()})

    def show_chart(self, sort: str, genre: str) -> None:
        if not self.hanime_home or not self.shell.state.hanime:
            return
        self.state.genre = genre if genre in hanime1.GENRES else ""
        self.state.sort = sort if sort in hanime1.SORTS else "date"
        self.shell.page.run_task(self._auto_search, False, self._generation)

    def set_scope(self, scope: str) -> None:
        self.state.scope = scope if scope in options.supported_scopes(self.state.source) else "videos"
        self._fix_sort()
        self._schedule_suggestions()
        self.auto_search()

    def set_sort(self, sort: str) -> None:
        self.state.sort = sort
        self._fix_sort()
        self.auto_search()

    def auto_search(self) -> None:
        """Search at once, as the classic page does, when "auto search" is on (Settings → Search).

        Opening the page and changing the source, scope or sort start it; authors,
        tags and playlists wait for a keyword.  Empty-keyword searches stay out of
        the history.
        """
        if not app_config.search_auto_search_enabled:
            return
        keyword = self.state.keyword.strip()
        if self.state.scope in AUTO_SEARCH_NEEDS_KEYWORD and not keyword:
            return
        self.shell.page.run_task(self._auto_search, bool(keyword), self._generation)

    async def _auto_search(self, record: bool, generation: int) -> None:
        if generation == self._generation:
            await self.search(record=record)

    def sort_choices(self) -> list[tuple[str, str]]:
        return options.sort_choices(self.state.source, self.state.scope, self.state.keyword)

    def _fix_sort(self) -> None:
        keys = [key for _label, key in self.sort_choices()]
        if self.state.sort not in keys:
            self.state.sort = keys[0]

    def apply_history(self, entry: dict[str, str]) -> None:
        source = entry.get("source", self.state.source)
        if source == hanime1.SOURCE and not self.hanime_available():
            return
        if source == options.SOURCE_ORENO3D and not options.oreno3d_available():
            return
        self._switch_context(source)
        self._source_pinned = True
        self._auto_routed = False
        self.state.source = source
        self.state.scope = entry.get("scope", "videos") if source != hanime1.SOURCE else "videos"
        self.state.genre = entry["genre"] if source == hanime1.SOURCE and entry.get("genre") in hanime1.GENRES else ""
        self.state.hanime = Refinements.from_history(entry) if source == hanime1.SOURCE else Refinements()
        self.state.keyword = entry.get("keyword", "")
        self.state.sort = entry.get("sort", "date")
        self._fix_sort()
        self.shell.page.run_task(self._auto_search, True, self._generation)

    # ── searching ────────────────────────────────────────────────────────────

    def _filters(self) -> SearchFilters:
        iwara = self.state.source == options.SOURCE_IWARA
        keyword = self.state.keyword.strip()
        if self.state.source == hanime1.SOURCE:
            return SearchFilters(keyword=keyword, sort=self.state.sort, genre=self.state.genre, hanime=self.state.hanime,
                                 rating=api_rating(providers.BROWSE_SITES[hanime1.SOURCE].fixed_rating))
        rating = api_rating(preferences.current_rating()) if iwara else ""
        return SearchFilters(keyword=keyword, sort=self.state.sort, rating=rating, page_size=page_size(iwara, rating, keyword))

    async def search(self, *, record: bool = True) -> None:
        from ..services.notify import notice

        state = self.state
        if state.source == hanime1.SOURCE and not self.hanime_available():
            self.disable_hanime()
            return
        if hanime1.is_site_url(state.keyword):
            key = hanime1.key_from_url(state.keyword)
            linked = parse_search_link(state.keyword)
            if not (key or linked) or state.source != hanime1.SOURCE:
                if not (key or linked):
                    message = tr("Enter a Hanime1 video or search link.", "请输入 Hanime1 视频或搜索页链接。",
                                 "Hanime1 の動画または検索ページのリンクを入力してください。")
                elif not self.hanime_available():
                    message = hanime1.disabled_message()
                else:
                    message = tr("Choose Hanime1 in the sidebar first.", "请先在侧栏的站点菜单切换到 Hanime1。",
                                 "先にサイドバーのサイトメニューで Hanime1 を選択してください。")
                notice(self.shell.page, "warning", message)
                return
            if linked:
                state.keyword, state.genre, state.sort = linked.keyword, linked.genre, linked.sort
                state.hanime, state.options_open = linked.hanime, True
            else:
                state.keyword = hanime1.watch_url(key)
                state.genre, state.sort, state.hanime = "", "date", Refinements()
        elif state.source == hanime1.SOURCE and sites.is_iwara_url(state.keyword):
            notice(self.shell.page, "warning", tr("Choose Iwara in the sidebar first.", "请先在侧栏切换到 Iwara。",
                                                  "先にサイドバーで Iwara を選択してください。"))
            return
        target, self._auto_routed = options.keyword_route(
            state.keyword, state.scope, state.source, pinned=self._source_pinned, auto_routed=self._auto_routed
        )
        if target:
            state.source = target
            self._fix_sort()
            if target == options.SOURCE_ORENO3D:
                notice(self.shell.page, "info", *options.routed_text(), duration_ms=2500)
        filters = self._filters()
        problem = request_problem(state.scope, state.source, filters.keyword)
        if problem is not None:
            level, message = problem
            notice(self.shell.page, "warning" if level == PROBLEM_WARNING else "error", message)
            return
        self._restart()
        generation = self._generation
        state.loading = True
        if record:
            state.history = await asyncio.to_thread(record_search, state.keyword, state.source, state.scope,
                                                    state.sort, state.genre, state.hanime)
            if generation != self._generation:
                return
        self._request = (filters, state.scope, state.source)
        self._suggest_serial += 1
        state.suggestions = []
        self.results.clear()
        self.items.clear()
        self.cards = []
        self.statuses.clear()
        state.selected = frozenset()
        state.selecting = False
        state.searched = True
        state.revision += 1
        self._page_starts = []
        await self._run_page(0, replace=True)

    async def rerun(self) -> None:
        """The rating or site changed: read the same query again."""
        if not self.hanime_available():
            self.disable_hanime()
        if self.state.source == hanime1.SOURCE:
            # A different window changed Iwara's site or rating. Its old results are stale.
            self._saved.clear()
            if not options.oreno3d_available():
                self.iwara_source = options.SOURCE_IWARA
            return
        if self.state.source == options.SOURCE_ORENO3D and not options.oreno3d_available():
            self.state.source = self.iwara_source = options.SOURCE_IWARA
            self._auto_routed = False
            self._fix_sort()
        if self._request is not None and self.state.source == options.SOURCE_IWARA:
            await self.search(record=False)

    def _restart(self) -> None:
        self._token.cancel("superseded")
        self._token = CancelToken()
        self._generation += 1

    async def go_page(self, page: int) -> None:
        if self._request is None or self.state.loading:
            return
        self._restart()
        self.state.selected = frozenset()
        await self._run_page(max(0, page), replace=True)

    @property
    def scroll_key(self) -> str:
        """Names one set of results: back from a video's page, the grid returns to where it was."""
        return f"{'hanime-home' if self.hanime_home else 'search'}:{self._scroll_id}"

    async def jump_to_page(self, number: int) -> None:
        """Pager: page ``number`` (1-based), typed by the user."""
        if self._request is None or self.state.loading or number < 1:
            return
        last = self.state.last_page
        target = min(number - 1, last) if last is not None else number - 1
        self._page_starts = []  # "previous" steps back one page at a time from here
        await self.go_page(target)

    async def next_page(self) -> None:
        """Pager: continue where the last page stopped.  A filtered keyword search
        (SFW / NSFW) may scan several server pages for one screen, so the next
        start comes from the result, not ``current + 1``."""
        if self._request is None or self.state.loading or not self.state.has_next:
            return
        target = self.results.next_page
        if target is None:
            target = self.results.current_page + 1
        self._page_starts.append(self.results.current_page)
        await self.go_page(target)

    async def previous_page(self) -> None:
        if self._request is None or self.state.loading:
            return
        target = self._page_starts.pop() if self._page_starts else self.results.current_page - 1
        if target >= 0:
            await self.go_page(target)

    async def load_more(self) -> None:
        if self._request is None or self.state.loading or not self.state.has_next:
            return
        next_page = self.results.next_page
        if next_page is None:
            next_page = self.results.current_page + 1
        await self._run_page(next_page, replace=False)

    async def _run_page(self, page: int, *, replace: bool) -> None:
        from ..services.notify import notice

        assert self._request is not None
        filters, scope, source = self._request
        generation, token = self._generation, self._token
        state = self.state
        state.loading = True
        state.status = options.searching_text()
        try:
            result: SearchPageResult = await asyncio.to_thread(
                run_search, filters, scope, page, source=source, client=self.manager, should_stop=lambda: token.cancelled
            )
        except Exception as exc:
            logger.exception("Search failed")
            result = SearchPageResult(scope=scope, error=str(exc))
        if generation != self._generation:
            return
        if replace:
            self._scroll_id = generation
        self.results.add(result, replace=replace)
        self._rebuild_cards()
        state.loading = False
        state.current_page = self.results.current_page
        state.last_page = self.results.last_page
        state.has_next = (
            self.results.current_page < self.results.last_page
            if self.results.last_page is not None
            else self.results.next_page is not None
        )
        state.status = options.failed_text(result.error) if result.error else self.found_text()
        state.revision += 1
        if result.error:
            notice(self.shell.page, "warning", result.error)
        self.shell.page.run_task(self.refresh_statuses)
        if source == options.SOURCE_ORENO3D and result.videos and resolution_mode() == "eager":
            self.shell.page.run_task(self._resolve_oreno, list(result.videos), generation, token)

    def notice_text(self) -> str:
        """The status worth a line of its own: failures and slow steps, not counts or "Searching…"."""
        status = self.state.status
        if not status or status in (self.found_text(), options.searching_text()):
            return ""
        return status

    def set_options_open(self, open_: bool) -> None:
        self.state.options_open = bool(open_)

    def found_text(self) -> str:
        return options.found_text(
            self.state.scope,
            videos=len(self.results.videos),
            authors=len(self.results.authors),
            playlists=len(self.results.playlists),
            total=self.results.total,
            shown=len(self._visible_videos()) if self.post_filter_applies() else None,
        )

    # ── post-search filter ───────────────────────────────────────────────────

    def grid_only(self) -> bool:
        """Author and playlist results have no statistics to filter on."""
        return self.state.scope == "authors" or bool(self.results.playlists)

    def post_filter_applies(self) -> bool:
        return self.state.source != hanime1.SOURCE and self.state.post_filter.is_active() and not self.grid_only()

    def _visible_videos(self) -> list:
        if self.post_filter_applies():
            return apply_post_filter(self.results.videos, self.state.post_filter)
        return list(self.results.videos)

    def set_post_filter(self, post_filter: PostFilter) -> None:
        if post_filter == self.state.post_filter:
            return
        self.state.post_filter = post_filter
        self._rebuild_cards()
        self.state.selected = frozenset(key for key in self.state.selected if key in self.items)
        self.state.selecting = bool(self.state.selected)
        if self.state.searched and not self.state.loading:
            self.state.status = self.found_text()
        self.state.revision += 1

    def _rebuild_cards(self) -> None:
        self.items.clear()
        cards = []
        for item in (*self.results.playlists, *self._visible_videos(), *self.results.authors):
            card = card_for(item)
            if card is not None and card.key not in self.items:
                self.items[card.key] = item
                cards.append(card)
        self.cards = cards

    # ── download states and Oreno3D links ────────────────────────────────────

    async def _resolve_oreno(self, videos: list, generation: int, token: CancelToken) -> None:
        candidates = [v for v in videos if v.source_kind == "oreno3d" and not v.iwara_url and not v.download_video_id]
        if not candidates:
            return
        loop = asyncio.get_running_loop()

        def on_item(event: dict[str, Any]) -> None:
            loop.call_soon_threadsafe(self._on_link, event, generation)

        def on_progress(done: int, total: int) -> None:
            loop.call_soon_threadsafe(self._on_resolve_progress, done, total, generation)

        resolver = OrenoLinkResolver(
            self.manager,
            generation,
            candidates,
            concurrency=configured_resolution_concurrency(),
            hydrate_metadata=True,
            on_item=on_item,
            on_progress=on_progress,
            should_stop=lambda: token.cancelled,
        )
        try:
            await asyncio.to_thread(resolver.run)
        except Exception:
            logger.exception("Resolving Oreno3D results failed")
        if generation == self._generation:
            self.state.status = self.found_text()
            await self.refresh_statuses()

    async def resolve_one(self, video) -> tuple[str, str]:
        """Find one Oreno3D result on Iwara now (a click when results resolve on demand).

        Returns ``(history_id, error)``: the Iwara ID to open, or why it could not be found.
        """
        events: list[dict[str, Any]] = []
        resolver = OrenoLinkResolver(self.manager, self._generation, [video], concurrency=1, hydrate_metadata=True,
                                     on_item=events.append)
        try:
            result = await asyncio.to_thread(resolver.run)
        except Exception as exc:
            logger.exception("Resolving an Oreno3D result failed")
            return "", str(exc)
        for event in events:
            link = event.get("link")
            if isinstance(link, dict):
                apply_oreno_link(video, link)
        self._rebuild_cards()
        self.state.revision += 1
        card = card_for(video)
        history_id = card.history_id if card is not None else ""
        errors = result.get("errors") or []
        return history_id, "" if history_id else (str(errors[0]) if errors else "")

    def _on_resolve_progress(self, done: int, total: int, generation: int) -> None:
        if generation == self._generation and total and done < total:
            self.state.status = options.resolving_ids_text(done, total)

    def _on_link(self, event: dict[str, Any], generation: int) -> None:
        if generation != self._generation:
            return
        # Looked up among all results, not the visible cards: an Oreno3D result whose stats are not known yet
        # is hidden by a post filter (minimum likes …) until this link brings them.
        video_id = str(event.get("video_id") or "")
        video = next((v for v in self.results.videos if v.video_id == video_id), None) if video_id else None
        link = event.get("link")
        if video is None or not isinstance(link, dict) or not apply_oreno_link(video, link):
            return
        self._schedule_bump()

    def _schedule_bump(self) -> None:
        """Many links land at once: rebuild the cards at most every 200 ms."""
        if self._bump_pending:
            return
        self._bump_pending = True

        async def bump() -> None:
            await asyncio.sleep(0.2)
            self._bump_pending = False
            self._rebuild_cards()
            if self.post_filter_applies() and not self.state.loading:
                self.state.status = self.found_text()
            self.state.revision += 1

        self.shell.page.run_task(bump)

    def close(self) -> None:
        self._token.cancel("closed")
