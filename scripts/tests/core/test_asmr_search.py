"""ASMR.one search pages, history entries, follows and cards (offline)."""
from __future__ import annotations

import json
import unittest
from pathlib import Path
from unittest.mock import patch

from app.core.asmr import client, models
from app.core.asmr import search as asmr_search
from app.core.search.models import SearchFilters
from app.presentation.media.cards import video_card
from app.presentation.search import options
from app.presentation.search.history_entries import SUBTITLED, normalize_entry, query_entry, query_key

FIXTURES = Path(__file__).with_name("asmr_fixtures")


def fixture(name: str):
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


WORK = models.parse_work(fixture("work"))


def page(works=(WORK,), total=1, page=1):
    return client.WorksPage(list(works), total, page, 20)


class KeywordTests(unittest.TestCase):
    def test_conditions(self):
        self.assertEqual(asmr_search.condition("tag", " 癒し  耳かき "), "$tag:癒し 耳かき$")
        self.assertEqual(asmr_search.condition("va", "a$b", exclude=True), "$-va:ab$")
        self.assertEqual(asmr_search.condition("tag", "  "), "")

    def test_tag_keyword_keeps_typed_conditions(self):
        self.assertEqual(asmr_search.tag_keyword("癒し, 耳かき、 $-tag:ホラー$"),
                         "$-tag:ホラー$ $tag:癒し$ $tag:耳かき$")


class RunTests(unittest.TestCase):
    def test_rating_maps_to_age_conditions(self):
        with patch.object(client, "search", return_value=page()) as search:
            asmr_search.run(SearchFilters(keyword="sleep", rating="general", sort="dl_count"), "videos", 0)
            self.assertEqual(search.call_args.args[0], "sleep $age:general$")
            self.assertEqual(search.call_args.kwargs["order"], "dl_count")
            asmr_search.run(SearchFilters(keyword="", rating="ecchi"), "videos", 1)
            self.assertEqual(search.call_args.args[0], "$-age:general$")
            self.assertEqual(search.call_args.kwargs["page"], 2)
            asmr_search.run(SearchFilters(keyword="x", rating=""), "videos", 0)
            self.assertEqual(search.call_args.args[0], "x")

    def test_tags_scope_and_subtitles(self):
        with patch.object(client, "search", return_value=page()) as search:
            result = asmr_search.run(SearchFilters(keyword="癒し", subtitle_only=True), "tags", 0)
        self.assertEqual(search.call_args.args[0], "$tag:癒し$")
        self.assertTrue(search.call_args.kwargs["subtitle"])
        self.assertEqual(result.videos[0].video_id, WORK.key)

    def test_rj_code_opens_one_work(self):
        with patch.object(client, "work", return_value=WORK) as work, patch.object(client, "search") as search:
            result = asmr_search.run(SearchFilters(keyword="rj401391"), "videos", 0)
        work.assert_called_once_with(401391)
        search.assert_not_called()
        self.assertEqual([v.video_id for v in result.videos], [WORK.key])

    def test_popular_filters_by_age_locally(self):
        adult = models.parse_work({**fixture("work"), "id": 5, "age_category_string": "adult"})
        with patch.object(client, "popular", return_value=page((WORK, adult), 2)):
            sfw = asmr_search.run(SearchFilters(sort="popular", rating="general"), "videos", 0)
            nsfw = asmr_search.run(SearchFilters(sort="popular", rating="ecchi"), "videos", 0)
        self.assertEqual([v.video_id for v in sfw.videos], [WORK.key])
        self.assertEqual([v.video_id for v in nsfw.videos], ["asmr-5"])

    def test_paging_counts_from_zero(self):
        with patch.object(client, "search", return_value=client.WorksPage([WORK], 45, 1, 20)):
            result = asmr_search.run(SearchFilters(keyword="x"), "videos", 0)
        self.assertEqual((result.current_page, result.last_page, result.next_page), (0, 2, 1))

    def test_authors_list_circles_and_voice_actors(self):
        circles = models.parse_people(fixture("circles"))
        vas = models.parse_people(fixture("vas"))
        with patch.object(client, "people", side_effect=lambda kind: circles if kind == "circles" else vas):
            result = asmr_search.run(SearchFilters(keyword=""), "authors", 0)
        self.assertTrue(result.authors)
        kinds = {author.raw["kind"] for author in result.authors}
        self.assertEqual(kinds, {"circle", "va"})
        first = result.authors[0]
        self.assertTrue(first.raw["keyword"].startswith(f"${first.raw['kind']}:"))
        counts = [author.video_count for author in result.authors]
        self.assertEqual(counts, sorted(counts, reverse=True))

    def test_tag_names_prefer_prefix_matches(self):
        tags = [models.Tag(1, "耳かき", 10), models.Tag(2, "かき氷", 50), models.Tag(3, "癒し", 99)]
        with patch.object(client, "tags", return_value=tags):
            self.assertEqual(asmr_search.tag_names("かき"), [("かき氷", 50), ("耳かき", 10)])
            self.assertEqual(asmr_search.tag_names(""), [])


class FollowTests(unittest.TestCase):
    def test_follow_names_round_trip(self):
        value = asmr_search.follow_name("va", "  Some  Name ")
        self.assertEqual(value, "va:Some Name")
        self.assertEqual(asmr_search.parse_follow(value), ("va", "Some Name"))
        self.assertEqual(asmr_search.parse_follow("bogus:x"), ("", ""))
        self.assertIn("Some Name", asmr_search.follow_label(value))

    def test_followed_works_search_newest_first(self):
        with patch.object(client, "search", return_value=page()) as search, \
                patch("app.presentation.preferences.current_rating", return_value="all"):
            found = asmr_search.followed_works("circle:Some Circle", 0)
        self.assertEqual(search.call_args.args[0], "$circle:Some Circle$")
        self.assertEqual(search.call_args.kwargs["order"], "release")
        self.assertEqual([v.video_id for v in found.videos], [WORK.key])
        self.assertIsNone(found.next_page)


class PresentationTests(unittest.TestCase):
    def test_scopes_and_sorts(self):
        self.assertEqual(options.supported_scopes("asmr"), {"videos", "authors", "tags"})
        keys = [key for _label, key in options.sort_choices("asmr", "videos", "")]
        self.assertEqual(keys[0], "create_date")
        self.assertIn("popular", keys)
        self.assertNotIn("popular", [key for _l, key in options.sort_choices("asmr", "videos", "x")])
        self.assertEqual(options.source_label("asmr"), "ASMR.one")
        self.assertIsNone(options.keyword_route("中文", "videos", "asmr", pinned=False, auto_routed=True)[0])

    def test_history_keeps_subtitles_only(self):
        entry = query_entry("asmr", "x", "asmr", "videos", "dl_count", SUBTITLED)
        self.assertEqual(entry["subtitle"], "1")
        self.assertEqual(normalize_entry(entry)["subtitle"], "1")
        plain = query_entry("asmr", "x", "asmr", "videos", "dl_count")
        self.assertNotEqual(query_key(entry), query_key(plain))
        self.assertNotIn("subtitle", normalize_entry({**entry, "source": "iwara"}))

    def test_card_shows_code_rating_and_circle(self):
        card = video_card(WORK.search_video())
        self.assertIn(WORK.code, card.meta)
        self.assertEqual(card.subtitle, WORK.circle.name)
        self.assertFalse(card.selectable)  # a work downloads file by file from its page


if __name__ == "__main__":
    unittest.main()
