"""Why a search failed is told once, where one looks: in the empty page, by the pager or below the last result."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import patch

import flet as ft

from app.core.search.models import SearchPageResult, SearchVideo
from app.ui.layout import LayoutState
from app.ui.pages.search import results
from scripts.tests.ui.search_fixtures import SearchDialogCase

REASON = "Could not reach Iwara."


def texts(control) -> str:
    found = [control.value] if isinstance(control, ft.Text) else []
    inner = getattr(control, "content", None)
    for child in (*(getattr(control, "controls", None) or ()), *([inner] if isinstance(inner, ft.Control) else ())):
        found.append(texts(child))
    return " ".join(filter(None, found))


class SearchFailureTests(SearchDialogCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.shell.tasks = SimpleNamespace(index=None)
        self.shell.dlsite_account = SimpleNamespace(state=None)
        self.enterContext(patch.object(type(self.store), "refresh_statuses", new=self.nothing))
        self.shell.page.run_task = lambda fn, *args, **kwargs: self.tasks.append(asyncio.create_task(fn(*args, **kwargs)))
        self.offline = False
        self.enterContext(patch.multiple(results, use_shell=lambda: self.shell, subscribe=lambda _state: None,
                                         VideoGrid=lambda *_a, **_k: ft.Container(), card_badges=lambda *_a: {}))

    @staticmethod
    async def nothing(*_args, **_kwargs):
        return None

    def result(self, filters, scope, page, **kwargs):
        self.asked.append(page)
        if self.offline:
            return SearchPageResult(scope, error=REASON, current_page=page, last_page=page)
        return SearchPageResult(scope, videos=[SearchVideo(video_id=f"v{page}", title=f"Sea {page}")], current_page=page,
                                next_page=page + 1, last_page=9)

    async def ask(self) -> None:
        self.asked = []
        self.store.set_keyword("sea")
        await self.store.submit()
        await self.drain()

    async def asyncTearDown(self):
        self.assertEqual(self.dialogs, [])  # no notice repeats it

    def shown(self) -> list[str]:
        return [card.title for card in self.store.cards]

    def told(self) -> list[ft.Control]:
        """Where the page says it, each place with its button for another try."""
        places = [results.StatusLine.__wrapped__(), results.Results.__wrapped__()]
        return [place for place in places if REASON in texts(place)]

    async def retry(self, place: ft.Control) -> None:
        self.offline = False
        inner = place.content if isinstance(place, ft.Container) else place.controls[-1]
        inner.controls[-1].on_click(None)
        await self.drain()
        self.assertEqual(self.told(), [])

    async def test_with_nothing_to_show_the_page_says_why_and_offers_to_retry(self):
        self.offline = True
        await self.ask()
        (page,) = self.told()
        await self.retry(page)
        self.assertEqual((self.asked, self.shown()), ([0, 0], ["Sea 0"]))

    async def test_a_page_that_does_not_come_leaves_the_results_and_can_be_asked_for_again(self):
        await self.ask()
        await self.store.next_page()
        starts = list(self.store._page_starts)
        for turn, wanted, after in ((self.store.next_page, 2, [0, 1]), (self.store.previous_page, 0, []),
                                    (lambda: self.store.jump_to_page(6), 5, [])):
            with self.subTest(wanted):
                self.offline = True
                self.store.state.selected, place = frozenset({"v1"}), self.store.scroll_key
                await turn()
                self.assertEqual((self.asked[-1], self.shown(), self.store.scroll_key), (wanted, ["Sea 1"], place))
                self.assertEqual((self.store._page_starts, self.store.state.selected), (starts, frozenset({"v1"})))
                self.assertEqual((self.store.state.current_page, self.store.state.has_next), (1, True))
                (line,) = self.told()
                await self.retry(line)
                self.assertEqual((self.shown(), self.store._page_starts), ([f"Sea {wanted}"], after))
                await self.store.go_page(1, starts)

    async def test_scrolling_on_continues_after_a_page_that_did_not_come(self):
        self.shell.state.layout = LayoutState(411, 760, "android")
        await self.ask()
        self.offline = True
        await self.store.load_more()
        self.assertEqual((self.shown(), self.store.state.has_next), (["Sea 0"], True))
        self.assertEqual(results.StatusLine.__wrapped__().height, 0)
        (below,) = self.told()
        await self.retry(below)
        self.assertEqual((self.shown(), self.asked), (["Sea 0", "Sea 1"], [0, 1, 1]))
        self.assertFalse(self.store.missed)

    async def test_back_and_other_sites_return_to_the_results_that_were_left(self):
        await self.ask()
        self.offline = True
        await self.store.next_page()
        place = self.store.place()
        self.assertFalse(place.pending)
        self.store.set_keyword("other")
        await self.store.search()
        self.assertTrue(self.store.place().pending)  # it has nothing: Back to it searches again
        self.store.restore_place(place)
        await self.drain()
        self.assertEqual((self.shown(), self.store.notice_text(), self.asked), (["Sea 0"], "", [0, 1, 0]))


if __name__ == "__main__":
    import unittest

    unittest.main()
