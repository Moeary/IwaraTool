"""Hanime1 catalog, search, page parsing and HTTP error handling."""
from __future__ import annotations

import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from app.config import app_config
from app.core import hanime1 as h
from app.core import site
from app.core.download.url_intake import normalized_link
from app.core.hanime1 import client, parsing
from app.core.hanime1.catalog import MAX_TAGS, Refinements
from app.core.repair.matching import parse_manual_video_link
from app.core.search.models import SearchFilters
from app.core.search.service import run_search
from app.presentation.clipboard_links import copied_link
from app.presentation.media.cards import video_card
from scripts.tests.core.hanime_fixtures import ALT, COVER, DETAIL, DOWNLOAD, FILE, FORM, KEY, SEARCH, URL


class PageTests(unittest.TestCase):
    def test_public_creator_search_only_returns_exact_credits_and_never_follows_links(self):
        from scripts.tests.core.hanime_fixtures import card

        other = card("/watch?v=151", "Creator").replace("<a>Creator</a>", "<a>Creator 2</a>")
        html = SEARCH.replace('<div class="search-rows-wrapper">', '<div class="search-rows-wrapper">' + other)
        with patch.object(client, "_page", return_value=html) as get:
            result = client.creator_videos(" Creator ", 0)
            self.assertEqual([v.video_id for v in result.videos], [KEY, "hanime1-99"])
            self.assertEqual(result.next_page, 1)
            self.assertFalse(client.creator_videos("", 0).videos)
            get.assert_called_once_with("/search", {"page": 1, "sort": h.SORTS["date"], "query": "Creator"})
            other = client.creator_videos(URL, 1)
            get.assert_called_with("/search", {"page": 2, "sort": h.SORTS["date"], "query": URL})
            self.assertFalse(other.videos)
            self.assertEqual(other.next_page, 2)

    def test_strict_links_and_identity(self):
        for link in (URL, "http://www.hanime1.me/download?f=1&v=42#extra"):
            self.assertEqual(h.key_from_url(link), KEY)
            self.assertEqual(parse_manual_video_link(link), (KEY, ""))
        self.assertEqual(h.native_id(KEY), "42")
        self.assertEqual(site.video_url(KEY, "ai"), URL)
        self.assertIn("iwara.ai/video/42", site.video_url("42", "ai"))
        for value in ("42", "/watch?v=42", URL + "&v=8", URL + "x", "https://hanime1.me/watch?v=0",
                      "https://hanime1.me.example/watch?v=42", "https://user@hanime1.me/watch?v=42",
                      "https://hanime1.me:7777/watch?v=42", "https://hanime1.me/search?v=42"):
            self.assertEqual(h.key_from_url(value), "", value)
        self.assertEqual(h.filename_key("2026_Name_hanime1-42_1080"), KEY)
        self.assertEqual(h.filename_key("hanime1-42x"), "")
        self.assertEqual(h.filename_key("hanime1-42_hanime1-5"), "")

    def test_media_allowlist(self):
        self.assertEqual(h.media_url(FILE, video=True), FILE)
        self.assertEqual(h.media_url("//img.hanime1.me/art.jpg"), "https://img.hanime1.me/art.jpg")
        for value in ("file:///video.mp4", "http://hembed.com/a.mp4", "https://otherhembed.com/a.mp4",
                      "https://a.hembed.com:44/a.mp4", "https://a@hembed.com/v.mp4", COVER,
                      "https://hembed.com.evil.invalid/1.mp4", "https://127.0.0.1/v.mp4"):
            self.assertFalse(h.media_url(value, video=True), value)

    def test_search_pagination_and_card_fields(self):
        result = parsing.parse_search(SEARCH, 0)
        self.assertEqual([v.video_id for v in result.videos], [KEY, "hanime1-99"])
        video = result.videos[0]
        self.assertEqual((video.source_kind, video.source_url, video.download_video_id), ("hanime1", URL, KEY))
        self.assertEqual((video.title, video.duration, video.author_name, video.views), ("A & B", 3723, "Creator", 12000))
        self.assertEqual(video.thumbnail_url, COVER)
        self.assertEqual((video.approval_percent, video.likes, video.published_ago), (97, 0, "2個月前"))
        self.assertIn("97%", video_card(video).meta)
        self.assertEqual(video_card(video).subtitle, "Creator")
        self.assertIsNone(parsing.parse_search(SEARCH.replace("97%", "101%"), 0).videos[0].approval_percent)
        self.assertEqual((result.has_more, result.next_page, result.last_page), (True, 1, 8))
        self.assertFalse(parsing.parse_search(SEARCH, 8).has_more)

    def test_empty_result_is_distinct_from_changed_layout_or_challenge(self):
        self.assertEqual(parsing.parse_search('<div class="search-rows-wrapper"></div>', 0).videos, [])
        for fragment in ("<html>verification required</html>",
                         '<div class="search-rows-wrapper"><a href="/watch?v=1">changed</a></div>'):
            with self.assertRaises(h.HanimeError):
                parsing.parse_search(fragment, 0)
        with self.assertRaises(h.HanimeError):
            parsing.parse_detail(DETAIL, "hanime1-80")
        with self.assertRaises(h.HanimeError):
            parsing.parse_detail("<html></html>", KEY)

    def test_native_filters_and_reuse_of_form_without_an_additional_request(self):
        filters = Refinements(("中文字幕", " 音樂 ", "音樂"), True, "2025 年 2 月", "10 分鐘 +")
        with patch.object(client, "_page", return_value=FORM + SEARCH) as page, \
                patch.object(client, "_catalog", (0, ())), patch.object(client, "enabled", return_value=True):
            client.search(SearchFilters(genre="MMD", sort="watching", hanime=filters), 1)
            self.assertEqual(client.tag_groups(), (("属性", ("中文字幕", "音樂")), ("场景", ("教室",))))
            page.assert_called_once_with("/search", {"genre": "MMD", "sort": "他們在看", "tags[]": ["中文字幕", "音樂"],
                                                    "broad": "on", "date": "2025 年 2 月", "duration": "10 分鐘 +",
                                                    "page": 2})
            with patch.object(client, "enabled", return_value=False), self.assertRaises(h.HanimeError):
                client.tag_groups()
            page.assert_called_once()

    def test_catalog_retries_after_failure_and_ignores_invalid_conditions(self):
        with patch.object(client, "_page", side_effect=[SEARCH, FORM]) as page, \
                patch.object(client, "_catalog", (0, ())), patch.object(client, "enabled", return_value=True):
            with self.assertRaises(h.HanimeError):
                client.tag_groups()
            self.assertEqual(len(client.tag_groups()), 2)
            self.assertEqual(page.call_count, 2)
        for invalid in ("1989 年", "2025 年 0 月", "2025 年 13 月", "9999 年", "yesterday"):
            self.assertEqual(Refinements(("", "a\nb", "x" * 65), True, invalid, "90 minutes").params(), {})
        self.assertEqual(len(Refinements(tuple(map(str, range(400)))).tags), MAX_TAGS)
        self.assertEqual(Refinements(("B", "B", "A"), False, "1990 年").params(),
                         {"tags[]": ["B", "A"], "date": "1990 年"})

    def test_detail_playlist_related_and_stable_fields(self):
        d = parsing.parse_detail(DETAIL, KEY)
        self.assertEqual(d.video.tags, ("MMD",))
        self.assertEqual((d.video.published_at, d.video.views, d.video.likes), ("2026-01-02", 9012, 123))
        self.assertEqual(d.body, "A description")
        self.assertEqual([v.video_id for v in d.series], ["hanime1-43"])
        self.assertEqual([v.video_id for v in d.related], ["hanime1-48"])
        self.assertEqual(d.sources, {"1080": FILE, "480": ALT})
        self.assertNotIn("signature=", json.dumps(d.metadata()))
        self.assertEqual(d.metadata()["source_url"], URL)
        self.assertEqual(d.metadata()["file"], {"duration": 3723})

    def test_stream_reads_lazy_player_sources(self):
        html = f"""
        <div id="shareBtn-title">Film</div>
        <video id="player">
          <source data-src="{FILE}" type="video/mp4" size="1080">
          <source data-src="https://ads.invalid/video.mp4" size="2160">
          <source data-src="{ALT}" size="480">
        </video>"""
        with patch.object(client, "_page", return_value=html):
            self.assertEqual(client.stream(KEY, "Source"), (FILE, "1080", "Film", ("1080", "480")))
        fallback = html.replace(f'data-src="{ALT}"', f'data-src="{COVER}" src="{ALT}"')
        self.assertEqual(parsing.parse_detail(fallback, KEY).sources["480"], ALT)

    def test_choose_an_actual_offered_quality(self):
        links = parsing.parse_downloads(DOWNLOAD, KEY)
        self.assertEqual(links, {"1080": FILE, "480": ALT})
        for choice in ("auto", "Source", "1080", "2160"):
            self.assertEqual(h.pick_quality(links, choice), (FILE, "1080"))
        for choice in ("720", "540", "480", "360"):
            self.assertEqual(h.pick_quality(links, choice), (ALT, "480"))
        with self.assertRaises(h.HanimeError):
            h.pick_quality({}, "Source")

    def test_opt_in_disabled_and_sfw_do_not_contact_the_site(self):
        with patch.object(type(app_config), "hanime1_enabled", False), \
                patch.object(client.web_session, "new_session") as make:
            with self.assertRaises(h.HanimeError):
                client.detail(KEY)
            self.assertIsNone(copied_link(URL))
            with self.assertRaises(ValueError):
                normalized_link(URL)
            make.assert_not_called()
        with patch.object(client, "search") as search:
            result = run_search(SearchFilters(rating="general"), "videos", 0, source=h.SOURCE, client=None)
            self.assertTrue(result.error)
            search.assert_not_called()

    @patch.object(client, "_page", return_value=SEARCH)
    def test_search_parameters_and_video_link(self, page):
        result = run_search(SearchFilters(keyword="  Q ", genre="MMD", sort="weekly"), "videos", 2,
                            source=h.SOURCE, client=None)
        self.assertFalse(result.error)
        page.assert_called_once_with("/search", {"query": "Q", "genre": "MMD", "sort": "本週排行", "page": 3})
        page.return_value = DETAIL
        self.assertEqual(client.search(SearchFilters(keyword=URL + "&tracking=1"), 0).videos[0].video_id, KEY)
        page.assert_called_with("/watch", {"v": "42"})
        with self.assertRaises(h.HanimeError):
            client.search(SearchFilters(keyword=h.ROOT + "/browse"), 0)

    def test_no_redirects_or_unexpected_content(self):
        for status, mime in ((302, "video/mp4"), (200, "text/html"), (206, "image/png")):
            response = Mock(status_code=status, headers={"Content-Type": mime})
            with patch.object(client, "_session") as session:
                session.return_value.get.return_value = response
                with self.assertRaises(h.HanimeError):
                    client.fetch_media(KEY, FILE, video=True)
            response.close.assert_called_once()

    def test_verification_response_is_not_an_empty_page_or_a_retry(self):
        with patch.object(client, "_session") as session:
            session.return_value.get.return_value.__enter__.return_value = SimpleNamespace(status_code=403, headers={})
            with self.assertRaises(h.HanimeError) as caught:
                client.detail(KEY)
            self.assertIn("Hanime1", str(caught.exception))
            session.return_value.get.assert_called_once()
            self.assertFalse(session.return_value.get.call_args.kwargs["allow_redirects"])


