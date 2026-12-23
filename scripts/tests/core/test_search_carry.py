"""A search taken to another site keeps only what makes sense there."""
from __future__ import annotations

import unittest

from app.core.providers import BROWSE_SITES
from app.presentation.search.carry import LONGEST, shown, words_for


class CarryTests(unittest.TestCase):
    def words(self, target, source, keyword, scope="videos"):
        return words_for(BROWSE_SITES[target], source, scope, keyword)

    def test_plain_words_go_anywhere(self):
        for target in ("tv", "ai", "hanime1", "asmr", "dlsite", "jellyfin", "emby"):
            self.assertEqual(self.words(target, "oreno3d", "  初音  ミク "), "初音 ミク")
        self.assertEqual(self.words("hanime1", "iwara", "someone", "authors"), "someone")
        self.assertEqual(len(self.words("tv", "asmr", "a" * 500)), LONGEST)

    def test_links_and_tag_lists_stay_on_their_site(self):
        self.assertEqual(self.words("asmr", "iwara", "https://www.iwara.tv/video/abc"), "")
        self.assertEqual(self.words("hanime1", "iwara", "blender, dance", "tags"), "")
        self.assertEqual(self.words("dlsite", "asmr", "治愈", "tags"), "")
        self.assertEqual(self.words("tv", "iwara", "   "), "")

    def test_a_work_code_goes_to_a_site_of_works_only(self):
        self.assertEqual(self.words("dlsite", "asmr", "RJ01234567"), "RJ01234567")
        self.assertEqual(self.words("asmr", "iwara", "rj012345"), "rj012345")
        for target in ("tv", "hanime1", "jellyfin"):
            self.assertEqual(self.words(target, "asmr", "RJ01234567"), "")

    def test_a_circle_is_searched_by_name_where_conditions_mean_nothing(self):
        self.assertEqual(self.words("dlsite", "asmr", "$circle:月の工房$"), "$circle:月の工房$")
        self.assertEqual(self.words("tv", "asmr", "$circle:月の工房$"), "月の工房")
        self.assertEqual(self.words("emby", "dlsite", "$va:花$ 雨"), "花 雨")
        self.assertEqual(self.words("tv", "asmr", "$tag:治愈$ $-va:花$"), "")
        self.assertEqual(self.words("asmr", "dlsite", "$series:夜$ $tag:耳かき$ 雨"), "$tag:耳かき$ 雨")

    def test_what_a_button_shows(self):
        self.assertEqual(shown("$circle:月の工房$ 雨"), "月の工房 雨")
        self.assertEqual(shown("$-tag:x$"), "-x")
        self.assertTrue(shown("a" * 90).endswith("…") and len(shown("a" * 90)) == 40)


if __name__ == "__main__":
    unittest.main()
