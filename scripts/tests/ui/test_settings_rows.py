"""The building blocks of the settings cards."""
from __future__ import annotations

import unittest

from app.ui.pages.settings.rows import WIDEST, dropdown


class DropdownTests(unittest.TestCase):
    def width(self, *entries: str, **kw) -> float:
        return dropdown("0", [(str(n), text) for n, text in enumerate(entries)], lambda _value: None, **kw).width

    def test_the_longest_entry_decides_how_wide_it_is(self):
        self.assertEqual(self.width("540p", "360p", width=200), 200)
        self.assertEqual(self.width(), 240)
        self.assertTrue(200 < self.width("540p", "Automatic (the fastest)", width=200) < WIDEST)
        # A Chinese or Japanese character takes twice the room of a Latin letter.
        self.assertGreater(self.width("加入操作候选（选中）的作品", width=100), self.width("Add to the pick", width=100))
        self.assertEqual(self.width("クリックまたはダウンロードするときに解決します", width=220), WIDEST)


if __name__ == "__main__":
    unittest.main()
