"""A Jellyfin / Emby container page comes back as it was left; a library keeps its view and sort."""
from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from app.core.mediaserver import browse
from app.core.mediaserver.models import Item
from scripts.tests.ui.hanime_fixtures import HAS_FLET


@unittest.skipUnless(HAS_FLET, "Flet required")
class MediaViewsTests(unittest.TestCase):
    def setUp(self):
        self.saved: dict[str, str] = {}
        for p in (patch("app.ui.stores.media_views.app_config.get_ui_value",
                        side_effect=lambda key, default="": self.saved.get(key, default)),
                  patch("app.ui.stores.media_views.app_config.set_ui_value",
                        side_effect=lambda key, value, **_kw: self.saved.__setitem__(key, value))):
            p.start()
            self.addCleanup(p.stop)

    def items(self, kind: str = "jellyfin"):
        return SimpleNamespace(kind=kind, source=None)

    def test_a_page_is_kept_for_its_sign_in_only(self):
        from app.ui.stores.media_views import ContainerView, MediaViews

        views = MediaViews()
        kept = ContainerView(3, "all", browse.Query(sort="Random"), self.items())
        views.put("jellyfin-a", kept)
        self.assertIs(views.get("jellyfin-a", 3), kept)
        self.assertIsNone(views.get("jellyfin-a", 4))  # another sign-in reads again

    def test_only_the_last_pages_are_kept(self):
        from app.ui.stores.media_views import KEPT, ContainerView, MediaViews

        views = MediaViews()
        for n in range(KEPT + 2):
            views.put(f"jellyfin-{n}", ContainerView(1, "", browse.Query(), self.items()))
        self.assertIsNone(views.get("jellyfin-0", 1))
        self.assertIsNotNone(views.get(f"jellyfin-{KEPT + 1}", 1))

    def test_playing_or_marking_reloads_kept_lists_but_not_a_random_order(self):
        from app.ui.stores.media_views import ContainerView, MediaViews

        views = MediaViews()
        named, shuffled, other = self.items(), self.items(), self.items("emby")
        for key, query, items in (("a", browse.Query(sort="SortName"), named),
                                  ("b", browse.Query(sort="Random"), shuffled), ("c", browse.Query(), other)):
            items.source = query
            views.put(key, ContainerView(1, "", query, items))
        views.stale("jellyfin")
        self.assertIsNone(named.source)
        self.assertIsNotNone(shuffled.source)
        self.assertIsNotNone(other.source)

    def test_a_library_opens_with_its_saved_view_and_sort(self):
        from app.ui.stores.media_views import MediaViews, starting_view

        library = Item(kind="jellyfin", id="lib", name="Movies", type="CollectionFolder", is_folder=True,
                       collection_type="movies")
        listing = lambda mode: browse.listing(library, mode)  # noqa: E731
        self.assertEqual(starting_view(listing, library.key, True)[0], browse.MODE_TITLES)
        MediaViews.remember(library.key, browse.MODE_FOLDERS, browse.Query(sort="DateCreated", descending=True))
        mode, query = starting_view(listing, library.key, True)
        self.assertEqual((mode, query.sort, query.descending), (browse.MODE_FOLDERS, "DateCreated", True))
        self.assertEqual(query.parent_id, "lib")
        # A view or sort the library no longer offers falls back to its default.
        MediaViews.remember(library.key, "gone", browse.Query(sort="Nonsense"))
        mode, query = starting_view(listing, library.key, True)
        self.assertEqual((mode, query.sort), (browse.MODE_TITLES, "SortName"))


