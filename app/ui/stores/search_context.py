"""Per-site query state and navigation between independent result sets."""
from __future__ import annotations

from dataclasses import dataclass, field, replace

import flet as ft

from ...core import hanime1, providers
from ...core.hanime1.catalog import Refinements
from ...core.rating import RATING_GENERAL
from ...core.search.models import SearchFilters
from ...core.search.post_filter import PostFilter
from ...presentation import preferences
from ...presentation.search import carry, options
from ...presentation.search.history_entries import SUBTITLED, genre_of, history_site, query_entry
from ...presentation.search.local_filters import local_filters
from ...presentation.search.presets import SearchPreset, savable_entry
from ...presentation.search.request import ResultSet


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
    offer: str = ""  # what was searched on the site just left, worth a try on this one (pages/search/elsewhere.py)
    options_open: bool = True  # scope / sort / filter row under the query bar
    subtitle: bool = False  # ASMR.one: only works with subtitles
    library: str = ""  # Jellyfin / Emby: the library searched (its id), "" = every library
    media_filter: object = None  # Jellyfin / Emby: a ``browse.Query`` with the grid filters chosen


@dataclass(frozen=True, slots=True)
class ScopeDraft:
    keyword: str
    sort: str
    post_filter: PostFilter = PostFilter()


@dataclass
class SearchSnapshot:
    source: str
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
    library: str = ""
    media_filter: object = None


@dataclass(frozen=True, slots=True)
class SearchPlace:
    """The Search page as one step of Back: the query with its results, page and scroll position.

    Two places are the same when they show the same results, whatever copies of them they hold.
    """

    site_key: str
    source: str
    keyword: str
    scope: str
    sort: str
    genre: str  # as ``history_genre`` gives it
    hanime: Refinements
    post_filter: PostFilter
    library: str
    media_filter: object
    request: tuple[SearchFilters, str, str] | None
    scroll_id: int
    options_open: bool = field(compare=False)
    pinned: bool = field(compare=False)
    auto_routed: bool = field(compare=False)
    results: ResultSet = field(compare=False)
    starts: list[int] = field(compare=False)
    pending: bool = field(compare=False)  # its first page was still loading (or had failed)
    epoch: int = field(compare=False)  # results from before a rating, server or account change are read again


