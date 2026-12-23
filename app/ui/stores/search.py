"""The search page's state and its work.

``SearchStore`` lives on the shell, so a search survives switching away and
back.  Each new search cancels the previous one's token; every blocking call
(``run_search``, the history lookup, Oreno3D resolution) runs off the loop and
only results of the current generation are kept.
"""
from __future__ import annotations

import asyncio
import random
from contextlib import nullcontext
from dataclasses import replace as replace_filters
from typing import Any

from ...config import app_config
from ...core import asmr, dlsite, hanime1, providers, site as sites
from ...core.hanime1.catalog import Refinements
from ...core.hanime1.parsing import parse_search_link
from ...core.cancellation import CancelToken
from ...core.rating import api_rating
from ...core.search.limits import resolution_mode
from ...core.search.models import SearchFilters, SearchPageResult
from ...core.search.post_filter import PostFilter, apply_post_filter
from ...core.search.service import run_search
from ...i18n import tr
from ...logging_setup import get_logger
from ...presentation import clipboard_links, preferences
from ...presentation.media.cards import CardView, card_for
from ...presentation.search import options, tag_completion
from ...presentation.search.history_entries import genre_of
from ...presentation.search.download_status import SearchDownloadStatus
from ...presentation.search.request import PROBLEM_WARNING, ResultSet, page_size, request_problem
from .oreno_links import OrenoLinks
from .search_context import ScopeDraft, SearchContext, SearchSnapshot, SearchState
from .search_history import SearchHistory
from .search_media import MediaSearch
from .search_presets import SearchPresets
from .video_list import VideoListActions

AUTO_SEARCH_NEEDS_KEYWORD = frozenset({"authors", "tags", "playlists"})

logger = get_logger(__name__)


