from __future__ import annotations

import unittest

from app.core.rules import default_rule_payload
from app.core.subscription.automation import matches_rule_video
from app.i18n import pinned_language


class SubscriptionAutomationRuleTests(unittest.TestCase):
    def setUp(self):
        self.video = {
            "title": "MMD Dance Showcase",
            "numLikes": 120,
            "numViews": 5000,
            "createdAt": "2026-08-01T12:00:00.000Z",
            "tags": [{"id": "mmd"}, {"id": "dance"}],
        }

    def test_rule_accepts_matching_metadata(self):
        payload = default_rule_payload()
        payload.update(
            {
                "filter_enabled": True,
                "filter_min_likes_enabled": True,
                "filter_min_likes": 100,
                "filter_include_tags_enabled": True,
                "filter_include_tags": "mmd",
                "title_include": "showcase",
            }
        )
        passed, reason = matches_rule_video(self.video, payload)
        self.assertTrue(passed, reason)

    def test_rule_rejects_excluded_title(self):
        payload = default_rule_payload()
        payload["title_exclude"] = "dance"
        passed, reason = matches_rule_video(self.video, payload)
        self.assertFalse(passed)
        self.assertTrue(any(token in reason for token in ("exclude", "排除", "除外")))

    def test_rule_rejects_low_metrics_and_wrong_date(self):
        payload = default_rule_payload()
        payload.update(
            {
                "filter_enabled": True,
                "filter_min_views_enabled": True,
                "filter_min_views": 6000,
            }
        )
        passed, reason = matches_rule_video(self.video, payload)
        self.assertFalse(passed)
        self.assertIn("5000", reason)
        self.assertIn("6000", reason)

    def test_the_reason_is_in_the_users_language(self):
        limits = {"filter_enabled": True, "filter_min_likes": 9_000_000, "filter_min_views": 9_000_000,
                  "filter_start_date": "2999-01-01", "filter_include_tags": "没有", "filter_exclude_tags": "mmd",
                  "title_include": "没有", "title_exclude": "dance"}
        switches = ("filter_min_likes", "filter_min_views", "filter_date", "filter_include_tags", "filter_exclude_tags")
        for language, foreign in (("zh", "[A-Za-z]{4,}"), ("en", "[\u3040-\u9fff]{3,}")):
            for name in (*switches, "title_include", "title_exclude"):
                payload = {**default_rule_payload(), **limits, **{f"{key}_enabled": key == name for key in switches}}
                payload.update({key: "" for key in ("title_include", "title_exclude") if key != name})
                with self.subTest(language=language, rule=name), pinned_language(language):
                    passed, reason = matches_rule_video(self.video, payload)
                    self.assertFalse(passed)
                    self.assertNotRegex(reason.replace("dance", ""), foreign)


if __name__ == "__main__":
    unittest.main()
