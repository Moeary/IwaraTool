"""Moments marked in what plays."""
import os
import tempfile
import unittest

from app.core.play_history import PlayHistory
from app.core.time_marks import TimeMarks


class TimeMarkTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.history = PlayHistory(os.path.join(folder.name, "history.db"))

    def test_marks_keep_their_order_and_survive_clearing_the_history(self):
        marks = TimeMarks(self.history)
        self.history.started("v", "iwara", now=1)
        self.assertTrue(marks.add("v", 90_000, " second "))
        self.assertTrue(marks.add("v", 5_000))
        self.assertTrue(marks.add("w", 1_000))
        self.assertFalse(marks.add("v", 90_400))  # that moment is marked
        self.history.clear()
        found = marks.of(["w", "v", "v", ""])
        self.assertEqual([(m.key, m.position_ms, m.note) for m in found],
                         [("w", 1_000, ""), ("v", 5_000, ""), ("v", 90_000, "second")])
        marks.note(found[1].id, "first")
        marks.delete(found[2].id)
        self.assertEqual([m.note for m in marks.of(["v"])], ["first"])


if __name__ == "__main__":
    unittest.main()
