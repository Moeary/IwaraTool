"""DLsite Play: keys and links, the account's cookie, the purchases, a work's files and searching (made-up data)."""
from __future__ import annotations

import json
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from app.config import app_config
from app.core import backup, diagnostics, dlsite, media_identity, media_sources, providers
from app.core.asmr import tree
from app.core.asmr.models import files
from app.core.dlsite import client, media, models, purchases, search
from app.core.download.url_intake import normalized_link
from app.core.search.models import SearchFilters
from core import dlsite_fixtures as made_up
from core.dlsite_fixtures import MANGA, MUSIC, OLD, SID, VOICE, Response, Site, hashed

TRACK = f"dlsite-{VOICE}-{hashed(1)}"


class KeyTests(unittest.TestCase):
    def test_keys_name_a_work_or_a_file(self):
        self.assertEqual(dlsite.work_key("rj01000001"), "dlsite-RJ01000001")
        self.assertEqual(dlsite.file_key(VOICE, hashed(1)), TRACK)
        self.assertEqual(dlsite.parse_key(TRACK), (VOICE, hashed(1)))
        self.assertEqual(dlsite.work_of(TRACK), "dlsite-" + VOICE)
        self.assertEqual(dlsite.native_key(TRACK), f"{VOICE}-{hashed(1)}")
        self.assertTrue(dlsite.is_work_key("dlsite-BJ400004"))
        for wrong in ("", "dlsite-", "RJ01000001", "asmr-1000001", "dlsite-RJ123", "dlsite-RE123456", "dlsite-RJ0100000100",
                      "dlsite-RJ01000001-abc", "x" + TRACK):
            self.assertEqual(dlsite.parse_key(wrong), ("", ""), wrong)
        self.assertEqual(dlsite.file_key(VOICE, "../" + hashed(1)), "")

    def test_links_to_play_pages_only(self):
        for url in (f"https://play.dlsite.com/work/{VOICE}", f"https://play.dlsite.com/work/{VOICE}/tree/a/b",
                    f"play.dlsite.com/work/{VOICE.lower()}?x=1", f"https://play.dlsite.com/#/work/{VOICE}"):
            self.assertEqual(dlsite.key_from_url(url), "dlsite-" + VOICE, url)
        for url in ("https://play.dlsite.com/library", "https://play.dlsite.com.example/work/" + VOICE,
                    "https://play.dlsite.com@example.com/work/" + VOICE,
                    f"https://www.dlsite.com/maniax/work/=/product_id/{VOICE}.html"):
            self.assertEqual(dlsite.key_from_url(url), "", url)
        self.assertEqual(dlsite.watch_url(TRACK), f"https://play.dlsite.com/work/{VOICE}/tree")
        self.assertEqual(dlsite.store_url(MUSIC), f"https://www.dlsite.com/pro/work/=/product_id/{MUSIC}.html")
        self.assertEqual(dlsite.store_url(VOICE, "home"), f"https://www.dlsite.com/home/work/=/product_id/{VOICE}.html")

    def test_only_the_sites_own_hosts_serve_pictures_and_files(self):
        self.assertEqual(dlsite.cover_url("//img.dlsite.jp/a.jpg"), "https://img.dlsite.jp/a.jpg")
        for wrong in ("http://img.dlsite.jp/a.jpg", "https://img.dlsite.jp.example/a.jpg", "https://x@img.dlsite.jp/a", None):
            self.assertEqual(dlsite.cover_url(wrong), "")
        self.assertEqual(dlsite.media_url("https://example.com/content/work/a"), "")
        self.assertEqual(dlsite.media_url("https://play.dl.dlsite.com/other/a"), "")

    def test_the_site_owns_its_keys_everywhere(self):
        self.assertEqual(providers.media_site(TRACK).key, "dlsite")
        self.assertEqual(media_sources.source_for(TRACK).key, "dlsite")
        self.assertIsNone(media_sources.source_for("dlsite-nothing"))
        row = {"video_id": "dlsite-" + VOICE, "source_url": dlsite.watch_url("dlsite-" + VOICE), "source_site": "dlsite"}
        self.assertEqual(media_identity.normalize_record(row)["native_id"], VOICE)


class Signed(unittest.TestCase):
    """A signed-in account on the made-up site."""

    def setUp(self):
        self.site = Site()
        self.enterContext(patch.object(type(app_config), "dlsite_enabled", True))
        for module in (client, media):
            self.enterContext(patch.object(module, "session", lambda _kind="pages": self.site))
        self.addCleanup(client.set_account, None)
        self.addCleanup(purchases._genres.clear)
        purchases._genres.clear()
        client.set_account(None)
        client.set_account(client.verify(SID))
        self.site.calls.clear()


