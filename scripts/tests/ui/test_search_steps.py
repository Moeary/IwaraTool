"""Back through searches: a search opened from a page never replaces the one it was reached from."""
from __future__ import annotations

import asyncio
from unittest.mock import patch

from app.core.search.models import SearchPageResult, SearchVideo
from app.ui import routes
from scripts.tests.ui.search_fixtures import SearchDialogCase


class SearchStepTests(SearchDialogCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.enterContext(patch("app.core.asmr.enabled", return_value=True))
        self.calls = []
        self.shell.page.run_task = lambda fn, *args, **kwargs: self.tasks.append(
            asyncio.create_task(fn(*args, **kwargs)))
        page = self.shell.navigator.destinations[routes.SEARCH]
        page.snapshot_state, page.restore_state = self.store.place, self.store.restore_place
        self.shell.browsing_changed = lambda _provider: None
        self.enterContext(patch.object(type(self.store), "refresh_statuses", new=self.nothing))
        self.store.site_key = "asmr"
        self.store.state.source = "asmr"
        self.shell.navigator.switch(routes.SEARCH)

    @staticmethod
    async def nothing(*_args, **_kwargs):
        return None

    def result(self, filters, scope, page, **kwargs):
        self.calls.append((filters.keyword, page))
        videos = [SearchVideo(video_id=f"{filters.keyword}-{page}", title=filters.keyword)]
        return SearchPageResult(scope, videos=videos, current_page=page, last_page=9, next_page=page + 1)

    async def type_and_submit(self, keyword):
        self.store.set_keyword(keyword)
        await self.store.submit()
        await self.drain()

    async def circle(self, name):
        self.shell.open_search(lambda: self.store.browse_works(keyword=name), options_open=True)
        await self.drain()

    def shown(self):
        return self.store.state.keyword, [video.title for video in self.store.results.videos]

    async def test_back_from_a_circle_leads_to_the_work_and_then_to_the_first_search(self):
        await self.type_and_submit("rain")
        await self.store.next_page()
        scroll = self.store.scroll_key
        self.shell.navigator.open("/detail/video/asmr-1")
        await self.circle("circle A")
        self.assertEqual((self.shell.state.path, self.shown()), ("/search", ("circle A", ["circle A"])))
        asked = len(self.calls)

        self.assertTrue(self.shell.navigator.back())
        self.assertEqual(self.shell.state.path, "/detail/video/asmr-1")
        self.assertTrue(self.shell.navigator.back())
        await self.drain()
        self.assertEqual((self.shell.state.path, self.shown()), ("/search", ("rain", ["rain"])))
        self.assertEqual((self.store.state.current_page, self.store.scroll_key), (1, scroll))
        self.assertEqual(len(self.calls), asked)  # shown from memory
        await self.store.previous_page()
        self.assertEqual(self.store.state.current_page, 0)

    async def test_a_chain_of_circles_unwinds_one_by_one(self):
        await self.type_and_submit("rain")
        for number, name in enumerate(("A", "B", "C")):
            self.shell.navigator.open(f"/detail/video/asmr-{number}")
            await self.circle(name)
        for number, name in ((2, "B"), (1, "A"), (0, "rain")):
            self.shell.navigator.back()
            self.assertEqual(self.shell.state.path, f"/detail/video/asmr-{number}")
            self.shell.navigator.back()
            await self.drain()
            self.assertEqual((self.shell.state.path, self.shown()), ("/search", (name, [name])))
        self.assertFalse(self.shell.navigator.back())

    async def test_a_search_opened_from_home_leaves_the_search_page_as_it_was(self):
        await self.type_and_submit("rain")
        self.shell.navigator.switch(routes.HOME)
        self.shell.navigator.open("/detail/video/asmr-1")
        await self.circle("A")
        self.shell.navigator.back()
        self.assertEqual(self.shell.state.path, "/detail/video/asmr-1")
        self.assertEqual(self.shell.state.destination, routes.HOME)
        self.shell.navigator.switch(routes.SEARCH)
        self.assertEqual(self.shown(), ("rain", ["rain"]))

    async def test_another_keyword_typed_on_the_page_is_a_step_but_the_same_one_is_not(self):
        await self.type_and_submit("rain")
        self.assertFalse(self.shell.navigator.can_go_back())
        await self.type_and_submit("rain")
        self.assertFalse(self.shell.navigator.can_go_back())
        await self.type_and_submit("sea")
        self.assertTrue(self.shell.state.can_back)
        self.shell.navigator.back()
        await self.drain()
        self.assertEqual(self.shown(), ("rain", ["rain"]))
        self.assertFalse(self.shell.state.can_back)

    async def test_results_kept_for_back_do_not_change_with_the_pages_read_later(self):
        await self.type_and_submit("rain")
        place = self.store.place()
        await self.store.load_more()
        self.assertEqual(len(place.results.videos), 1)
        self.store.restore_place(place)  # the same results with more of them loaded: they stay
        self.assertEqual(len(self.store.results.videos), 2)

    async def test_results_from_before_a_rating_change_are_asked_for_again(self):
        await self.type_and_submit("rain")
        self.shell.navigator.open("/detail/video/asmr-1")
        await self.circle("A")
        await self.store.rerun()
        self.calls.clear()
        self.shell.navigator.back()
        self.shell.navigator.back()
        await self.drain()
        self.assertEqual(self.shown(), ("rain", ["rain"]))
        self.assertIn(("rain", 0), self.calls)

    async def test_a_step_keeps_the_source_its_keyword_was_sent_to(self):
        """Back to a Chinese search sent to Oreno3D: the next other keyword still returns to Iwara."""
        self.store.site_key = self.store.state.source = "iwara"
        route = lambda text, _scope: ("oreno3d", True) if text == "雨" else ("iwara", False)  # noqa: E731
        with patch.object(self.store, "keyword_route", side_effect=route), patch("app.ui.services.notify.notice"):
            await self.type_and_submit("雨")
            with patch.object(self.shell, "search_step") as step:
                await self.type_and_submit("rain")
        place = step.call_args.args[0]
        self.assertEqual((place.source, place.auto_routed, self.store._auto_routed), ("oreno3d", True, False))

    async def test_a_search_left_while_loading_is_run_again(self):
        self.store.set_keyword("rain")
        self.store._start_request(self.store._filters(), "videos", "asmr")
        self.shell.navigator.open("/detail/video/asmr-1")
        await self.circle("A")
        self.shell.navigator.back()
        self.shell.navigator.back()
        await self.drain()
        self.assertEqual(self.shown(), ("rain", ["rain"]))


if __name__ == "__main__":
    import unittest

    unittest.main()
