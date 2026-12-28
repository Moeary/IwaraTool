"""Cover preference and fallback: local synthetic records only."""
import unittest
from unittest.mock import patch

from app.core.search.models import SearchVideo
from app.core.search.normalize import normalize_playlist
from app.presentation.media import cards, cover_quality as quality

PREVIEW = "https://example.invalid/small.png"
FULL = "https://example.invalid/full.png"


class CoverQualityTests(unittest.TestCase):
    def test_preference_is_off_by_default_and_saved(self):
        with patch.object(quality.app_config, "get_ui_flag", return_value=False) as read:
            self.assertFalse(quality.prefer_full_covers())
            read.assert_called_once_with(quality.PREFER_FULL_COVERS_KEY, False)
        with patch.object(quality.app_config, "set_ui_value") as write:
            quality.set_prefer_full_covers(True)
            write.assert_called_once_with(quality.PREFER_FULL_COVERS_KEY, True)

    def test_existing_card_obeys_current_setting(self):
        card = cards.video_card(SearchVideo("asmr:123", "Fixture", source_kind="asmr",
                                           thumbnail_url=PREVIEW, raw={"asmr": {"cover": FULL}}))
        with patch.object(quality, "prefer_full_covers", return_value=False):
            self.assertEqual(card.display_cover, (PREVIEW, ""))
        with patch.object(quality, "prefer_full_covers", return_value=True):
            self.assertEqual(card.display_cover, (FULL, PREVIEW))

    def test_original_video_thumbnail_is_used_when_enabled(self):
        url = "https://example.invalid/image/original/file/thumbnail-00.jpg"
        small = url.replace("/original/", "/thumbnail/")
        card = cards.video_card(SearchVideo("example", "Fixture", thumbnail_url=url))
        with patch.object(quality, "prefer_full_covers", return_value=False):
            self.assertEqual(card.display_cover, (small, ""))
        with patch.object(quality, "prefer_full_covers", return_value=True):
            self.assertEqual(card.display_cover, (url, small))

    def test_a_playlist_as_the_site_lists_it_has_a_full_cover_too(self):
        card = cards.playlist_card(normalize_playlist(
            {"id": "list", "title": "Fixture", "thumbnail": {"file": {"id": "file"}, "thumbnail": 3}}))
        small = "https://i.iwara.tv/image/thumbnail/file/thumbnail-03.jpg"
        with patch.object(quality, "prefer_full_covers", return_value=False):
            self.assertEqual(card.display_cover, (small, ""))
        with patch.object(quality, "prefer_full_covers", return_value=True):
            self.assertEqual(card.display_cover, (small.replace("/thumbnail/", "/original/"), small))

    def test_single_url_and_missing_thumbnail_are_safe(self):
        with patch.object(quality, "prefer_full_covers", return_value=True):
            self.assertEqual(quality.choose_cover(PREVIEW, PREVIEW), (PREVIEW, ""))
            self.assertEqual(quality.choose_cover(PREVIEW, ""), (PREVIEW, ""))
            self.assertEqual(quality.choose_cover("", FULL), (FULL, ""))