class AccountTests(Signed):
    def test_only_the_sites_own_session_cookie_is_taken_from_pasted_text(self):
        for text in (SID, f"__DLsite_SID={SID}", f"Cookie: a=b; __DLsite_SID={SID}; play_session=x"):
            self.assertEqual(client.session_value(text), SID)
        for text in ("", "short", "play_session=" + SID, "a=b; c=d", SID + "\r\nX: y"):
            with self.assertRaises(dlsite.DlsiteError):
                client.session_value(text)

    def test_a_guests_session_is_not_a_sign_in(self):
        with self.assertRaises(dlsite.SignInRequired):
            client.verify("z" * 26)
        self.assertTrue(client.signed_in())  # the account in use is not touched by a failed attempt

    def test_the_account_never_shows_in_its_repr_or_in_reports(self):
        account = client.verify(SID)
        self.assertNotIn(SID, repr(account))
        self.assertNotIn(SID, diagnostics.redact(f"cookie {SID} sent"))
        self.assertEqual(client.Account.from_storage(account.for_storage()), account)
        for broken in ("", "[]", "{}", json.dumps({"sid": 5}), json.dumps({"sid": "a b"})):
            with self.assertRaises(dlsite.SignInRequired):
                client.Account.from_storage(broken)

    def test_an_ended_session_signs_out_and_forgets_the_library(self):
        self.assertEqual(len(purchases.library().works), 3)
        self.site.signed_in = False
        with self.assertRaises(dlsite.SignInRequired):
            purchases.library(refresh=True)
        self.assertFalse(client.signed_in())
        self.assertIsNone(purchases.loaded())

    def test_a_check_page_or_a_redirect_is_named(self):
        self.site.answers["/api/v4/content/count"] = Response(403, {}, headers={"cf-mitigated": "challenge"})
        with self.assertRaisesRegex(dlsite.DlsiteError, "browser|浏览器|ブラウザー"):
            purchases.library()
        self.site.answers["/api/v4/content/count"] = Response(302, {}, headers={"Location": "https://example.com/"})
        with self.assertRaises(dlsite.DlsiteError) as caught:
            purchases.library()
        self.assertNotIn("example.com", str(caught.exception))
        self.assertTrue(client.signed_in())

    def test_turned_off_nothing_is_asked_for(self):
        with patch.object(type(app_config), "dlsite_enabled", False):
            for ask in (purchases.library, lambda: media.open_media("https://play.dl.dlsite.com/content/work/a"),
                        lambda: client.verify(SID), lambda: client.request("GET", "/api/authorize")):
                with self.assertRaises(dlsite.DlsiteError):
                    ask()
        self.assertEqual(self.site.calls, [])

    def test_the_cookie_goes_to_the_api_only(self):
        media.read(next(n for n in files(media.tracks(VOICE)) if n.is_audio).stream_url, 100)
        for method, url, kwargs in self.site.calls:
            sent = json.dumps(kwargs, default=str)
            self.assertEqual(SID in sent, url.startswith("https://play.dlsite.com/api/"), url)
            self.assertFalse(kwargs["allow_redirects"])
        self.assertTrue(any(url.startswith("https://play.dl.dlsite.com/") for _m, url, _k in self.site.calls))

    def test_a_backup_does_not_carry_the_sign_in(self):
        kept = backup.strip_sensitive("[General]\ndlsite_enabled=true\ndlsite_remembered=true\n")
        self.assertIn("dlsite_enabled=true", kept)
        self.assertNotIn("dlsite_remembered", kept)


