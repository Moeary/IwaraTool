"""Repair matching of files named ``{date}_{title}`` (#41): the date settles similar titles,
an undecided local match still searches online, and an undecided result offers its candidates."""

from __future__ import annotations

import os
import unittest

from app.core.repair.candidate_index import RepairCandidateIndex
from app.core.repair.file_identification import RepairFileIdentificationMixin
from app.core.repair.matching import (
    DATE_MATCH_BONUS,
    candidate_match_score,
    date_match_adjustment,
    filename_date,
    merge_repair_choices,
    repair_choices,
)


def _record(video_id: str, title: str, published: str, author: str = "delta2018w") -> dict:
    return {"video_id": video_id, "title": title, "author": author, "published_at": published}


class _Identifier(RepairFileIdentificationMixin):
    """Just the identification steps; ``_fill_repair_item`` is replaced by a summary."""

    def _fill_repair_item(self, item, path, video_id, source, video_info, error, record, local_candidate, **_kw):
        item.update(video_id=video_id, source=source, status="ready" if video_id else "not_found", message=error)
        return item


class FakeApi:
    def __init__(self, search: list[dict] | None = None):
        self.search = search or []
        self.calls: list[tuple] = []

    def __call__(self, method: str, *args, **kwargs):
        self.calls.append((method, args))
        if method == "get_videos_by_query":
            return list(self.search), ""
        if method == "get_video_info":
            return {"id": args[0], "title": "x"}, ""
        return None, "unknown"


def _scan(path: str, records: list[dict], api: FakeApi) -> dict:
    return _Identifier()._scan_repair_file(
        path, record=None, candidate_index=RepairCandidateIndex(records), filename_template="{title}",
        output_root="", move_to_output=False, api_call=api,
    )


PATH = os.path.join("E:", os.sep, "download", "delta2018w", "2025-06-08_R18MMD 天依图01.mp4")


class DateHelperTests(unittest.TestCase):
    def test_reads_the_leading_date_only(self):
        self.assertEqual(str(filename_date("2025-06-08_Title.mp4")), "2025-06-08")
        self.assertEqual(str(filename_date("20250608 Title.mp4")), "2025-06-08")
        self.assertIsNone(filename_date("Title 2025-06-08.mp4"))
        self.assertIsNone(filename_date("2025-13-40_Title.mp4"))

    def test_same_day_scores_up_and_years_apart_scores_down(self):
        day = filename_date(PATH)
        self.assertEqual(date_match_adjustment(day, {"published_at": "2025-06-08T23:00:00Z"}), DATE_MATCH_BONUS)
        self.assertEqual(date_match_adjustment(day, {"published_at": "2025-06-09T01:00:00Z"}), 0.0)
        self.assertLess(date_match_adjustment(day, {"createdAt": "2021-01-01T00:00:00Z"}), 0)
        self.assertEqual(date_match_adjustment(day, {}), 0.0)
        self.assertEqual(date_match_adjustment(None, {"published_at": "2021-01-01"}), 0.0)

    def test_an_exact_title_of_another_year_needs_the_author_to_be_trusted(self):
        path = os.path.join("x", "someone", "2020-02-09_psycho.mp4")
        other = {"title": "Psycho", "published_at": "2024-01-10", "user": {"username": "elsewhere"}}
        self.assertLess(candidate_match_score(path, other, author_hint="someone"), 1.15)
        same_author = dict(other, user={"username": "someone"})
        self.assertGreaterEqual(candidate_match_score(path, same_author, author_hint="someone"), 1.15)

    def test_numbered_parts_do_not_match_each_other(self):
        from app.core.repair.matching import number_conflict_penalty

        self.assertGreater(number_conflict_penalty("r18mmd 天依图01", "r18mmd 天依图02"), 0)
        self.assertEqual(number_conflict_penalty("a very long title part 2", "a very long title part 2 extended 4k"), 0)
        self.assertEqual(number_conflict_penalty("dance 01", "dance 1"), 0)  # same number written differently

    def test_choices_are_best_first_without_duplicates(self):
        ranked = [(1.2, _record("b", "B", "2025-01-02")), (1.3, _record("a", "A", "2025-01-01")),
                  (0.5, _record("c", "C", "2025-01-03"))]
        choices = repair_choices(ranked)
        self.assertEqual([c["video_id"] for c in choices], ["a", "b"])  # below the floor is left out
        merged = merge_repair_choices(choices, [{"video_id": "B", "score": 1.9}, {"video_id": "d", "score": 1.0}])
        self.assertEqual([c["video_id"] for c in merged], ["B", "a", "d"])


