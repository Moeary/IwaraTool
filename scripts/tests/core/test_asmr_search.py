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
        self.assertTrue(card.selectable)  # a queued work stands for its recommended files
        self.assertEqual(card.history_id, WORK.key)  # opens the work page, not an Iwara lookup


class ExpandTests(unittest.TestCase):
    def test_a_queued_work_becomes_its_recommended_files(self):
        from app.core.media_sources import expand_items

        nodes = models.parse_tree(fixture("tracks"))
        with patch.object(client, "work", return_value=WORK), patch.object(client, "tracks", return_value=nodes):
            items = expand_items([{"id": WORK.key, "title": WORK.title}, {"id": "abc123", "title": "iwara"}])
        keys = [item["id"] for item in items]
        self.assertEqual(keys[-1], "abc123")  # other sites' items stay as they are
        files = keys[:-1]
        self.assertTrue(files and all(key.startswith(WORK.key + "-") for key in files))
        self.assertTrue(all(item["asmr"]["work_id"] == WORK.work_id for item in items[:-1]))
        # one folder's tracks (no duplicate formats), their subtitles and the text
        self.assertEqual(len({item["asmr"]["path"].split("/")[0] for item in items[:-1]
                              if item["asmr"]["kind"] == "audio"}), 1)


class RatingTests(unittest.TestCase):
    def test_an_rj_match_follows_the_rating_and_the_subtitle_filter(self):
        from dataclasses import replace as copy

        from app.core.asmr import search as asmr_search
        from app.core.rating import RATING_GENERAL
        from app.core.search.models import SearchFilters

        adult = copy(WORK, age="adult", has_subtitle=False)
        with patch.object(client, "work", return_value=adult):
            sfw = asmr_search.run(SearchFilters(keyword=WORK.code, rating=RATING_GENERAL), "videos", 0)
            subtitled = asmr_search.run(SearchFilters(keyword=WORK.code, subtitle_only=True), "videos", 0)
            plain = asmr_search.run(SearchFilters(keyword=WORK.code), "videos", 0)
        self.assertEqual(sfw.videos, [])
        self.assertEqual(subtitled.videos, [])
        self.assertEqual(len(plain.videos), 1)

    def test_popular_skips_pages_the_rating_empties(self):
        from dataclasses import replace as copy

        from app.core.asmr import search as asmr_search
        from app.core.rating import RATING_GENERAL
        from app.core.search.models import SearchFilters

        adult, general = copy(WORK, age="adult"), copy(WORK, age="general")
        pages = {1: [adult], 2: [adult], 3: [general]}

        def popular(page=1, subtitle=False):
            return client.WorksPage(pages.get(page, []), total=5 * 20, page=page, page_size=20)

        with patch.object(client, "popular", side_effect=popular):
            result = asmr_search.run(SearchFilters(sort="popular", rating=RATING_GENERAL), "videos", 0)
        self.assertEqual(len(result.videos), 1)
        self.assertEqual(result.current_page, 2)
        self.assertEqual(result.next_page, 3)


if __name__ == "__main__":
    unittest.main()