_COMMENT = """<div id="comment-start"><div class="comment-item-block" data-comment-id="357520">
<a><img class="img-circle" src="https://vdownload.hembed.com/image/avatar/1746923-Y.png?secure=a,1"></a>
<div class="report-btn-wrapper"><div class="comment-index-text"><a>Rin&nbsp;&nbsp;<span>8個月前</span></a></div>
<div class="comment-index-text">Nice <b>work</b></div>
<span data-reportable-id="357520" data-reportable-type="comment">more_vert</span></div>
<div id="comment-like-form-wrapper"><div><span class="material-icons-outlined">thumb_up</span><span>175</span></div>
<div class="load-replies-btn" data-commentid="357520"><span class="material-icons">arrow_drop_down</span>
<span class="reply-btn-text">查看</span> 4 則回覆</div></div></div>
<div class="comment-item-block" data-comment-id="x"><div class="comment-index-text"><a>Bad</a></div></div></div>
<div id="comment-scroll-sentinel" data-foreign-id="1" data-type="video" data-next-offset="100" data-has-more="1"></div>"""

_REPLIES = """<div id="reply-start-357520"><div class="report-btn-wrapper"><a>
<img class="img-circle" src="https://ads.example/x.png"></a>
<div class="comment-index-text"><a>gouzi&nbsp;&nbsp;<span>6個月前</span></a></div>
<div class="comment-index-text">Reply text</div>
<span data-reportable-id="205754" data-reportable-type="reply">more_vert</span></div>
<div><div><span class="material-icons-outlined">thumb_up</span><span>26</span></div></div></div>"""