class SearchStore(SearchContext, MediaSearch, OrenoLinks, VideoListActions):
    def __init__(self, shell, manager: Any, *, provider: str = providers.IWARA, persistent: bool = True):
        self.shell = shell
        self.manager = manager
        default = str(app_config.search_default_source or options.SOURCE_ORENO3D)
        if providers.search_provider(default) != providers.IWARA or not self.source_allowed(default):
            default = options.SOURCE_IWARA
        self.iwara_source = default
        if provider != providers.IWARA and self.source_allowed(provider):
            default = provider
        self.site_key = providers.for_provider(providers.search_provider(default), preferences.current_site()).key
        self.state = SearchState(source=default)
        self.history = SearchHistory(self.state, persistent=persistent)
        self.presets = SearchPresets(persistent=persistent)
        self._session_auto: bool | None = None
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
        self._bump_generation: int | None = None
        self._awaiting: str | None = None  # the words of a search that waits for its site's sign-in
        self._suggest_serial = 0
        self._carried: tuple[str, str, str] | None = None  # source, scope and keyword of the site left (``offer``)
        self._snapshots: dict[str, SearchSnapshot] = {}
        self._drafts: dict[tuple[str, str], ScopeDraft] = {}
        self._epochs: dict[str, int] = {}  # provider -> how often its results went out of date
        self._libraries: dict[str, tuple[tuple[str, str], ...]] = {}
        self._fix_sort()

    # ── query controls ───────────────────────────────────────────────────────

    def set_keyword(self, text: str) -> None:
        self.state.keyword = str(text or "")
        if self.state.keyword.strip():
            self.drop_offer()  # something else to look for here
        if not self.link_target():
            self._fix_sort()
        self._schedule_suggestions()

    def link_target(self) -> clipboard_links.BrowseLink | None:
        state = self.state
        return clipboard_links.search_target(state.keyword, self.site_key, state.source, state.scope)

    async def submit(self) -> None:
        """Only the field's explicit submit can open a link or change sites."""
        link = self.link_target()
        if link is None:
            await self.search(step=True)
            return
        # A detail replaces neither site's last results. The field should match
        # those results again when Back returns from the video.
        self.state.keyword = self._request[0].keyword if self._request else ""
        self._fix_sort()
        self.shell.open_link(link)

    # ── tag suggestions (the "tags" scope) ───────────────────────────────────

    def _schedule_suggestions(self) -> None:
        self._suggest_serial += 1
        if self.state.scope != "tags" or not self.state.keyword.strip() or "://" in self.state.keyword:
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

    def set_genre(self, genre: str) -> None:
        self.state.genre = genre_of(self.state.source, genre)
        self.auto_search()

    def set_subtitle(self, only: bool) -> None:
        """ASMR.one: show only works with subtitles."""
        self.state.subtitle = bool(only)
        self.auto_search()

    def set_sort(self, sort: str) -> None:
        self.state.sort = sort
        self._fix_sort()
        self.auto_search()

    @property
    def auto_enabled(self) -> bool:
        return app_config.search_auto_search_enabled if self._session_auto is None else self._session_auto

    def set_auto(self, enabled: bool) -> None:
        if self.history.persistent:
            app_config.search_auto_search_enabled = enabled
        else:
            self._session_auto = enabled

    def auto_search(self) -> None:
        """Search at once, as the classic page does, when "auto search" is on (Settings → Search).

        Opening the page and changing the source, scope or sort start it; authors,
        tags and playlists wait for a keyword.  Empty-keyword searches stay out of
        the history.  DLsite Play's purchases are searched in memory, so they always list.
        """
        keyword = self.state.keyword.strip()
        waits = not self.auto_enabled or self.state.scope in AUTO_SEARCH_NEEDS_KEYWORD and not keyword
        if self._signed_out() or waits and self.state.source != providers.DLSITE:
            return
        self.shell.page.run_task(self._auto_search, bool(keyword), self._generation)

    async def _auto_search(self, record: bool, generation: int) -> None:
        if generation == self._generation and not self.link_target():
            await self.search(record=record)

    def sort_choices(self) -> list[tuple[str, str]]:
        return options.sort_choices(self.state.source, self.state.scope, self.state.keyword)

    def _fix_sort(self) -> None:
        keys = [key for _label, key in self.sort_choices()]
        if self.state.sort not in keys:
            self.state.sort = keys[0]

    # ── searching ────────────────────────────────────────────────────────────

    def _filters(self) -> SearchFilters:
        iwara = self.state.source == options.SOURCE_IWARA
        keyword = self.state.keyword.strip()
        if self.state.source == asmr.SOURCE:
            return SearchFilters(keyword=keyword, sort=self.state.sort, rating=api_rating(preferences.current_rating()),
                                 subtitle_only=self.state.subtitle, page_size=24)
        if self.state.source == dlsite.SOURCE:
            return SearchFilters(keyword=keyword, sort=self.state.sort, rating=api_rating(preferences.current_rating()),
                                 genre=self.state.genre,
                                 seed=random.getrandbits(32) if self.state.sort == "random" else 0)
        if self.state.source in providers.MEDIA_SERVERS:
            return SearchFilters(keyword=keyword, sort=self.state.sort, page_size=48, library=self.state.library,
                                 media_filter=self.state.media_filter)
        if self.state.source == hanime1.SOURCE:
            return SearchFilters(keyword=keyword, sort=self.state.sort, genre=self.state.genre, hanime=self.state.hanime,
                                 rating=api_rating(providers.BROWSE_SITES[hanime1.SOURCE].fixed_rating))
        rating = api_rating(preferences.current_rating()) if iwara else ""
        return SearchFilters(keyword=keyword, sort=self.state.sort, rating=rating, page_size=page_size(iwara, rating, keyword))

    async def search(self, *, record: bool = True, step: bool = False) -> None:
        """``step``: another keyword than the results shown makes them a step Back returns to."""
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
                    message = tr("Choose Hanime1 in the site menu first.", "请先在站点菜单切换到 Hanime1。",
                                 "先にサイトメニューで Hanime1 を選択してください。")
                notice(self.shell.page, "warning", message)
                return
            if linked:
                state.keyword, state.genre, state.sort = linked.keyword, linked.genre, linked.sort
                state.hanime, state.options_open = linked.hanime, True
            else:
                state.keyword = hanime1.watch_url(key)
                state.genre, state.sort, state.hanime = "", "date", Refinements()
        elif state.source == hanime1.SOURCE and sites.is_iwara_url(state.keyword):
            notice(self.shell.page, "warning", tr("Choose Iwara in the site menu first.", "请先在站点菜单切换到 Iwara。",
                                                  "先にサイトメニューで Iwara を選択してください。"))
            return
        # Taken before the keyword picks another source: Back returns to the results as they were asked for.
        shown = self._request
        before = self.place() if step and shown is not None else None
        target, self._auto_routed = self.keyword_route(state.keyword, state.scope)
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
        self._start_request(filters, state.scope, state.source)
        if before is not None and shown[0].keyword != filters.keyword:
            self.shell.search_step(before)
        generation = self._generation
        if record:
            try:
                await self.history.record(self.site_key, state.keyword, state.source, state.scope,
                                          state.sort, self.history_genre(), state.hanime, post_filter=state.post_filter)
            except Exception:
                # A failed preference write should never block a search or leak its query into logs.
                logger.warning("Could not update the list of recent searches")
            if generation != self._generation:
                return
        await self._run_page(0, replace=True)

    def _start_request(self, filters: SearchFilters, scope: str, source: str) -> None:
        self._restart()
        self._awaiting = filters.keyword if self._signed_out() else None  # (it may come back while history is written)
        state = self.state
        state.loading = True
        state.status = options.searching_text()
        self._request = (filters, scope, source)
        self._suggest_serial += 1
        state.suggestions = []
        self.results = ResultSet()
        self.items.clear()
        self.cards = []
        self.statuses.clear()
        state.selected = frozenset()
        state.selecting = False
        state.searched = True
        state.revision += 1
        self._page_starts = []

    async def rerun(self) -> None:
        """Reapply the rating to the last submitted query, leaving any newer draft alone."""
        self._suggest_serial += 1
        self.state.suggestions = []  # completions follow the rating too: typing on brings the right ones
        for provider in (providers.IWARA, *providers.AUDIO_WORKS):
            self.invalidate_results(provider)
        if self.state.source == hanime1.SOURCE and not self.hanime_available():
            self.disable_hanime()
        if self.state.source in providers.AUDIO_WORKS:
            if self._request is not None and self._request[2] == self.state.source:
                current, scope, source = self._request
                self._start_request(replace_filters(current, rating=api_rating(preferences.current_rating())),
                                    scope, source)
                await self._run_page(0, replace=True)
            return
        if providers.search_provider(self.state.source) != providers.IWARA:
            if not options.oreno3d_available():
                self.iwara_source = options.SOURCE_IWARA
            return
        if self.state.source == options.SOURCE_ORENO3D and not options.oreno3d_available():
            self.state.source = self.iwara_source = options.SOURCE_IWARA
            self._auto_routed = False
            self._fix_sort()
        if self._request is not None and self._request[2] == options.SOURCE_IWARA:
            current, scope, source = self._request
            rating = api_rating(preferences.current_rating())
            filters = replace_filters(current, rating=rating, page_size=page_size(True, rating, current.keyword))
            self._start_request(filters, scope, source)
            await self._run_page(0, replace=True)

    async def server_changed(self) -> None:
        """Another ASMR.one / Kikoeru server: its results replace the last one's, never mix with them."""
        self.invalidate_results(asmr.SOURCE)
        if self.state.source == asmr.SOURCE and self._request is not None and self._request[2] == asmr.SOURCE:
            current, scope, source = self._request
            self._start_request(current, scope, source)
            await self._run_page(0, replace=True)

    def _forget_results(self) -> None:
        """An empty page that was not searched yet."""
        state = self.state
        self._request = None
        self.results.clear()
        self.items.clear()
        self.cards = []
        self.statuses.clear()
        self._page_starts = []
        state.loading = False
        state.status = ""
        state.selected = frozenset()
        state.selecting = False
        state.searched = False
        state.revision += 1

    def _restart(self) -> None:
        self._token.cancel("superseded")
        self._token = CancelToken()
        self._generation += 1
        self._awaiting = None

    async def go_page(self, page: int) -> None:
        if self._request is None or self.state.loading:
            return
        self._restart()
        self.state.selected = frozenset()
        await self._run_page(max(0, page), replace=True)

    @property
    def scroll_key(self) -> str:
        """Names one set of results: back from a video's page, the grid returns to where it was."""
        return f"search:{self._scroll_id}"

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
        if self._signed_out():
            self.await_account(filters.keyword)
            return
        generation, token = self._generation, self._token
        state = self.state
        state.loading = True
        state.status = options.searching_text()
        try:
            # Pin the X-Site header for this worker even if the site changes while it is queued.
            with sites.site_scope(self.site_key) if self.site_key in sites.SITES else nullcontext():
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
        return (self.state.source not in options.OWN_SEARCH and self.state.post_filter.is_active()
                and not self.grid_only())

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

    def close(self) -> None:
        self._token.cancel("closed")
