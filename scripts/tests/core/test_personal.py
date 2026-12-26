"""Offline checks of the two account APIs and the boundaries around private lists."""
from __future__ import annotations

import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import requests

from app.config import app_config
from app.core import hanime1 as h, site
from app.core.api.listings import ListingApiMixin
from app.core.hanime1 import social
from app.core.hanime1.account import Account, COOKIE, credentials, session_value, stored_form
from app.core.hanime1.parsing import parse_search
from app.core.html_dom import _parse_tree
from app.core.search.personal import iwara_likes

KEY = "hanime1-47"
ME = '<a href="https://hanime1.me/user/21/edit">Profile</a>'
PROFILE = ME + '<input name="name" value="Cloud"><input name="email" value="private@example.invalid">'
GUEST = '<a href="/user/21">Creator</a><a href="/login">Login</a>'
CSRF = "form-field-test"
OPTION = '<label><input id="88" class="playlist-checkbox" {selected}><span>My list</span><img src="/private.png"></label>'
CARD = """<div class="video-item-container">
    <a class="video-link" href="/watch?v=47"></a><div class="title">Sky</div>
    <span class="duration">01:30</span><span class="subtitle"><a>Studio</a></span></div>"""
SMALL = """<a href="/watch?v=49"><div class="home-rows-videos-div">
    <img src="//img.hanime1.me/49.jpg"><span class="home-rows-videos-title">Ocean</span></div></a>"""
INDEX = """<div class="video-item-container"><a class="video-link" href="/playlist?list=p-110_1"></a>
    <span class="title">Private</span></div>"""
LIST = """<div class="video-playlist-wrapper"><div class="playlist-hover-wrap"><div class="playlist-video-card">
    <div class="video-title"><a href="/watch?v=47&amp;list=p-110_1">Sky</a></div>
    <div class="duration">01:30</div><div class="meta-author"><a>Studio</a></div></div></div></div>"""
NEXT = '<ul class="pagination"><li><a href="?page=2">Next</a></li></ul>'
ARTIST = """<div class="subscriptions-artist-card artist-option">
    <span class="card-mobile-title search-artist-title">Studio</span></div>"""


def form(*, following=False, selected=False, artist="32", extra=""):
    checked = "checked" if selected else ""
    return ME + f"""
    <meta name="csrf-token" content="{CSRF}">
    <meta property="og:url" content="https://hanime1.me/watch?v=47">
    <form id="video-save-form"><input name="playlist-video-id" value="47">
      <label><input id="save" class="playlist-checkbox" {checked}><span>Later</span></label>
      {OPTION.format(selected=checked)}{extra}</form>
    <form id="video-subscribe-form"><input name="subscribe-user-id" value="21">
      <input name="subscribe-artist-id" value="{artist}">
      <input name="subscribe-status" value="{'1' if following else ''}"></form>"""


def response(body="", status=200, *, location="", rotate=""):
    result = requests.Response()
    result.status_code = status
    result._content = body.encode()
    result._content_consumed = True
    if location:
        result.headers["Location"] = location
    if rotate:
        result.cookies.set(COOKIE, rotate, domain=".hanimeone.me", path="/")
    return result