class SearchContext:
    # ── one step of Back ─────────────────────────────────────────────────────

    def place(self) -> SearchPlace:
        """What the page shows now.  The field names the results: a keyword typed but not searched is left out."""
        state, results = self.state, self.results
        request = self._request
        return SearchPlace(
            self.site_key, request[2] if request else state.source, request[0].keyword if request else state.keyword,
            state.scope, state.sort, self.history_genre(), state.hanime, state.post_filter,
            state.library, state.media_filter, request, self._scroll_id,
            state.options_open, self._source_pinned, self._auto_routed,
            replace(results, videos=list(results.videos), authors=list(results.authors),
                    playlists=list(results.playlists)),
            list(self._page_starts), self._unfinished(), self._epoch(state.source))

    def restore_place(self, place: SearchPlace) -> None:
        """Back: show that query and its results again, without asking the site when they are still good."""
        if place.site_key != self.site_key or not self.source_allowed(place.source):
            return
        if (place.request is not None and place.request is self._request
                and (place.pending or place.scroll_id == self._scroll_id)):
            return  # still on the page, perhaps with more of it loaded meanwhile
        self._restart()
        self._suggest_serial += 1
        state = self.state
        stale = place.epoch != self._epoch(place.source)
        state.source, state.scope, state.keyword, state.sort = place.source, place.scope, place.keyword, place.sort
        state.genre = genre_of(place.source, place.genre)
        state.subtitle = place.source == providers.ASMR and place.genre == SUBTITLED
        state.hanime, state.post_filter = place.hanime, place.post_filter
        media = place.source in providers.MEDIA_SERVERS and not stale  # else another account's library
        state.library, state.media_filter = (place.library, place.media_filter) if media else ("", None)
        state.options_open = place.options_open
        self._source_pinned, self._auto_routed = place.pinned, place.auto_routed
        self._fix_sort()
        if place.request is not None and (stale or place.pending):
            self._start_request(self._filters(), state.scope, state.source)
            self.shell.page.run_task(self._run_again, self._generation)
            return
        self._restore_results(place)
        if self.cards:
            self.shell.page.run_task(self.refresh_statuses)

    def _unfinished(self) -> bool:
        """Loading, failed or not looked through yet.  (A further page that did not come leaves good results.)"""
        return self.state.loading or bool(self.notice_text()) and not self.missed

    async def _run_again(self, generation: int) -> None:
        if generation == self._generation:
            await self._run_page(0, replace=True)

    def _epoch(self, source: str) -> int:
        return self._epochs.get(providers.search_provider(source), 0)

    def hanime_available(self) -> bool:
        return preferences.can_browse_hanime(active=getattr(self.shell.state, "hanime", False))

    def source_allowed(self, source: str) -> bool:
        """History entries and implicit requests may only use registered, available sources."""
        if source not in providers.SEARCH_SOURCES:
            return False
        if source == options.SOURCE_ORENO3D:
            return options.oreno3d_available()
        if source == hanime1.SOURCE:
            return self.hanime_available()
        return providers.for_provider(source, preferences.current_site()).enabled()

    def _signed_out(self) -> bool:
        """The site shows nothing without an account, and none is signed in."""
        source = self.state.source
        if source not in providers.ACCOUNT_ONLY:
            return False
        window = self.shell.state
        return not (window.dlsite_signed_in if source == providers.DLSITE else window.server_names.get(source))

    def history_genre(self) -> str:
        """Hanime1's category, DLsite's kind of work or ASMR.one's "subtitles only", as history entries store them."""
        if self.state.source == providers.ASMR:
            return SUBTITLED if self.state.subtitle else ""
        return self.state.genre

    def switch_site(self, target: providers.BrowseSite) -> None:
        if not target.enabled() or self.site_key == target.key:
            return
        state = self.state
        if self._carried is None and state.keyword.strip():
            self._carried = (state.source, state.scope, state.keyword)
        if state.source == hanime1.SOURCE and preferences.current_rating() == RATING_GENERAL:
            self._carried = None  # SFW: what was looked for on the 18+ site stays there
        source = target.provider
        if source == providers.IWARA:
            saved = self._snapshots.get(target.key)
            source = saved.source if saved else self.iwara_source
            if source == options.SOURCE_ORENO3D and not options.oreno3d_available():
                source = options.SOURCE_IWARA
        self._switch_context(source, site_key=target.key)
        words = carry.words_for(target, *self._carried) if self._carried else ""
        state.offer = "" if words.casefold() == state.keyword.strip().casefold() else words

    def words_for(self, site: providers.BrowseSite) -> str:
        """What of the search shown here makes sense on ``site``."""
        keyword = self._request[0].keyword if self._request else self.state.keyword
        return carry.words_for(site, self.state.source, self.state.scope, keyword)

    def search_words(self, words: str) -> None:
        """Another site's search, with this site's own engine and order."""
        self.apply_history({"source": self.state.source, "keyword": words, "sort": self.state.sort}, pin_source=False)

    def drop_offer(self) -> None:
        self._carried, self.state.offer = None, ""

    def recent(self) -> list[dict[str, str]]:
        """A host's auxiliary indexes stay with it when switching sites."""
        allowed = {source for source in providers.SEARCH_SOURCES if self.source_allowed(source)}
        return [item for item in self.state.history if item.get("source") in allowed and history_site(item) == self.site_key]

    def saved_queries(self) -> tuple[SearchPreset, ...]:
        allowed = {source for source in providers.SEARCH_SOURCES if self.source_allowed(source)}
        return tuple(item for item in self.presets.items(self.site_key) if item.entry["source"] in allowed)

    def current_query(self) -> dict[str, str] | None:
        """Capture the controls exactly as shown, including edits made since the last request."""
        state = self.state
        if not self.source_allowed(state.source):
            return None
        entry = query_entry(self.site_key, state.keyword, state.source, state.scope, state.sort,
                            self.history_genre(), state.hanime, state.post_filter)
        return savable_entry(self.site_key, entry)

    def _change_scope(self, scope: str) -> None:
        """Keep inputs independent without retaining one grid of cards for every scope."""
        state = self.state
        if scope not in options.supported_scopes(state.source):
            scope = "videos"
        if state.scope == scope:
            return
        self._drafts[self.site_key, state.scope] = ScopeDraft(state.keyword, state.sort, state.post_filter)
        draft = self._drafts.pop((self.site_key, scope), None)
        if draft is None:
            # A plain keyword is a useful first suggestion across media types. A list of
            # tags or a pasted link should never be submitted as text to another endpoint.
            reuse = "tags" not in (state.scope, scope) and "://" not in state.keyword
            draft = ScopeDraft(state.keyword if reuse else "", state.sort if reuse else "date")
        state.scope = scope
        state.keyword, state.sort, state.post_filter = draft.keyword, draft.sort, draft.post_filter
        self._restart()
        self._restore_results(None)

    def set_scope(self, scope: str) -> None:
        self._change_scope(scope)
        self._fix_sort()
        self._schedule_suggestions()
        self.auto_search()

    def keyword_route(self, text: str, scope: str) -> tuple[str | None, bool]:
        """Use the same provider decision for a preview and a submitted query."""
        return options.keyword_route(text, scope, self.state.source,
                                     pinned=self._source_pinned, auto_routed=self._auto_routed)

    def apply_history(self, entry: dict[str, str], *, pin_source: bool = True) -> None:
        source = entry.get("source", self.state.source)
        if not self.source_allowed(source):
            return
        self._switch_context(source)
        self.drop_offer()
        self._suggest_serial += 1
        self.state.suggestions = []
        if pin_source:
            self._source_pinned = True
            self._auto_routed = False
        self.state.source = source
        self._change_scope(entry.get("scope", "videos"))
        self.state.genre = genre_of(source, entry.get("genre"))
        self.state.hanime = Refinements.from_history(entry) if source == hanime1.SOURCE else Refinements()
        self.state.post_filter = PostFilter() if source in options.OWN_SEARCH else local_filters(entry)
        self.state.subtitle = source == providers.ASMR and str(entry.get("subtitle", "")) in {"1", "true", "True"}
        if source not in providers.MEDIA_SERVERS:  # a media server keeps the library and filters chosen
            self.state.library, self.state.media_filter = "", None
        self.state.keyword = entry.get("keyword", "")
        self.state.sort = entry.get("sort", "date")
        self._fix_sort()
        if link := self.link_target():
            generation = self._generation

            async def open_link():
                if generation == self._generation and self.link_target() == link:
                    await self.submit()

            self.shell.page.run_task(open_link)
            return
        self.shell.page.run_task(self._auto_search, True, self._generation)

    def search_for(self, source: str, keyword: str, scope: str = "videos") -> None:
        """One explicit search from a post, without intermediate auto-searches."""
        self.apply_history({"source": source, "keyword": keyword, "scope": scope})

    def browse_hanime(self, *, keyword: str = "", genre: str = "", sort: str = "date",
                      filters: Refinements = Refinements()) -> None:
        """Commit all picks together. A category, a chart or a tag is itself a search."""
        self.apply_history({"source": hanime1.SOURCE, "keyword": keyword, "genre": genre,
                            "sort": sort, **filters.history()})

    def browse_works(self, source: str = providers.ASMR, *, keyword: str = "", sort: str = "", subtitle: bool = False,
                     genre: str = "", scope: str = "videos") -> None:
        """Audio works of ASMR.one or DLsite Play. Without ``sort``: the site's first order."""
        self.apply_history({"source": source, "keyword": keyword, "scope": scope, "sort": sort, "genre": genre,
                            "subtitle": "1" if subtitle else ""})

    def invalidate_results(self, provider: str) -> None:
        """Discard results for an old rating while preserving each host's draft."""
        self._epochs[provider] = self._epochs.get(provider, 0) + 1
        for saved in self._snapshots.values():
            if providers.search_provider(saved.source) == provider:
                saved.request = None
                saved.results = ResultSet()
                saved.starts = []

    def _switch_context(self, source: str, *, site_key: str = "") -> bool:
        """Switching a site restores only its own drafts, results, filters and scroll position."""
        state = self.state
        if not site_key:
            site_key = providers.for_provider(providers.search_provider(source), preferences.current_site()).key
        if site_key == self.site_key:
            return False
        unfinished = self._unfinished()
        self._restart()
        self._suggest_serial += 1
        state.offer = ""
        self._snapshots[self.site_key] = SearchSnapshot(
            state.source, state.keyword, state.scope, state.sort, self.history_genre(), state.hanime, state.post_filter,
            None if unfinished else self._request, self.results, self._page_starts,
            self._scroll_id, state.options_open, self._source_pinned, self._auto_routed,
            state.library, state.media_filter,
        )
        self.site_key = site_key
        saved = self._snapshots.pop(site_key, None)
        if providers.search_provider(state.source) == providers.IWARA:
            self.iwara_source = state.source
        state.source = source
        state.keyword = saved.keyword if saved else ""
        state.scope = saved.scope if saved else "videos"
        state.sort = saved.sort if saved else "date"
        state.genre = genre_of(source, saved.genre) if saved else ""
        state.subtitle = bool(saved) and source == providers.ASMR and saved.genre == SUBTITLED
        media = bool(saved) and source in providers.MEDIA_SERVERS and saved.source == source
        state.library = saved.library if media else ""
        state.media_filter = saved.media_filter if media else None
        state.hanime = saved.hanime if saved else Refinements()
        state.post_filter = saved.post_filter if saved else PostFilter()
        state.options_open = saved.options_open if saved else True
        self._source_pinned = saved.pinned if saved else False
        self._auto_routed = saved.auto_routed if saved else False
        self._fix_sort()
        self._restore_results(saved if saved and saved.source == source else None)
        changed = getattr(self.shell, "browsing_changed", None)
        if changed is not None:
            changed(providers.search_provider(source))
        if self.cards:
            self.shell.page.run_task(self.refresh_statuses)
        return state.searched

    def _restore_results(self, saved: SearchSnapshot | SearchPlace | None) -> None:
        state = self.state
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

    def disable_hanime(self) -> None:
        if self.state.source == hanime1.SOURCE:
            site = providers.first(preferences.current_site())
            if site.provider == providers.IWARA:
                preferences.set_site(site.key)
            self.switch_site(site)
            self.drop_offer()
        self._snapshots.pop(hanime1.SOURCE, None)

    def set_source(self, source: str, *, auto: bool = True) -> None:
        if not self.source_allowed(source):
            return
        if providers.search_provider(self.state.source) == providers.search_provider(source):
            self._source_pinned = True
            self._auto_routed = False
        if self._switch_context(source):
            return
        self.state.source = source
        self._change_scope(self.state.scope)
        self._fix_sort()
        self._schedule_suggestions()
        if auto:
            self.auto_search()
