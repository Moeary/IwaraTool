"""A cover grid too short to be scrolled asks for what follows by itself, once for each length."""
from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch

import flet as ft

from app.ui import layout
from app.ui.components import video_grid


class ShortListTests(unittest.TestCase):
    def setUp(self):
        self.window = layout.LayoutState(1280, 800)
        self.asked: list[int] = []
        self.state = {}

    def use_state(self, initial):
        return self.state.setdefault("asked_at", initial), lambda value: self.state.update(asked_at=value)

    def show(self, count: int, *, more: bool = True) -> None:
        """One rendering with its effects."""
        cards = [SimpleNamespace(key=f"v{n}") for n in range(count)]
        shell = SimpleNamespace(state=SimpleNamespace(layout=self.window, language="zh"), page=None)
        effects = []
        with patch.multiple(video_grid, use_shell=lambda: shell, MemoVideoCard=lambda *_a, **_k: ft.Container(),
                            text_height=lambda: 70, cover_size_for=lambda *_a, **_k: None, palette_for=lambda _p: None), \
                patch.multiple(ft, use_state=self.use_state, use_ref=lambda value: SimpleNamespace(current=value),
                               use_effect=lambda run, *_a: effects.append(run)):
            video_grid.VideoGrid.__wrapped__(cards, on_end_reached=(lambda: self.asked.append(count)) if more else None)
        for run in effects[1:]:  # the first one puts the scroll position back
            run()

    def test_it_goes_on_until_the_window_is_full(self):
        for count in (4, 4, 8, 60):
            self.show(count)
        self.assertEqual(self.asked, [4, 8])

    def test_nothing_is_asked_for_at_the_end_or_in_a_full_window(self):
        self.show(4, more=False)
        self.show(60)
        self.assertEqual(self.asked, [])
        self.window = layout.LayoutState(1920, 2400)  # a screen set upright
        self.show(32)
        self.assertEqual(self.asked, [32])

    def test_how_tall_a_grid_is(self):
        metrics = layout.grid_metrics(1000, layout.WIDTH_EXPANDED, text_height=70)
        tile = metrics.tile_width * 9 / 16 + 70
        for count, rows in ((0, 0), (1, 1), (metrics.columns, 1), (metrics.columns + 1, 2)):
            with self.subTest(count):
                self.assertAlmostEqual(metrics.content_height(count), max(0, rows * tile + (rows - 1) * metrics.gap))


if __name__ == "__main__":
    unittest.main()