class FormTests(unittest.TestCase):
    def test_single_value_only(self):
        self.assertEqual(session_value(" hanime1_session=mock%3Dcookie "), "mock%3Dcookie")
        for value in ("", "Cookie: demo=value", "a=b; c=d", "guest=name-value", "abc\ndefgh", "xx", "x" * 9000):
            with self.subTest(length=len(value)), self.assertRaises(h.HanimeError) as error:
                Account(value)
            self.assertNotIn("name-value", str(error.exception))

    def test_login_cookies_from_pairs_or_a_cookie_header(self):
        remember = "remember_web_59ba36addc2b2f9401580f014c7f58ea4e30989d"
        header = f"Cookie: _ga=GA1.private; {COOKIE}=sess%3Done; {remember}=long-lived%3D; XSRF-TOKEN=form-token"
        self.assertEqual(credentials(header), {COOKIE: "sess%3Done", remember: "long-lived%3D"})
        self.assertEqual(credentials(f"{remember}=only-remember"), {remember: "only-remember"})
        self.assertEqual(credentials(f"cookie: {COOKIE}=lone-session"), {COOKIE: "lone-session"})
        self.assertEqual(credentials(f"COOKIE: {remember}=long-lived"), {remember: "long-lived"})
        self.assertEqual(credentials("bare-session-value"), {COOKIE: "bare-session-value"})
        stored = stored_form(credentials(header))
        self.assertEqual(stored, f"{COOKIE}=sess%3Done; {remember}=long-lived%3D")
        self.assertNotIn("GA1", stored)
        self.assertEqual(credentials(stored), credentials(header))
        self.assertEqual(stored_form({COOKIE: "bare-session-value"}), "bare-session-value")
        for value in ("_ga=GA1.private; theme=dark", "remember_web_xyz=bad-name-value", f"{COOKIE}=bad value;"):
            with self.subTest(value=value), self.assertRaises(h.HanimeError) as error:
                credentials(value)
            self.assertNotIn("private", str(error.exception))

    def test_account_markers_do_not_accept_author_links_and_reject_conflicts(self):
        for fixture in (GUEST, ME.replace("hanime1.me", "other.invalid"), ME.replace("/21/", "/0/"),
                        ME + '<meta name="current-user-id" content="45">'):
            self.assertFalse(social.identity(_parse_tree(fixture)))
        self.assertEqual(social.identity(_parse_tree(ME)), "21")
        self.assertEqual(social.account_name(_parse_tree(PROFILE)), "Cloud")

    def test_native_options_are_labels_not_numeric_urls(self):
        parsed = social.watch_form(_parse_tree(form(following=True, selected=True)), KEY, "21")
        self.assertTrue(parsed.actions.following)
        self.assertEqual(parsed.actions.artist, "32")
        self.assertTrue(parsed.actions.option("save").selected)
        self.assertEqual(parsed.actions.option("88"), social.SaveOption("88", "My list", True, True))
        self.assertEqual((parsed.csrf, parsed.subscribe_csrf), (CSRF, CSRF))
        self.assertNotIn(CSRF, repr(parsed))
        self.assertFalse(social.watch_form(_parse_tree(form(artist="21")), KEY, "21").actions.artist)
        with self.assertRaises(h.HanimeError):
            social.watch_form(_parse_tree(form()), "hanime1-111", "21")

    def test_watch_wrappers_need_a_known_video_and_ignore_unrelated_checkboxes(self):
        header = f'<meta property="og:url" content="{h.watch_url(KEY)}">'
        boxes = """
            <input name="like-user-id" value="21">
            <div id="playlist-save-checkbox"><input type="checkbox" id="save" checked></div>
            <div class="playlist-checkbox-wrapper"><input type="checkbox" id="54">
                <span>Day &amp; Night</span><img src="/private.png"></div>
            <input type="checkbox" class="playlist-checkbox" id="41" checked>
            <div class="playlist-checkbox-wrapper"><input type="hidden" id="42">
                <input type="checkbox" id="43" disabled></div>"""
        doc = _parse_tree(header + boxes)
        user = social.require_identity(doc)
        self.assertEqual(user, "21")
        self.assertEqual(social.watch_form(doc, KEY, user).actions.options, (
            social.SaveOption("save", "save", True), social.SaveOption("54", "Day & Night", False, True)))
        self.assertFalse(social.watch_form(_parse_tree(boxes), KEY, user).actions.options)
        for extra in ('<input name="playlist-video-id" value="42">',
                      '<div id="playlist-save-checkbox"><input type="checkbox" id="save"></div>'):
            with self.subTest(extra=extra), self.assertRaises(h.HanimeError):
                social.watch_form(_parse_tree(header + boxes + extra), KEY, user)

    def test_follow_placeholder_needs_verified_identity_and_known_status(self):
        template = form().replace('name="subscribe-user-id" value="21"', 'name="subscribe-user-id" value="0"')
        doc = _parse_tree(template)
        self.assertEqual(social.require_identity(doc, "21"), "21")
        self.assertEqual(social.watch_form(doc, KEY, "21").actions.artist, "32")
        with self.assertRaises(social.SignInRequired):
            social.watch_form(doc, KEY, "")
        unknown = _parse_tree(template.replace("subscribe-status", "unexpected"))
        self.assertFalse(social.watch_form(unknown, KEY, "21").actions.artist)

    def test_native_page_structures_ignore_recommendations_and_merge_duplicates(self):
        items = f'<div class="search-rows-wrapper">{CARD}{SMALL}{CARD}</div>'
        doc = _parse_tree(ME + ARTIST * 2 + items + CARD.replace("47", "48") + NEXT)
        result = social.collection(doc, 0, subscriptions=True)
        self.assertEqual(result.creators, ("Studio",))
        self.assertEqual([v.video_id for v in result.videos], [KEY, "hanime1-49"])
        self.assertEqual([v.source_kind for v in result.videos], [h.SOURCE] * 2)
        self.assertEqual((result.videos[0].author_name, result.videos[0].duration), ("Studio", 90))
        self.assertEqual(result.next_page, 1)
        self.assertEqual(parse_search(items, 0).videos, result.videos)
        other = social.collection(_parse_tree(LIST + SMALL), 0, playlist=True)
        self.assertEqual([(v.video_id, v.title) for v in other.videos], [(KEY, "Sky")])
        self.assertIsNone(other.videos[0].like_count, "a playlist does not tell the likes: not \"0 likes\"")
        self.assertIsNone(other.next_page)

    def test_playlist_destinations_are_checked(self):
        lists = social.playlists(_parse_tree(INDEX + INDEX.replace("p-110_1", "../other")
                                              + INDEX.replace("/playlist", "https://bad.invalid/playlist")))
        self.assertEqual(lists, (("p-110_1", "Private"),))
        later = social.collection(_parse_tree('<a href="/watch?v=3"><img alt="Title"></a>'), 0)
        self.assertEqual(later.videos[0].video_id, "hanime1-3")