class PurchaseTests(Signed):
    def test_audio_works_newest_purchase_first_without_the_hidden_ones(self):
        found = purchases.library()
        self.assertEqual([work.code for work in found.works], [VOICE, MUSIC, OLD])
        self.assertEqual(found.total, 4)  # the manga counts as a purchase; the hidden work does not show at all
        asked = [code for _m, url, kwargs in self.site.calls if url.endswith("/works") for code in kwargs["json"]["worknos"]]
        self.assertEqual(sorted(asked), sorted([VOICE, MUSIC, OLD, MANGA]))
        self.assertEqual(sum(url.endswith("/works") for _m, url, _k in self.site.calls), 2)  # the site's page_limit is 2

    def test_a_works_fields(self):
        voice, music, old = purchases.library().works
        self.assertEqual((voice.title, voice.key, voice.age, voice.kind), ("雨天的图书馆", "dlsite-" + VOICE, "adult", "SOU"))
        self.assertEqual([tag.name for tag in voice.tags], ["治愈", "環境音"])
        self.assertEqual([va.name for va in voice.vas], ["青葉 みなと"])
        self.assertEqual(voice.credits, (("scenario_by", ("小川 はる",)),))
        self.assertEqual((voice.circle.name, voice.series), ("月の工房", "図書館の日々"))
        self.assertEqual(voice.release, "2026-01-02")  # dated in Japan
        self.assertEqual(voice.cover, f"https://img.dlsite.jp/modpub/images2/work/doujin/{VOICE}_img_main.jpg")
        self.assertEqual((music.adult, music.kind), (False, "MUS"))
        self.assertEqual((old.circle.name, old.release, old.adult), ("元のサークル", "", True))
        card = voice.search_video()
        self.assertEqual((card.source_kind, card.downloadable, card.slug), ("dlsite", False, VOICE))

    def test_titles_follow_the_language_without_asking_again(self):
        purchases.library()
        self.site.calls.clear()
        with patch("app.core.dlsite.purchases.current_language", return_value="ja"), \
             patch("app.core.dlsite.models.current_language", return_value="ja"):
            self.assertEqual(purchases.library().works[0].title, "雨の日の図書館")
        self.assertEqual(self.site.calls, [])

    def test_the_list_is_read_once_and_again_when_asked(self):
        purchases.library()
        count = len(self.site.calls)
        purchases.library()
        self.assertEqual(len(self.site.calls), count)
        with patch.object(purchases, "time", SimpleNamespace(monotonic=lambda: purchases._purchases.read)):
            purchases.library(refresh=True)  # within one tick of the clock, too
        self.assertGreater(len(self.site.calls), count)

    def test_two_who_ask_at_once_share_one_reading(self):
        purchases.library()
        asked, reading, answer, readers = threading.Semaphore(0), threading.Event(), threading.Event(), []
        load = purchases._load

        def slow(buyer):
            readers.append(buyer)
            reading.set()
            answer.wait(5)
            return load(buyer)

        clock = SimpleNamespace(monotonic=lambda: (asked.release(), purchases._purchases.read)[1])
        with patch.object(purchases, "_load", side_effect=slow), patch.object(purchases, "time", clock):
            both = [threading.Thread(target=purchases.library, kwargs={"refresh": True}) for _ in range(2)]
            for thread in both:
                thread.start()
                self.assertTrue(asked.acquire(timeout=5))
            self.assertTrue(reading.wait(5))
            answer.set()
            for thread in both:
                thread.join(5)
        self.assertEqual(len(readers), 1)

    def test_genres_or_hidden_works_that_do_not_load_leave_the_list_usable(self):
        self.site.answers["/api/v3/genres"] = Response(400, {})
        self.site.answers["/api/ignore"] = Response(500, {})
        works = purchases.library().works
        self.assertEqual([work.code for work in works], [made_up.HIDDEN, VOICE, MUSIC, OLD])
        self.assertEqual(works[1].tags, ())

    def test_a_work_that_was_not_bought_is_named_as_such(self):
        with self.assertRaises(dlsite.DlsiteError):
            purchases.work("RJ09999999")
        self.assertEqual(purchases.work(VOICE.lower()).code, VOICE)

    def test_broken_rows_are_dropped(self):
        for row in (None, [], {}, {"workno": "RJ1"}, {"workno": VOICE, "work_type": "GAM"}):
            self.assertIsNone(models.parse_work(row))
        work = models.parse_work({"workno": VOICE, "work_type": "SOU", "name": 5, "tags": "x", "images": [], "maker": 3,
                                  "genre_ids": {"a": 1}, "series": [], "release_date": "soon", "age": None})
        self.assertEqual((work.title, work.adult, work.cover, work.release), (VOICE, True, "", ""))


