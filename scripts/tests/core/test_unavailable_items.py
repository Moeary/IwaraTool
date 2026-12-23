"""A video downloaded before its author made it private is both "downloaded" and "unavailable" (#56)."""
from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest import mock

from app.core.download.listing_preview import HAVE_FILE, HAVE_HISTORY
from app.core.download.staging import STAGE_READY, STAGE_SKIP, STAGE_UNAVAILABLE, stage_verdict
from app.presentation.subscription.item_queries import downloadable_ids, filter_items, item_state, item_unavailable

PRIVATE = {"download_state": "unavailable", "download_reason": "Private video."}
HERE = {"downloaded": True, "download_file_exists": True}
ITEMS = [
    {"video_id": "kept", **HERE, **PRIVATE},
    {"video_id": "nas", "downloaded": True, "download_remote": True, **PRIVATE},
    {"video_id": "moved", "downloaded": True, **PRIVATE},
    {"video_id": "never", "is_new": 1, "queued": True, **PRIVATE},
    {"video_id": "plain", **HERE},
    {"video_id": "gone", "downloaded": True},
    {"video_id": "fresh", "is_new": 1},
]


class ItemTests(unittest.TestCase):
    def shown(self, mode: str) -> list[str]:
        return [item["video_id"] for item in filter_items(ITEMS, mode)]

    def test_a_copy_is_told_first_and_the_rest_besides(self):
        self.assertEqual({i["video_id"]: item_state(i) for i in ITEMS}, {
            "kept": "downloaded", "nas": "remote", "moved": "moved", "never": "unavailable", "plain": "downloaded",
            "gone": "moved", "fresh": "new"})
        self.assertEqual([i["video_id"] for i in ITEMS if item_unavailable(i)], ["kept", "nas", "moved", "never"])

    def test_both_filters_find_it(self):
        self.assertEqual(self.shown("downloaded"), ["kept", "nas", "plain"])
        self.assertEqual(self.shown("unavailable"), ["kept", "nas", "moved", "never"])
        self.assertEqual(self.shown("moved"), ["moved", "gone"])
        self.assertEqual(self.shown("ready"), ["fresh"])

    def test_what_the_site_does_not_give_is_never_queued(self):
        self.assertEqual(downloadable_ids(ITEMS), ["gone", "fresh"])  # "moved" could not come back
        self.assertEqual(downloadable_ids(ITEMS, only_new=True), ["fresh"])


class WaitingListTests(unittest.TestCase):
    def test_the_reason_names_the_copy_too(self):
        verdict, reason = stage_verdict({"unavailable": "Private video.", "have": HAVE_FILE, "have_detail": "/v/a.mp4"})
        self.assertEqual(verdict, STAGE_UNAVAILABLE)  # letting it through by hand would only fail
        self.assertIn("Private video.", reason)
        self.assertIn("/v/a.mp4", reason)
        self.assertEqual(stage_verdict({"unavailable": "Private video."}), (STAGE_UNAVAILABLE, "Private video."))

    def test_the_other_verdicts_stay(self):
        verdict, reason = stage_verdict({"have": HAVE_HISTORY, "have_detail": "2026-01-02"})
        self.assertEqual(verdict, STAGE_SKIP)
        self.assertIn("2026-01-02", reason)
        self.assertEqual(stage_verdict({"matches": False})[0], STAGE_SKIP)
        self.assertEqual(stage_verdict({"matches": True}), (STAGE_READY, ""))


class AssistantTests(unittest.TestCase):
    def listed(self, state: str) -> dict[str, tuple]:
        from app.mcp import host, registry, tools  # noqa: F401  (registers the tools)

        manager = SimpleNamespace(subscriptions=SimpleNamespace(list_sources=lambda: []),
                                  get_subscription_items=lambda _source: [dict(i) for i in ITEMS])
        with mock.patch.object(host, "local_manager", lambda: manager):
            ok, answer = registry.call("list_subscription_videos", {"state": state})
        self.assertTrue(ok, answer)
        return {row["id"]: (row["state"], row.get("unavailable", False)) for row in answer["items"]}

    def test_an_assistant_reads_both(self):
        self.assertEqual(self.listed("downloaded"), {
            "kept": ("downloaded", True), "nas": ("remote", True), "moved": ("moved", True), "plain": ("downloaded", False),
            "gone": ("moved", False)})
        self.assertEqual(set(self.listed("unavailable")), {"kept", "nas", "moved", "never"})
        self.assertEqual(set(self.listed("not_downloaded")), {"gone", "fresh"})
        self.assertEqual(len(self.listed("all")), len(ITEMS))


if __name__ == "__main__":
    unittest.main()
