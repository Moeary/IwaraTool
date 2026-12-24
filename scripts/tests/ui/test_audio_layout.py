"""Where the audio player's full view puts its parts (``app/ui/components/audio_layout.py``)."""
from __future__ import annotations

import unittest

from app.ui.components import audio_layout as at
from app.ui.tokens import Space

UPRIGHT = [(320, 548), (344, 850), (360, 616), (360, 760), (411, 900), (411, 400), (673, 800), (800, 1256), (1024, 1366)]
WIDE = [(740, 340), (844, 390), (960, 411), (1024, 600), (1100, 720), (1280, 768), (1920, 1040), (2560, 1400)]


class LayoutTests(unittest.TestCase):
    def test_upright_everything_fits_and_the_cover_leaves_room_for_the_lines(self):
        for width, height in UPRIGHT:
            for lines in (True, False):
                plan = at.upright(width, height, lines=lines)
                with self.subTest(size=(width, height), lines=lines):
                    controls = at.SEEK + at.BUTTONS + (at.TOOLS if plan.tools else 0) + 2 * Space.SM
                    self.assertLessEqual(at.NAME + plan.stage + controls, height)
                    self.assertLessEqual(plan.cover, plan.column)
                    under = plan.lines + 2 * Space.MD if plan.cover else plan.lines
                    self.assertLessEqual(plan.cover / at.COVER_ASPECT + under, plan.stage + 0.01)
                    self.assertGreaterEqual(plan.lines, 2 * at.LYRIC_ROW if lines else 0)
        phone = at.upright(411, 900, lines=True)
        self.assertEqual(phone.cover, 411 - 2 * Space.LG)  # as wide as the page lets it
        self.assertGreater(phone.lines, 8 * at.LYRIC_ROW)

    def test_a_phone_sharing_its_screen_shows_the_lines_alone_and_keeps_the_tools_while_they_fit(self):
        half = at.upright(411, 400, lines=True)
        self.assertEqual((half.cover, half.lines, half.tools), (0.0, half.stage, True))
        self.assertGreater(at.upright(411, 400, lines=False).cover, 0)
        self.assertFalse(at.upright(411, 300, lines=True).tools)

    def test_wide_the_cover_is_above_the_controls_or_beside_the_name_in_a_low_window(self):
        for width, height in WIDE:
            plan = at.wide(width, height)
            with self.subTest(size=(width, height)):
                cover = plan.cover / at.COVER_ASPECT
                self.assertLessEqual(cover + at.CONTROLS + (0 if plan.beside else at.TITLE), plan.room)
                self.assertGreaterEqual(plan.side, at.SIDE_LEAST)
                self.assertLessEqual(plan.cover, plan.side)
                self.assertGreater(plan.panel, 300)
        self.assertEqual([at.wide(*size).beside for size in WIDE], [True] * 3 + [False] * 5)


if __name__ == "__main__":
    unittest.main()