class AccountTests(unittest.TestCase):
    def setUp(self):
        for p in (patch("app.core.hanime1.account.enabled", return_value=True),
                  patch.object(app_config, "get_ui_value", return_value="all"),
                  patch.object(type(app_config), "api_proxy_enabled", False)):
            p.start()
            self.addCleanup(p.stop)
        self.user = Account("test-session")
        self.addCleanup(self.user.close)
        self.http = Mock()
        self.user._http.request = self.http

    def login(self):
        self.http.side_effect = [response(ME, rotate="rotated-test"), response(PROFILE)]
        self.user.verify()
        self.assertTrue(self.user.active)
        self.assertEqual((self.user.name, self.user.user_id), ("Cloud", "21"))
        self.assertEqual(self.user.for_storage(), "rotated-test")
        self.assertNotIn("rotated-test", repr(self.user))
        self.assertFalse(self.user._http.trust_env)
        for i, call in enumerate(self.http.call_args_list):
            self.assertEqual(call.args[0], "GET")
            self.assertTrue(call.args[1].startswith("https://hanimeone.me/"))
            self.assertFalse(call.kwargs["allow_redirects"])
            self.assertNotIn("Authorization", call.kwargs["headers"])
            self.assertEqual(call.kwargs["cookies"], {COOKIE: ("rotated-test" if i else "test-session")})
        self.http.reset_mock(side_effect=True)

    def test_remember_cookie_is_sent_rotated_and_stored(self):
        remember = "remember_web_59ba36addc2b2f9401580f014c7f58ea4e30989d"
        user = Account(f"{COOKIE}=old-session; {remember}=long-lived")
        self.addCleanup(user.close)
        user._http.request = self.http
        renewed = response(ME, rotate="new-session")
        renewed.cookies.set(remember, "renewed-long", domain="hanimeone.me", path="/")
        renewed.cookies.set(remember, "elsewhere-long", domain="other.invalid", path="/")
        self.http.side_effect = [renewed, response(PROFILE)]
        user.verify()
        first, second = self.http.call_args_list
        self.assertEqual(first.kwargs["cookies"], {COOKIE: "old-session", remember: "long-lived"})
        self.assertEqual(second.kwargs["cookies"], {COOKIE: "new-session", remember: "renewed-long"})
        self.assertEqual(user.for_storage(), f"{COOKIE}=new-session; {remember}=renewed-long")

    def test_guest_and_other_profile_are_not_accepted(self):
        self.http.side_effect = [response(GUEST), response(ME), response(PROFILE.replace("/21/", "/22/"))]
        for _ in range(2):
            with self.assertRaises(social.SignInRequired):
                self.user.verify()
            self.assertFalse(self.user.active)
        with self.assertRaises(social.SignInRequired):
            self.user.feed("saves")

    def test_blocked_or_off_site_never_gets_session(self):
        with patch.object(app_config, "get_ui_value", return_value="general"), self.assertRaises(h.HanimeError):
            self.user.verify()
        with patch("app.core.hanime1.account.enabled", return_value=False), self.assertRaises(h.HanimeError):
            self.user.verify()
        for path in ("https://bad.invalid", "//bad.invalid", "/watch?token=secret", "/../user/5", "/user/42/edit/.."):
            with self.assertRaises(h.HanimeError):
                self.user._request(path)
        self.http.assert_not_called()
        self.http.side_effect = [response("", 302, location="https://bad.invalid/next")]
        with self.assertRaises(h.HanimeError):
            self.user.verify()
        self.assertEqual(self.http.call_count, 1)
        self.assertFalse(self.http.call_args.kwargs["allow_redirects"])

    def test_wrong_or_stale_action_cannot_post(self):
        self.login()
        self.http.side_effect = [response(form()), response(form()), response(form(selected=True)),
                                 response(form(following=True)), response(form().replace(CSRF, ""))]
        with self.assertRaises(h.HanimeError):
            self.user.follow(KEY, "31", True)
        with self.assertRaises(h.HanimeError):
            self.user.save(KEY, "222", True)
        self.assertTrue(self.user.save(KEY, "save", True).option("save").selected)
        self.assertTrue(self.user.follow(KEY, "32", True).following)
        with self.assertRaises(h.HanimeError):
            self.user.save(KEY, "save", True)
        self.assertTrue(all(c.args[0] == "GET" for c in self.http.call_args_list))

    def test_follow_and_unfollow_check_form_then_confirm(self):
        self.login()
        for wanted in (True, False):
            self.http.reset_mock()
            self.http.side_effect = [response(form(following=not wanted)), response("{}"),
                                     response(form(following=wanted))]
            self.assertEqual(self.user.follow(KEY, "32", wanted).following, wanted)
            self.assertEqual([c.args[0] for c in self.http.call_args_list], ["GET", "POST", "GET"])
            post = self.http.call_args_list[1]
            self.assertEqual(post.args[1], h.root() + "/subscribe")
            self.assertEqual(post.kwargs["data"], {"_token": CSRF, "subscribe-user-id": "21",
                                                   "subscribe-artist-id": "32", "subscribe-status": "" if wanted else "1"})
            self.assertEqual(post.kwargs["headers"]["X-CSRF-TOKEN"], CSRF)
            self.assertEqual(post.kwargs["headers"]["Referer"], h.visit_url(h.watch_url(KEY)))

    def test_save_and_remove_use_the_native_id_and_verify_membership(self):
        self.login()
        for target, wanted in (("save", True), ("88", False)):
            self.http.reset_mock()
            self.http.side_effect = [response(form(selected=not wanted)), response("{}"), response(form(selected=wanted))]
            self.assertEqual(self.user.save(KEY, target, wanted).option(target).selected, wanted)
            post = self.http.call_args_list[1]
            self.assertEqual(post.args, ("POST", h.root() + "/save"))
            self.assertEqual(post.kwargs["data"], {"input_id": target, "video_id": "47",
                                                   "user_id": "", "is_checked": str(wanted).lower()})

    def test_create_and_save_checks_new_list_and_avoids_double_post(self):
        self.login()
        added = OPTION.replace("88", "91").format(selected="checked")
        self.http.side_effect = [response(form()), response(json.dumps({"checkbox": added})),
                                 response(form(extra=added))]
        self.assertTrue(self.user.create_playlist(KEY, "List").option("91").selected)
        self.assertEqual(self.http.call_args_list[1].kwargs["data"]["create-playlist-video-id"], "47")
        self.assertEqual(self.http.call_count, 3)
        with self.assertRaises(h.HanimeError):
            self.user.create_playlist(KEY, "\n")

    def test_lost_write_reply_recovers_only_from_the_verified_form(self):
        self.login()
        for reply in (requests.ReadTimeout("private"), response("", 204), response("1")):
            self.http.reset_mock()
            self.http.side_effect = [response(form()), reply, response(form(following=True))]
            self.assertTrue(self.user.follow(KEY, "32", True).following)
            self.assertEqual([call.args[0] for call in self.http.call_args_list], ["GET", "POST", "GET"])
        self.http.side_effect = [response(form()), requests.ConnectionError(), response(form(selected=True))]
        self.assertTrue(self.user.save(KEY, "save", True).option("save").selected)
        self.http.side_effect = [response(form()), requests.ConnectionError(), response(GUEST)]
        with self.assertRaises(social.SignInRequired):
            self.user.save(KEY, "save", True)

    def test_uncertain_playlist_creation_cannot_modify_an_existing_or_ambiguous_list(self):
        self.login()
        added = OPTION.replace("88", "91").format(selected="checked")
        for body, extra, success in (
            (requests.Timeout(), added, True),
            (response("{}"), added + added.replace("91", "93"), False),
            (response("{}"), added.replace("checked", ""), False),
            (response(json.dumps({"checkbox": OPTION.format(selected="")})), "", False),
        ):
            self.http.reset_mock()
            self.http.side_effect = [response(form()), body, response(form(extra=extra))]
            if success:
                self.assertTrue(self.user.create_playlist(KEY, "My list").option("91").selected)
            else:
                with self.assertRaises(h.HanimeError):
                    self.user.create_playlist(KEY, "My list")
            self.assertEqual([call.args[0] for call in self.http.call_args_list], ["GET", "POST", "GET"])

    def test_ambiguous_result_never_replays_or_discloses_network_messages(self):
        self.login()
        for result in (requests.Timeout("test-session"), response("test-session"), response('{"success": false}'),
                       response("{}")):
            self.http.reset_mock()
            self.http.side_effect = [response(form()), result, response(form())]
            with self.assertRaises(h.HanimeError) as error:
                self.user.save(KEY, "save", True)
            self.assertNotIn("test-session", str(error.exception))
            self.assertEqual(sum(c.args[0] == "POST" for c in self.http.call_args_list), 1)

    def test_login_expiry_and_local_close_stop_requests(self):
        self.login()
        self.http.side_effect = [response("", 302, location="/login"), response("", 419), response(GUEST)]
        for _ in range(3):
            with self.assertRaises(social.SignInRequired):
                self.user.feed("saves")
        self.user.close()
        self.assertFalse(self.user.active)
        with self.assertRaises(social.SignInRequired):
            self.user.for_storage()
        with self.assertRaises(social.SignInRequired):
            self.user.actions(KEY)
        self.assertEqual(self.http.call_count, 3)

    def test_layout_change_and_403_do_not_prove_sign_out(self):
        self.login()
        self.http.side_effect = [response("<h1>Maintenance</h1>"), response("", 403), response(form()), response("", 419)]
        for call in (lambda: self.user.feed("updates"), lambda: self.user.feed("saves"),
                     lambda: self.user.save(KEY, "save", True)):
            with self.assertRaises(h.HanimeError) as error:
                call()
            self.assertNotIsInstance(error.exception, social.SignInRequired)
        self.assertEqual(self.http.call_count, 4)
        self.assertTrue(self.user.active)

    def test_multiple_playlist_pages_preserve_the_selected_list(self):
        self.login()
        self.http.side_effect = [response(ME + INDEX + NEXT), response(ME + INDEX.replace("p-110_1", "second")),
                                 response(ME + LIST)]
        result = self.user.feed("playlists", "second")
        self.assertEqual(len(result.playlists), 2)
        self.assertEqual(self.http.call_args.kwargs["params"], {"list": "second"})

    def test_list_urls_use_opaque_ids_and_keep_selection_on_later_pages(self):
        self.login()
        self.http.side_effect = [response(ME + INDEX), response(ME + LIST + NEXT),
                                 response(ME + LIST.replace("47", "48")), response(ME + CARD),
                                 response(ME + ARTIST + CARD)]
        a = self.user.feed("playlists")
        b = self.user.feed("playlists", page=a.next_page)
        self.assertEqual(a.playlists, (("p-110_1", "Private"),))
        self.assertEqual(b.videos[0].video_id, "hanime1-48")
        self.assertEqual(self.http.call_args.kwargs["params"], {"page": 2, "list": "p-110_1"})
        self.assertEqual(self.user.feed("saves").videos[0].video_id, KEY)
        self.assertEqual(self.http.call_args.args[1], h.root() + "/user/21/saves")
        self.assertEqual(self.user.feed("updates", "Studio").creators, ("Studio",))
        self.assertEqual(self.http.call_args.kwargs["params"], {"query": "Studio"})
        with self.assertRaises(h.HanimeError):
            self.user.feed("playlists", "../")


