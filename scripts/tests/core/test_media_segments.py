import unittest
from unittest import mock

from app.core.mediaserver import segments as seg
from app.core.mediaserver.models import Chapter, Item, parse_item


def episode(chapters=(), kind="emby"):
    return Item(kind=kind, id="e1", name="Ep", type="Episode", runtime_ticks=1_440_000 * 10_000,
                chapters=tuple(chapters))


class SegmentTests(unittest.TestCase):
    def test_chapters_are_parsed_in_order_with_their_markers(self):
        item = parse_item("emby", {"Id": "x", "Name": "x", "Type": "Episode", "Chapters": [
            {"Name": "B", "StartPositionTicks": 600_000_000}, {"Name": "A", "StartPositionTicks": 0},
            {"Name": "", "StartPositionTicks": 900_000_000, "MarkerType": "IntroStart"}, "junk"]})
        self.assertEqual([(c.start_ms, c.name, c.marker) for c in item.chapters],
                         [(0, "A", ""), (60_000, "B", ""), (90_000, "", "IntroStart")])

    def test_emby_markers_come_before_chapter_names(self):
        item = episode([Chapter(0, "Opening"), Chapter(30_000, "Part A"), Chapter(5_000, "", "IntroStart"),
                        Chapter(95_000, "", "IntroEnd"), Chapter(1_300_000, "", "CreditsStart")])
        found = seg.segments(item)
        self.assertEqual([(s.kind, s.start_ms, s.end_ms) for s in found],
                         [(seg.INTRO, 5_000, 95_000), (seg.OUTRO, 1_300_000, 1_440_000)])

    def test_chapter_names_find_op_and_ed(self):
        item = episode([Chapter(0, "Prologue"), Chapter(60_000, "OP"), Chapter(150_000, "Part A"),
                        Chapter(1_350_000, "ED"), Chapter(1_440_000 - 2_000, "Preview")])
        found = seg.segments(item)  # (the 2-second preview is too short for a button)
        self.assertEqual([(s.kind, s.start_ms, s.end_ms) for s in found],
                         [(seg.INTRO, 60_000, 150_000), (seg.OUTRO, 1_350_000, 1_438_000)])
        self.assertEqual(len(seg.chapter_list(item)), 5)
        self.assertTrue(found[0].holds(60_000) and not found[0].holds(149_500))

    def test_jellyfin_media_segments_win_and_a_failure_falls_back(self):
        item = episode([Chapter(0, "x"), Chapter(10_000, "片头"), Chapter(100_000, "y")], kind="jellyfin")
        answer = {"Items": [{"Type": "Intro", "StartTicks": 20_000 * 10_000, "EndTicks": 80_000 * 10_000},
                            {"Type": "Outro", "StartTicks": 1_400_000 * 10_000, "EndTicks": 9_999_999 * 10_000},
                            "junk"]}
        with mock.patch.object(seg.client, "cached", lambda kind, key, load, seconds=0: answer):
            found = seg.segments(item)
        self.assertEqual([(s.kind, s.start_ms, s.end_ms) for s in found],
                         [(seg.INTRO, 20_000, 80_000), (seg.OUTRO, 1_400_000, 1_440_000)])

        def refused(*_a, **_k):
            raise seg.client.MediaServerError("404")

        with mock.patch.object(seg.client, "cached", refused):
            self.assertEqual([s.kind for s in seg.segments(item)], [seg.INTRO])


class PlayerExtrasTests(unittest.TestCase):
    def test_subtitle_matching_and_still_watching(self):
        from app.ui.components import player_extras as extras

        choices = [("3", "English"), ("4", "简体中文 (外挂)")]
        self.assertEqual(extras.matching_subtitle(choices, "简体中文"), "4")
        self.assertEqual(extras.matching_subtitle(choices, "english"), "3")
        self.assertEqual(extras.matching_subtitle(choices, "Deutsch"), "")

        class Shell:
            pass

        shell = Shell()
        with mock.patch.object(extras, "still_watching_after", lambda: 2), \
                mock.patch.object(extras, "countdown_seconds", lambda: 10):
            self.assertEqual(extras.next_mode(shell), "countdown")
            extras.count_run(shell, True)
            extras.count_run(shell, True)
            self.assertEqual(extras.next_mode(shell), "ask")
            extras.count_run(shell, False)
            self.assertEqual(extras.next_mode(shell), "countdown")


if __name__ == "__main__":
    unittest.main()
