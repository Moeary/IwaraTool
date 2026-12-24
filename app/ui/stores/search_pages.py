"""The pager of the search results, and more of them as one scrolls.

A page that does not come changes nothing: what is shown stays, and that very page can be asked for again.
"""
from __future__ import annotations

from collections.abc import Awaitable, Callable
from functools import partial

from ...presentation.search import options


class SearchPages:
    """Mixed into ``SearchStore``, whose ``_run_page`` asks for the pages."""

    _missed: Callable[[], Awaitable[None]] | None = None  # asks again for the page that did not come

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

    async def previous_page(self) -> None:
        if self._page_starts:
            await self.go_page(self._page_starts[-1], self._page_starts[:-1])
        elif self.results.current_page > 0:
            await self.go_page(self.results.current_page - 1)

    async def load_more(self) -> None:
        if self._request is None or self.state.loading or not self.state.has_next:
            return
        self._missed = None
        if await self._run_page(self._following(), replace=False) is False:
            self._missed = self.load_more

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