class IdentificationTests(unittest.TestCase):
    def test_the_date_picks_one_of_several_numbered_parts(self):
        records = [_record("id01", "R18MMD 天依图01", "2025-06-08"), _record("id02", "R18MMD 天依图02", "2025-06-09"),
                   _record("id03", "R18MMD 天依图03", "2025-06-10")]
        item = _scan(PATH, records, FakeApi())
        self.assertEqual(item["status"], "ready")
        self.assertEqual(item["video_id"], "id01")

    def test_similar_local_titles_no_longer_block_the_online_search(self):
        # The file's own video is not among the local records, only its siblings.
        records = [_record("id02", "R18MMD 天依图02", "2025-06-09"), _record("id03", "R18MMD 天依图03", "2025-06-10")]
        api = FakeApi(search=[{"id": "id01", "title": "R18MMD 天依图01", "createdAt": "2025-06-08T12:00:00Z",
                               "user": {"username": "delta2018w"}}])
        item = _scan(PATH, records, api)
        self.assertEqual((item["status"], item["video_id"], item["source"]), ("ready", "id01", "iwara-search"))
        self.assertIn("get_videos_by_query", [call[0] for call in api.calls])

    def test_an_undecided_match_keeps_its_candidates_for_the_user(self):
        path = os.path.join("x", "delta2018w", "Stay Tonight.mp4")  # no date to settle it
        records = [_record("a1", "Stay Tonight", "2025-05-19"), _record("a2", "Stay Tonight", "2023-01-01")]
        api = FakeApi(search=[{"id": "s1", "title": "Stay Tonight", "createdAt": "2022-01-01"},
                              {"id": "s2", "title": "Stay Tonight", "createdAt": "2021-01-01"}])
        item = _scan(path, records, api)
        self.assertEqual(item["status"], "ambiguous")
        self.assertEqual({c["video_id"] for c in item["choices"]}, {"a1", "a2", "s1", "s2"})
        self.assertTrue(all(c["title"] == "Stay Tonight" for c in item["choices"]))

    def test_a_weaker_search_hit_does_not_beat_better_local_records(self):
        path = os.path.join("x", "delta2018w", "Stay Tonight.mp4")
        records = [_record("a1", "Stay Tonight", "2025-05-19"), _record("a2", "Stay Tonight", "2023-01-01")]
        api = FakeApi(search=[{"id": "s2", "title": "Stay Tonight 2", "createdAt": "2025-06-01",
                               "user": {"username": "delta2018w"}}])
        item = _scan(path, records, api)
        self.assertEqual(item["status"], "ambiguous")
        self.assertEqual({c["video_id"] for c in item["choices"]} >= {"a1", "a2"}, True)

    def test_a_local_ambiguity_is_reported_when_the_search_finds_nothing(self):
        path = os.path.join("x", "delta2018w", "Stay Tonight.mp4")
        records = [_record("a1", "Stay Tonight", "2025-05-19"), _record("a2", "Stay Tonight", "2023-01-01")]
        item = _scan(path, records, FakeApi(search=[]))
        self.assertEqual(item["status"], "ambiguous")
        self.assertEqual([c["video_id"] for c in item["choices"]][:2], ["a1", "a2"])


if __name__ == "__main__":
    unittest.main()