class FileTests(Signed):
    def test_the_archives_own_folder_is_left_out(self):
        nodes = media.tracks(VOICE)
        self.assertEqual([node.title for node in nodes], ["本編", "台本.txt", "cover.jpg", "movie.mp4"])
        self.assertEqual([node.path for node in files(nodes)][:3], [("本編",)] * 3)
        tracks = [node for node in files(nodes) if node.is_audio]
        self.assertEqual([(node.title, node.duration, node.size) for node in tracks],
                         [("01_雨.wav", 60.5, 850_000), ("02_夜.wav", 30.0, 850_000)])
        self.assertEqual(tracks[0].key(VOICE), TRACK)
        self.assertEqual(tracks[0].stream_url, f"{made_up.BASE}{VOICE}/optimized/{hashed(101)}.mp3?v=r2")

    def test_scrambled_pictures_and_videos_have_no_address(self):
        nodes = {node.title: node for node in files(media.tracks(VOICE))}
        self.assertEqual(nodes["cover.jpg"].stream_url, "")
        self.assertEqual((nodes["movie.mp4"].stream_url, nodes["movie.mp4"].is_audio), ("", False))
        self.assertTrue(nodes["台本.txt"].stream_url)

    def test_subtitles_are_the_tracks_own_and_in_order(self):
        nodes = media.tracks(VOICE)
        track, other = [node for node in files(nodes) if node.is_audio]
        subtitle = tree.subtitle_for(nodes, track)
        self.assertEqual(subtitle.title, "01_雨.wav.vtt")
        self.assertIsNone(tree.subtitle_for(nodes, other))
        self.assertEqual([(line.start, line.end, line.text) for line in media.subtitle_lines(subtitle)],
                         [(1200, 3400, "一行目"), (4500, 6000, "二行目 つづき")])

    def test_a_signature_is_reused_and_replaced_once_refused(self):
        url = files(media.tracks(VOICE))[0].stream_url
        self.assertEqual(self.site.signatures, 1)
        self.assertIn("Signature=made-up-1", media.signed(url))
        self.site.refuse_media = 1
        self.assertEqual(media.read(url, 100), b"mp3")
        self.assertEqual(self.site.signatures, 2)
        self.site.refuse_media = 5
        with self.assertRaises(dlsite.DlsiteError) as caught:
            media.read(url, 100)
        self.assertTrue(made_up.secret_free(str(caught.exception)))

    def test_what_one_account_was_handed_never_reaches_the_next(self):
        """The account changes while a signature, a file list or the purchases are still being read for the last one."""
        other = client.Account("b" * 26)

        def swapped(method, answered):
            """``method`` of the site: the other account takes over before the answer to ``answered`` arrives."""
            answer = getattr(self.site, method)

            def ask(*args, **kwargs):
                response = answer(*args, **kwargs)
                if args[-1].partition("?")[0].endswith(answered):
                    client.set_account(other)
                return response

            return patch.object(self.site, method, ask, create=True)

        for method, answered, read in (("request", "/sign/url", lambda: media.tracks(VOICE)),
                                       ("get", "/ziptree.json", lambda: media.tracks(VOICE)),
                                       ("request", "/content/works", purchases.library)):
            client.set_account(client.Account(SID))
            with self.subTest(answered), swapped(method, answered), self.assertRaises(dlsite.SignInRequired):
                read()
            self.assertFalse(media._signatures or media._files or purchases.loaded())
        with patch.object(client, "_account", client.Account(SID)):
            media.tracks(VOICE), purchases.library()
        client._account = other  # taken over, and what the last one read is not cleared yet
        for read in (lambda: media.tracks(VOICE), lambda: media.signed(f"{made_up.BASE}{VOICE}/a.mp3"), purchases.library):
            client._account = other
            with self.assertRaises(dlsite.SignInRequired):
                read()

    def test_a_file_larger_than_the_limit_is_not_read(self):
        url = files(media.tracks(VOICE))[0].stream_url
        self.assertEqual(media.read(url, 2), b"")

    def test_another_works_list_or_a_foreign_address_is_refused(self):
        self.assertEqual(models.parse_manifest({**made_up.MANIFEST, "workno": MUSIC}, VOICE, "x"), ())
        self.site.answers["/api/v4/download/sign/url"] = Response(data={
            "url": f"https://example.com/content/work/{VOICE}/", "params": made_up.SIGNATURE, "expires": ""})
        with self.assertRaises(dlsite.DlsiteError):
            media.tracks(VOICE)
        with self.assertRaises(dlsite.DlsiteError):
            media.open_media("https://example.com/content/work/a")

    def test_the_player_gets_a_signed_address_and_downloads_are_refused(self):
        source = media_sources.source_for(TRACK)
        url, _quality, title, _offered = source.stream(TRACK, "")
        self.assertIn("Policy=made-up-policy", url)
        self.assertEqual(title, "01_雨.wav")
        response = source.stream_fetch(TRACK)(url, headers={"Range": "bytes=0-1"})
        self.assertEqual(response.status_code, 206)
        with self.assertRaises(dlsite.DlsiteError):
            source.stream(f"dlsite-{VOICE}-{hashed(77)}", "")
        self.assertEqual(media_sources.disabled_reason([TRACK]), dlsite.online_only())
        for refused in (lambda: source.expand({"id": "dlsite-" + VOICE}), lambda: source.resolve(None, ""),
                        lambda: source.open_file(None, {}, None), lambda: source.check_available(TRACK)):
            with self.assertRaises(dlsite.DlsiteError):
                refused()
        with self.assertRaisesRegex(ValueError, dlsite.online_only()[:12]):
            normalized_link(f"https://play.dlsite.com/work/{VOICE}")

    def test_covers_are_asked_for_without_the_account(self):
        self.site.calls.clear()
        covers = media_sources.source_for(TRACK).cover_session(TRACK)
        self.assertEqual(covers.get(f"https://img.dlsite.jp/{VOICE}.jpg").content, b"picture")
        self.assertNotIn("cookies", self.site.calls[0][2])
        with self.assertRaises(dlsite.DlsiteError):
            covers.get("https://example.com/a.jpg")