class IwaraLikesTests(unittest.TestCase):
    def test_likes_require_login_and_use_zero_based_pages(self):
        api = ListingApiMixin()
        api._get_json = Mock(return_value={"results": [{"video": {"id": "v"}}], "count": 100})
        rows, total, more, error = api.get_liked_videos_page()
        self.assertEqual((rows[0]["video"]["id"], total, more, error), ("v", 100, True, ""))
        call = api._get_json.call_args
        self.assertTrue(call.args[0].endswith("/favorites/videos"))
        self.assertTrue(call.kwargs["require_auth"])
        self.assertEqual(call.kwargs["params"], {"page": "0", "limit": "32"})

    def test_likes_keep_site_and_rating_skip_empty_pages_and_deleted_posts(self):
        records = [
            [{"video": None}, {"video": {"id": "a", "rating": "general", "siteId": "iwara"}},
             {"video": {"id": "b", "rating": "ecchi", "siteId": "iwara_ai"}}],
            [{"video": {"id": "c", "siteId": "iwara_ai", "rating": "general"}},
             {"id": "d", "siteId": "iwara_ai", "rating": "general"}],
        ]

        def listing(method, *, page, limit):
            self.assertEqual(site.current_site(), "ai")
            self.assertEqual((method, limit), ("get_liked_videos_page", 32))
            return records[page], 64, page == 0, ""

        result = iwara_likes(SimpleNamespace(_api_call=listing), "ai", "general", 0)
        self.assertEqual([v.video_id for v in result.videos], ["c", "d"])
        self.assertTrue(all(v.raw["liked"] for v in result.videos))
        self.assertIsNone(result.next_page)

    def test_likes_errors_hide_backend_diagnostics(self):
        manager = SimpleNamespace(_api_call=Mock(return_value=([], None, False, "mock-secret")))
        with self.assertRaises(RuntimeError) as error:
            iwara_likes(manager, "tv", "all", 0)
        self.assertNotIn("mock-secret", str(error.exception))
