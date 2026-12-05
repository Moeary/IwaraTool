"""The header that leaves while a grid scrolls down (author and search pages)."""

from __future__ import annotations

import importlib.util
import unittest

HAS_FLET = importlib.util.find_spec("flet") is not None


@unittest.skipUnless(HAS_FLET, "Flet is not installed in this environment")
class CollapseStepTests(unittest.TestCase):
    def run_offsets(self, offsets, **kwargs):
        from app.ui.components.scroll_collapse import collapse_step

        collapsed, anchor, seen = False, 0.0, []
        for pixels in offsets:
            collapsed, anchor = collapse_step(collapsed, pixels, anchor, threshold=100, reveal=50, **kwargs)
            seen.append(collapsed)
        return seen

    def test_collapses_past_the_threshold_and_returns_near_the_top(self):
        self.assertEqual(self.run_offsets([0, 80, 120, 400, 300, 120, 40, 0]),
                         [False, False, True, True, True, True, False, False])

    def test_scrolling_up_reveals_only_when_asked(self):
        self.assertEqual(self.run_offsets([400, 380, 340], reveal_on_scroll_up=True), [True, True, False])
        self.assertEqual(self.run_offsets([400, 380, 340]), [True, True, True])

    def test_the_reveal_counts_from_the_deepest_point(self):
        self.assertEqual(self.run_offsets([200, 600, 580, 560, 549], reveal_on_scroll_up=True),
                         [True, True, True, True, False])


@unittest.skipUnless(HAS_FLET, "Flet is not installed in this environment")
class PerRowTests(unittest.TestCase):
    def test_each_choice_gives_its_column_count(self):
        from types import SimpleNamespace

        from app.ui import layout
        from app.ui.components.cover_size import per_row_widths
        from app.ui.components.video_card import text_height

        for width, size_class in ((700, layout.WIDTH_MEDIUM), (1100, layout.WIDTH_EXPANDED)):
            shell = SimpleNamespace(state=SimpleNamespace(layout=SimpleNamespace(width_class=size_class)))
            choices = per_row_widths(shell, width)
            self.assertGreaterEqual(len(choices), 3)
            for columns, cover in choices:
                metrics = layout.grid_metrics(width, size_class, text_height=text_height(), cover_size=cover)
                self.assertEqual(metrics.columns, columns)


if __name__ == "__main__":
    unittest.main()