class SearchTests(Signed):
    def codes(self, keyword="", scope="videos", **fields) -> list[str]:
        return [video.slug for video in search.run(SearchFilters(keyword=keyword, **fields), scope, 0).videos]

    def test_words_match_every_name_of_a_work(self):
        self.assertEqual(self.codes(), [VOICE, MUSIC, OLD])
        self.assertEqual(self.codes("図書館"), [VOICE])  # the original title, whatever language is shown
        self.assertEqual(self.codes("图书馆 小川"), [VOICE])
        self.assertEqual(self.codes("moon workshop"), [VOICE])
        self.assertEqual(self.codes("cafe"), [OLD])  # full-width letters
        self.assertEqual(self.codes(OLD.lower()), [OLD])
        self.assertEqual(self.codes("nothing like it"), [])

    def test_conditions_tags_and_the_content_filter(self):
        self.assertEqual(self.codes("$va:青葉 みなと$"), [VOICE, OLD])
        self.assertEqual(self.codes("$va:青葉 みなと$ $-circle:元のサークル$"), [VOICE])
        self.assertEqual(self.codes("$series:図書館の日々$"), [VOICE])
        self.assertEqual(self.codes("环境音, 治愈", scope="tags"), [])
        self.assertEqual(self.codes("環境音, 治愈", scope="tags"), [VOICE])
        self.assertEqual(self.codes(rating="general"), [MUSIC])
        self.assertEqual(self.codes(rating="ecchi"), [VOICE, OLD])
        self.assertEqual(self.codes(genre="MUS"), [MUSIC])

    def test_orders(self):
        self.assertEqual(self.codes(sort="release"), [VOICE, MUSIC, OLD])
        self.assertEqual(self.codes(sort="title"), [OLD, MUSIC, VOICE])
        self.assertEqual(sorted(self.codes(sort="random")), sorted([VOICE, MUSIC, OLD]))

    def test_circles_and_voice_actors_with_their_works(self):
        found = search.run(SearchFilters(keyword=""), "authors", 0)
        self.assertEqual([(a.name, a.video_count) for a in found.authors][0], ("青葉 みなと", 2))
        self.assertEqual(len(found.authors), 4)
        self.assertEqual(self.codes(found.authors[0].raw["keyword"]), [VOICE, OLD])
        only = search.run(SearchFilters(keyword="線路"), "authors", 0).authors
        self.assertEqual([a.raw["kind"] for a in only], ["circle"])

    def test_pages(self):
        with patch.object(search, "PAGE", 2):
            first = search.run(SearchFilters(sort="random", seed=1), "videos", 0)
            for seed in range(2, 9):
                search.run(SearchFilters(sort="random", seed=seed), "videos", 0)  # other searches in between
            second = search.run(SearchFilters(sort="random", seed=1), "videos", first.next_page)
        self.assertEqual((first.total, first.has_more, first.last_page), (3, True, 1))
        self.assertFalse(second.has_more)
        self.assertEqual(sorted(v.slug for v in first.videos + second.videos), sorted([VOICE, MUSIC, OLD]))

    def test_genre_completions_ask_for_nothing(self):
        self.assertEqual(search.tag_names("治"), [])
        purchases.library()
        self.site.calls.clear()
        with patch("app.presentation.preferences.current_rating", return_value="all"):
            self.assertEqual((search.tag_names("治"), search.tag_names("環")), ([("治愈", 2)], [("環境音", 2)]))
        with patch("app.presentation.preferences.current_rating", return_value="general"):  # no adult work's genres
            self.assertEqual((search.tag_names("治"), search.tag_names("環")), ([], [("環境音", 1)]))
        self.assertEqual(self.site.calls, [])


if __name__ == "__main__":
    unittest.main()