@unittest.skipUnless(HAS_FLET, "Flet required")
class SearchLibraryTests(unittest.IsolatedAsyncioTestCase):
    async def test_the_search_keeps_to_the_library_chosen(self):
        from unittest.mock import AsyncMock, Mock

        from app.config import app_config
        from app.core import mediaserver
        from app.ui.stores.search import SearchStore

        self.enterContext(patch.multiple(type(app_config), jellyfin_enabled=True, jellyfin_server="https://jf.example",
                                         search_auto_search_enabled=False))
        self.enterContext(patch.object(mediaserver, "available", return_value=True))
        library = Item(kind="jellyfin", id="lib", name="Movies", type="CollectionFolder", is_folder=True,
                       collection_type="movies")
        session = SimpleNamespace(signed_in=True, state=SimpleNamespace(epoch=1),
                                  call=AsyncMock(return_value=(library,)))
        shell = SimpleNamespace(page=Mock(), state=SimpleNamespace(hanime=False, server_names={"jellyfin": "me"}),
                                media_accounts={"jellyfin": session})
        store = SearchStore(shell, Mock(), provider="jellyfin", persistent=False)
        self.assertEqual(store.state.source, "jellyfin")
        await store.load_media_libraries()
        self.assertEqual(store.media_libraries(), (("lib", "Movies"),))
        store.set_media_filter(browse.Query(genres=("Drama",)))
        store.set_library("lib")
        self.assertIsNone(store.state.media_filter)  # another library has other genres
        filters = store._filters()
        self.assertEqual(filters.library, "lib")
        store.set_media_filter(browse.Query(favorite=True))
        self.assertTrue(store._filters().media_filter.favorite)


@unittest.skipUnless(HAS_FLET, "Flet required")
class HomeWaitTests(unittest.IsolatedAsyncioTestCase):
    async def test_shelves_say_they_load_while_the_libraries_are_read(self):
        from unittest.mock import AsyncMock, Mock

        from app.core import mediaserver
        from app.core.mediaserver.models import ItemsPage
        from app.ui.stores.media_home import MediaHomeStore

        self.enterContext(patch.object(mediaserver, "enabled", return_value=True))
        seen = []

        async def call(function, *_args):
            if function is browse.libraries:
                seen.extend((row.state.loading, bool(row.state.message)) for row in store.rows)
                return ()
            return ItemsPage((), 0, 0)

        session = SimpleNamespace(signed_in=True, state=SimpleNamespace(epoch=1), restore=AsyncMock(), call=call)
        shell = SimpleNamespace(page=Mock(), state=SimpleNamespace(provider="emby"), media_accounts={"emby": session})
        store = MediaHomeStore(shell, Mock(), "emby")
        await store.reload_all()
        self.assertTrue(seen)
        self.assertEqual(set(seen), {(True, True)})
        self.assertFalse(any(row.state.loading for row in store.rows))
        await store.reload_all()  # read a moment ago (and empty): nothing is left waiting
        self.assertFalse(any(row.state.loading for row in store.rows))


@unittest.skipUnless(HAS_FLET, "Flet required")
class FilterFormTests(unittest.TestCase):
    def test_the_form_opens_with_its_chips(self):
        # Filling the chips before the form is on the page used to raise (Control.page), so it never opened.
        from unittest.mock import Mock

        from app.ui.components.media_filters import open_media_filters

        page = Mock()
        page.platform_brightness = None
        shell = SimpleNamespace(page=page, state=SimpleNamespace(layout=SimpleNamespace(nav_mode="rail",
                                                                                        usable_height=800)))
        applied = []
        with patch("app.ui.components.media_filters.palette_for", return_value=Mock()):
            open_media_filters(shell, browse.Query(), browse.FilterValues(genres=("Drama", "Sci-fi"), years=(2020,)),
                               applied.append)
        page.show_dialog.assert_called_once()


@unittest.skipUnless(HAS_FLET, "Flet required")
class LibraryPickerTests(unittest.TestCase):
    def test_the_dialog_lists_every_library_and_picks_one(self):
        from unittest.mock import Mock

        from app.ui.components.media_library_picker import library_label, open_library_picker

        libraries = tuple((f"id{n}", f"Library {n}") for n in range(30))
        page = Mock()
        shell = SimpleNamespace(page=page, state=SimpleNamespace(layout=SimpleNamespace(nav_mode="rail",
                                                                                        usable_height=800)))
        picked = []
        with patch("app.ui.components.media_library_picker.palette_for", return_value=Mock()):
            open_library_picker(shell, libraries, "id3", picked.append)
        dialog = page.show_dialog.call_args.args[0]
        rows = dialog.content.content.controls[1].controls[0].controls
        self.assertEqual(len(rows), 31)  # "All libraries" and the 30
        rows[4].on_click(None)
        self.assertEqual(picked, ["id3"])
        self.assertEqual(library_label(libraries, "id3"), "Library 3")


if __name__ == "__main__":
    unittest.main()
