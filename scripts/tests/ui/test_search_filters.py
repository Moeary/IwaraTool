"""Responsive provider filters, explicit submissions and draft cancellation."""
from __future__ import annotations

import importlib.util
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from app.core import hanime1
from app.core.hanime1.catalog import Refinements
from app.ui import layout, routes


@unittest.skipUnless(importlib.util.find_spec("flet"), "Flet is not installed")
class SearchFilterTests(unittest.TestCase):
    def setUp(self):
        import flet as ft
        from app.ui.pages.search import categories, filters

        self.ft, self.filters, self.categories = ft, filters, categories
        self.query = SimpleNamespace(source=hanime1.SOURCE, genre="MMD", sort="weekly",
                                     keyword="Studio", hanime=Refinements(("音樂",)))
        self.store = SimpleNamespace(state=self.query, browse_hanime=Mock(), hanime_available=lambda: True,
                                     sort_choices=lambda: [(v, k) for k, v in hanime1.SORTS.items()])
        self.shell = SimpleNamespace(state=SimpleNamespace(hanime=True, layout=layout.LayoutState(1300, 800)),
                                     page=Mock(), search=self.store)
        palette = SimpleNamespace(primary="blue", on_primary="white", on_surface_variant="gray", outline_variant="gray")
        for module in (filters, categories):
            self.enterContext(patch.object(module, "use_shell", return_value=self.shell))
            self.enterContext(patch.object(module, "palette_for", return_value=palette))
        self.enterContext(patch.object(filters, "subscribe"))
        self.enterContext(patch.object(ft, "use_state", side_effect=lambda v: (v() if callable(v) else v, Mock())))
        self.enterContext(patch.object(ft, "use_ref", side_effect=lambda v: SimpleNamespace(current=v)))
        self.enterContext(patch.object(ft, "use_effect"))
        self.dialog = self.enterContext(patch.object(ft, "use_dialog"))

    def test_wide_sort_and_genre_rows_are_visible_and_submit_once(self):
        rows = self.filters.HanimeOptions.__wrapped__().controls
        self.assertTrue(rows[0].wrap and rows[1].wrap)
        orders = {item.key: item for item in rows[0].controls}
        self.assertEqual(set(orders), {"categories", *("sort-" + key for key in hanime1.SORTS)})
        self.assertEqual(len(rows[1].controls), len(hanime1.GENRES) + 1)
        orders["sort-monthly"].on_click(None)
        self.store.browse_hanime.assert_called_once_with(keyword="Studio", genre="MMD", sort="monthly",
                                                         filters=self.query.hanime)

    def test_narrow_view_uses_one_sort_picker_and_one_entry_for_categories(self):
        self.shell.state.layout = layout.LayoutState(360, 740)
        chip = self.enterContext(patch.object(self.filters, "site_chip"))
        line, selected = self.filters.HanimeOptions.__wrapped__().controls
        self.assertIs(line.controls[0], chip.return_value)  # nothing else on a phone's Search names the site
        first = line.controls[1].content
        self.assertEqual(first.controls[0].key, "categories")
        self.assertEqual(len(first.controls[1].items), len(hanime1.SORTS))
        self.assertEqual(len(selected.controls[0].controls), 2)
        self.assertEqual(routes.parse("/categories/search").path, "/search")
        self.assertEqual(routes.startup_destination("categories"), routes.SEARCH)

    def test_dialog_cancel_and_late_apply_never_submit(self):
        for switched in (True, False):
            with self.subTest(switched=switched):
                close, apply = Mock(), Mock()
                self.shell.state.hanime = True
                self.categories.CategoryDialog.__wrapped__(close, apply)
                dialog = self.dialog.call_args.args[0]
                if switched:
                    self.shell.state.hanime = False
                else:
                    dialog.on_dismiss(None)
                dialog.actions[-1].on_click(None)
                close.assert_called_once_with()
                apply.assert_not_called()

    def test_apply_keeps_keyword_and_sort_and_ignores_repeated_clicks(self):
        close = Mock()
        self.categories.CategoryDialog.__wrapped__(close, lambda **kwargs: self.filters.apply_hanime(self.shell, **kwargs))
        apply = self.dialog.call_args.args[0].actions[-1].on_click
        apply(None)
        apply(None)
        close.assert_called_once_with()
        self.store.browse_hanime.assert_called_once_with(keyword="Studio", genre="MMD", sort="weekly",
                                                         filters=self.query.hanime)
        self.query.source = "iwara"
        self.filters.apply_hanime(self.shell, genre="")
        self.assertEqual(self.store.browse_hanime.call_count, 1)
