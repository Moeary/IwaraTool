"""The pager of the search results, and more of them as one scrolls.

A page that does not come changes nothing: what is shown stays, and that very page can be asked for again.
Where a filter leaves nothing of a page, the next ones are looked through, some at a time.
"""
from __future__ import annotations

from collections.abc import Awaitable, Callable
from functools import partial

from ...presentation.search import options

MORE_PAGES = 5  # looked through at once for something the filter lets through


class SearchPages:
    """Mixed into ``SearchStore``, whose ``_run_page`` asks for the pages."""

    _missed: Callable[[], Awaitable[None]] | None = None  # asks again for the page that did not come
    nothing_new = False  # the pages looked through last had nothing to show, and there are more

    async def go_page(self, page: int, starts: list[int] | None = None) -> None:
        """``starts``: where the screens before that one start, for "previous" (as they are, unless given)."""
        if self._request is None or self.state.loading:
            return
        before = self._page_starts, self.state.selected
        self._restart()
        self.state.selected = frozenset()
        if starts is not None:
            self._page_starts = starts
        if await self._run_page(max(0, page), replace=True) is False:
            self._page_starts, self.state.selected = before
            self._missed = partial(self.go_page, page, starts)

    async def jump_to_page(self, number: int) -> None:
        """Pager: page ``number`` (1-based), typed by the user."""
        if number < 1:
            return
        last = self.state.last_page
        # "previous" steps back one page at a time from here
        await self.go_page(min(number - 1, last) if last is not None else number - 1, [])

    def _following(self) -> int:
        """Where the results shown stopped.  A filtered keyword search (SFW / NSFW) may scan several server
        pages for one screen, so the next start comes from the result, not ``current + 1``."""
        found = self.results.next_page
        return self.results.current_page + 1 if found is None else found

    async def next_page(self) -> None:
        if self.state.has_next:
            await self.go_page(self._following(), [*self._page_starts, self.results.current_page])

    async def next_with_results(self) -> None:
        """Pager: the next page of which a filter leaves something, some pages on at most."""
        for _ in range(MORE_PAGES):
            await self.next_page()
            if self.cards or self.missed or not self.state.has_next:
                return

    async def previous_page(self) -> None:
        if self._page_starts:
            await self.go_page(self._page_starts[-1], self._page_starts[:-1])
        elif self.results.current_page > 0:
            await self.go_page(self.results.current_page - 1)

    async def load_more(self) -> None:
        """Results below those shown, looked for on some pages when a filter leaves nothing of the next one."""
        shown = len(self.cards)
        for _ in range(MORE_PAGES):
            if self._request is None or self.state.loading or not self.state.has_next:
                return
            self._missed, self.nothing_new = None, False
            came = await self._run_page(self._following(), replace=False)
            if came is False:
                self._missed = self.load_more
            if not came or len(self.cards) > shown:
                return
        self.nothing_new = self.state.has_next

    # ── a page that does not come ────────────────────────────────────────────

    def _page_missed(self, error: str) -> None:
        state = self.state
        state.loading, state.status = False, options.failed_text(error)
        state.revision += 1

    @property
    def missed(self) -> bool:
        """The page says so beside the results, with a button for ``retry``."""
        return self._missed is not None

    async def retry(self) -> None:
        """Ask again for the page that did not come."""
        if self._missed is not None and not self.state.loading:
            await self._missed()
