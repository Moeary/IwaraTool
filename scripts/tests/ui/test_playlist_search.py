"""One request per playlist, whether opened via a link, a card or a named search."""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

from app.core.search.models import SearchPlaylist
from app.core.search.post_filter import PostFilter
from app.presentation.search.history_entries import normalize_entry, query_entry
from app.presentation.search.presets import savable_entry
from app.ui import routes
from scripts.tests.ui.search_fixtures import SearchDialogCase


class PlaylistSearchTests(SearchDialogCase):
    url = "https://www.iwara.tv/playlist/list-1"
    raw = "https://iwara.tv/playlist/list-1?tracking=ignore"

    async def test_explicit_link_canonicalizes_the_query_and_replays_saved_filters(self):
        self.store.set_auto(True)
        self.store.set_keyword(self.raw)
        self.assertEqual(self.store.link_target().kind, "playlist")
        await self.store.submit()
        await self.drain()
        self.search.assert_called_once()
        params, scope, _ = self.search.call_args.args
        self.assertEqual((params.keyword, scope), (self.url, "playlists"))
        self.assertEqual(self.shell.state.path, "/search")
        self.assertIsNone(self.store.link_target())
        self.store.set_post_filter(PostFilter(min_likes=5))
        await self.store.presets.save("tv", "Ocean", self.store.current_query())
        self.store.set_post_filter(PostFilter())
        self.store.set_keyword("Other")
        self.shell.select(routes.HOME)
        _, field, _ = self.popup()
        self.type_text(field.content, "Ocean")
        field.content.on_submit(None)
        await self.drain()
        self.assertEqual(self.search.call_count, 2)
        self.assertEqual(self.store.state.post_filter.min_likes, 5)
        self.assertNotIn("tracking", str(self.store.recent()))

    async def test_search_result_card_runs_only_once_even_with_auto_search_enabled(self):
        from app.ui.pages.search import results

        self.store.set_auto(True)
        self.store.state.searched = True
        self.store.state.keyword = "Collections"
        self.store.state.scope = "playlists"
        self.store.results.playlists = [SearchPlaylist("list-1", "Ocean", source_url=self.url)]
        self.store._rebuild_cards()
        self.shell.tasks = SimpleNamespace(index=None)
        self.shell.dlsite_account = SimpleNamespace(state=None)
        with patch.object(results, "use_shell", return_value=self.shell), patch.object(results, "subscribe"), \
                patch.object(results, "VideoGrid") as grid, patch.object(results, "card_badges"):
            results.Results.__wrapped__()
            grid.call_args.kwargs["on_open"](self.store.cards[0])
        await self.drain()
        self.search.assert_called_once()
        self.assertEqual(self.search.call_args.args[0].keyword, self.url)

    def test_draft_never_stores_tracking_or_promotes_a_foreign_link_to_a_local_search(self):
        self.store.set_keyword(self.raw)
        self.assertEqual(self.store.current_query(), query_entry("tv", self.url, "iwara", "playlists", "date"))
        row = query_entry("tv", self.raw, "iwara", "playlists", "date")
        self.assertEqual(normalize_entry(row)["keyword"], self.url)
        different = dict(row, keyword=self.raw.replace("iwara.tv", "iwara.ai"))
        self.assertIsNone(savable_entry("tv", different))
        self.assertEqual(normalize_entry(different)["site"], "ai")
        self.assertIsNone(savable_entry("tv", dict(row, keyword="https://example.com/playlist/abc")))