class CommentTests(unittest.TestCase):
    def test_comments_and_the_next_offset(self):
        batch = parsing.parse_comments(_COMMENT)
        self.assertEqual(batch.next_offset, 100)
        comment, = batch.comments  # the one without a numeric id is dropped
        self.assertEqual((comment.id, comment.author, comment.when, comment.body), ("357520", "Rin", "8個月前",
                                                                                    "Nice work"))
        self.assertEqual((comment.likes, comment.replies), (175, 4))
        self.assertTrue(comment.avatar.startswith("https://vdownload.hembed.com/image/avatar/"))
        self.assertIsNone(parsing.parse_comments(_COMMENT.replace('data-has-more="1"', 'data-has-more="0"')).next_offset)

    def test_replies_keep_only_the_site_media(self):
        reply, = parsing.parse_replies(_REPLIES)
        self.assertEqual((reply.id, reply.author, reply.body, reply.likes), ("205754", "gouzi", "Reply text", 26))
        self.assertEqual(reply.avatar, "")  # not a Hanime1 media host

    def test_count_on_the_watch_page(self):
        self.assertEqual(parsing.comment_count('<span id="tab-comments-count" style="x">1,110</span>'), 1110)
        self.assertIsNone(parsing.comment_count("<p></p>"))

    def test_the_view_caches_one_avatar_per_user(self):
        from app.presentation.media.comments import hanime_comment_view

        view = hanime_comment_view(parsing.parse_comments(_COMMENT).comments[0])
        self.assertEqual(view.avatar_key, "hanime1-1746923")
        self.assertIn("175", view.meta)
