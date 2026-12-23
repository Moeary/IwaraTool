"""A self-hosted Kikoeru server in ASMR.one's place: its address, works, files, search and sign-in."""
from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from app.config import app_config
from app.core import asmr
from app.core.asmr import client, models, search, targets
from app.core.search.models import SearchFilters

SERVER = "http://192.168.1.20:8888"
WORK = {"id": 123456, "title": "Rain sounds", "circle_id": 7, "name": "Circle", "nsfw": True,
        "release": "2024-01-02", "created_at": "2024-02-03 04:05:06", "dl_count": 3,
        "vas": [{"id": "1b2c", "name": "Aoi"}], "tags": [{"id": 46, "name": "Healing"}],
        "circle": {"id": 7, "name": "Circle"}}
GENERAL = dict(WORK, id=123457, title="Morning", nsfw=False, tags=[{"id": 9, "name": "Sleep"}])
TRACKS = [{"type": "folder", "title": "mp3", "children": [
    {"type": "audio", "hash": "123456/0", "title": "01.mp3", "duration": 60.5,
     "mediaStreamUrl": "/api/media/stream/123456/0", "mediaDownloadUrl": "/api/media/download/123456/0"},
    {"type": "text", "hash": "123456/1", "title": "01.mp3.vtt",
     "mediaStreamUrl": "/api/media/stream/123456/1", "mediaDownloadUrl": "/api/media/download/123456/1"},
]}]


def _page(*works, total=None):
    return {"works": list(works), "pagination": {"currentPage": 1, "pageSize": 12,
                                                 "totalCount": len(works) if total is None else total}}


class ServerCase(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.multiple(type(app_config), asmr_enabled=True, asmr_api_base=asmr.CUSTOM,
                                         asmr_custom_server=SERVER + "/admin"))
        self.enterContext(patch.object(asmr, "available", return_value=True))
        client.clear_cache()
        self.addCleanup(client.clear_cache)
        self.addCleanup(client._server_tokens.clear)
        self.addCleanup(client._server_holders.clear)


class AddressTests(unittest.TestCase):
    def test_a_page_of_the_server_gives_the_server(self):
        for text, expected in (("https://kiko.example/admin", "https://kiko.example"),
                               ("http://192.168.1.20:8888/", "http://192.168.1.20:8888"),
                               ("https://example.com/kikoeru/works", "https://example.com/kikoeru"),
                               ("https://kiko.example/work/123", "https://kiko.example"),
                               ("ftp://kiko.example", ""), ("http://me@kiko.example", ""), ("kiko.example", ""),
                               ("http://kiko example", "")):
            self.assertEqual(asmr.server_address(text), expected, text)

    def test_asmr_one_stays_the_default(self):
        with patch.multiple(type(app_config), asmr_api_base="", asmr_custom_server=SERVER):
            self.assertFalse(asmr.is_custom())  # an address alone does not switch
            self.assertEqual(asmr.site_name(), "ASMR.one")
            self.assertEqual(asmr.media_url("/api/media/stream/1/2"), "")


class PrefixTests(unittest.TestCase):
    def test_a_server_under_a_path_reads_its_own_work_links(self):
        with patch.multiple(type(app_config), asmr_enabled=True, asmr_api_base=asmr.CUSTOM,
                            asmr_custom_server="https://example.com/kikoeru"):
            url = asmr.watch_url(asmr.work_key(123456))
            self.assertEqual(url, "https://example.com/kikoeru/work/123456")
            self.assertEqual(asmr.key_from_url(url), asmr.work_key(123456))


class ServerTests(ServerCase):
    def test_works_take_the_servers_covers_and_names(self):
        from app.core import providers

        work = models.parse_work(WORK)
        self.assertEqual(work.cover, f"{SERVER}/api/cover/123456?type=main")
        self.assertEqual(work.thumbnail, f"{SERVER}/api/cover/123456?type=240x240")
        self.assertEqual((work.added, work.adult), ("2024-02-03", True))
        self.assertEqual(asmr.cover_url(work.cover), work.cover)
        self.assertEqual(asmr.watch_url(work.key), f"{SERVER}/work/123456")
        self.assertEqual(asmr.key_from_url(f"{SERVER}/work/123456"), work.key)
        self.assertEqual(providers.BROWSE_SITES[asmr.SOURCE].label, "Kikoeru")

    def test_files_numbered_from_zero_get_keys_and_the_servers_addresses(self):
        nodes = models.parse_tree(TRACKS)
        files = [node for node in nodes[0].children]
        self.assertEqual([node.file_id for node in files], ["1", "2"])
        self.assertEqual(files[0].key(123456), "asmr-123456-1")
        self.assertEqual(files[0].stream_url, f"{SERVER}/api/media/stream/123456/0")
        self.assertTrue(targets.allowed(files[0].download_url))  # on this network, yet the chosen server
        self.assertFalse(targets.allowed("http://192.168.1.21:8888/api/media/download/1/0"))
        self.assertEqual(asmr.media_url("http://other.example/a.mp3"), "")

    def test_files_from_the_server_carry_its_token_and_skip_the_proxy(self):
        get = Mock(return_value=Mock(status_code=200))
        sessions = {}

        def session(*, page=True, trusted=False):
            sessions["trusted"] = trusted
            return SimpleNamespace(get=get)

        client.set_server_token(SERVER, "tok", 1)
        with patch.object(client, "_session", side_effect=session):
            client.open_file(f"{SERVER}/api/media/download/123456/0", proxies={"https": "http://proxy:1"})
            self.assertTrue(sessions["trusted"])
            self.assertEqual(get.call_args.kwargs["params"], {"token": "tok"})
            with self.assertRaises(asmr.AsmrError):
                client.open_file("http://192.168.1.21/api/media/download/1/0")

    def test_without_a_sign_in_the_server_says_so_and_no_guest_is_tried(self):
        session = Mock()
        session.request.return_value = Mock(status_code=401)
        with patch.object(client, "_session", return_value=session), patch.object(client, "_login") as guest:
            with self.assertRaises(client.ServerSignIn):
                client.works()
        guest.assert_not_called()
        self.assertEqual(session.request.call_args.kwargs["proxies"], {})  # a server on this network: direct

    def test_the_signed_in_token_goes_with_every_request(self):
        session = Mock()
        session.request.return_value = Mock(status_code=200, json=Mock(return_value=_page(WORK)))
        client.set_server_token(SERVER, "tok", 1)
        with patch.object(client, "_session", return_value=session):
            client.works(order="create_date", subtitle=True)
        kwargs = session.request.call_args.kwargs
        self.assertEqual(kwargs["headers"], {"Authorization": "Bearer tok"})
        self.assertEqual(kwargs["params"]["order"], "created_at")  # Kikoeru's name for it
        self.assertNotIn("subtitle", kwargs["params"])

    def test_a_token_goes_to_its_own_server_only(self):
        session = Mock()
        session.request.return_value = Mock(status_code=200, json=Mock(return_value=_page(WORK)))
        client.set_server_token("http://192.168.1.99:8888", "other", 1)
        with patch.object(client, "_token", "guest"), patch.object(client, "_session", return_value=session):
            client.works()  # neither another server's account nor ASMR.one's guest
            self.assertEqual(session.request.call_args.kwargs["headers"], {})
            with self.assertRaises(client.SignInRequired):  # an account of another server
                client.request("GET", "/api/review", token="other", server="http://192.168.1.99:8888")
            with self.assertRaises(client.SignInRequired):  # an ASMR.one account
                client.request("GET", "/api/review", token="one", server="")
        self.assertEqual(session.request.call_count, 1)

    def test_the_token_follows_no_redirect_off_the_servers_own_paths(self):
        hops = []

        def get(url, **kwargs):
            hops.append((url, kwargs["params"]))
            if len(hops) == 1:
                return Mock(status_code=302, headers={"Location": "http://192.168.1.20:8888/other/file.mp3"})
            return Mock(status_code=200)

        with patch.object(type(app_config), "asmr_custom_server", SERVER + "/kikoeru"):
            client.set_server_token(SERVER + "/kikoeru", "tok", 1)
            with patch.object(client, "_session", return_value=SimpleNamespace(get=get)):
                client.open_file(f"{SERVER}/kikoeru/api/media/download/123456/0")
        self.assertEqual([params for _url, params in hops], [{"token": "tok"}, None])

    def test_closing_a_window_ends_a_sign_in_that_was_not_kept(self):
        client.set_server_token(SERVER, "a", 1)
        client.set_server_token(SERVER, "b", 2)  # another window, another account: the latest is used
        self.assertEqual(client._server_token(SERVER), "b")
        client.release_server_token(SERVER, 2)  # its window closed: the other's goes on
        self.assertEqual(client._server_token(SERVER), "a")
        client.release_server_token(SERVER, 1)
        self.assertEqual(client._server_token(SERVER), "")

    def test_an_answer_read_before_a_clear_is_not_kept(self):
        def load():
            client.clear_cache()  # a sign-in changed while this was being read
            return "old"

        self.assertEqual(client._cached(("x",), 60, load), "old")
        self.assertEqual(client._cached(("x",), 60, lambda: "new"), "new")

    def test_no_token_to_a_path_with_dot_segments(self):
        self.assertTrue(client._own_path("/kikoeru/api/media/x", "/kikoeru"))
        self.assertFalse(client._own_path("/kikoeru/../other/x", "/kikoeru"))
        self.assertFalse(client._own_path("/kikoeru/%2e%2e/other/x", "/kikoeru"))
        self.assertFalse(client._own_path("/other/x", "/kikoeru"))

    def test_an_address_for_another_machine_carries_no_token(self):
        get = Mock(return_value=Mock(status_code=206, url=f"{SERVER}/api/media/download/123456/0"))
        client.set_server_token(SERVER, "tok", 1)
        with patch.object(client, "_session", return_value=SimpleNamespace(get=get)):
            client.open_file(f"{SERVER}/api/media/download/123456/0", account=False)
        self.assertIsNone(get.call_args.kwargs["params"])

    def test_what_only_asmr_one_has_is_empty(self):
        with patch.object(client, "request") as request:
            self.assertEqual(client.popular().works, [])
            self.assertEqual(client.similar(123456).works, [])
        request.assert_not_called()


class SearchTests(ServerCase):
    def run_search(self, keyword, rating="all", scope="videos"):
        return search.run(SearchFilters(keyword=keyword, rating=rating, sort="create_date"), scope, 0)

    def test_words_go_in_the_query_and_the_rating_is_applied_here(self):
        with patch.object(client, "request", return_value=_page(WORK, GENERAL)) as request:
            found = self.run_search("rain", rating="general")
        self.assertEqual(request.call_args.args[:2], ("GET", "/api/search"))
        self.assertEqual(request.call_args.kwargs["params"]["keyword"], "rain")
        self.assertEqual([video.title for video in found.videos], ["Morning"])

    def test_a_tag_voice_actor_or_circle_lists_its_works(self):
        catalog = {"/api/tags/": [{"id": 46, "name": "Healing", "count": 1}],
                   "/api/vas/": [{"id": "1b2c", "name": "Aoi", "count": 1}]}
        calls = []

        def request(method, path, **kwargs):
            calls.append(path)
            return catalog.get(path) or _page(WORK, GENERAL)

        with patch.object(client, "request", side_effect=request):
            tagged = self.run_search("$tag:healing$")
            voiced = self.run_search("$va:Aoi$ $-tag:Healing$")
            missing = self.run_search("$tag:Nothing$")
        self.assertIn("/api/tags/46/works", calls)
        self.assertIn("/api/vas/1b2c/works", calls)
        self.assertEqual([video.title for video in tagged.videos], ["Rain sounds"])  # this page's other work lacks it
        self.assertEqual([video.title for video in voiced.videos], ["Morning"])
        self.assertEqual(missing.videos, [])

    def test_an_rj_code_opens_that_work(self):
        with patch.object(client, "request", return_value=WORK) as request:
            found = self.run_search("RJ123456")
        self.assertEqual(request.call_args.args[1], "/api/work/123456")
        self.assertEqual([video.title for video in found.videos], ["Rain sounds"])


class AccountTests(ServerCase):
    def test_each_server_keeps_its_own_sign_in(self):
        from app.ui.stores import asmr_account

        custom = asmr.custom_server()
        self.assertNotEqual(asmr_account._storage_key(""), asmr_account._storage_key(custom))
        with patch.object(type(app_config), "asmr_remembered", True):
            self.assertEqual((asmr_account._remembered(""), asmr_account._remembered(custom)), (True, False))
        with patch.object(type(app_config), "asmr_server_remembered", f"https://other.example\n{custom}"):
            self.assertTrue(asmr_account._remembered(custom))
            asmr_account._set_remembered(False, custom)
            self.assertEqual(app_config.asmr_server_remembered, "https://other.example")

    def test_a_kept_sign_in_is_checked_the_kikoeru_way(self):
        from app.core.asmr import account

        found = account.Account("tok", "moe")
        self.assertEqual(found.server, SERVER)
        with patch.object(client, "request", return_value={"user": {"name": "moe", "group": "user"}, "auth": True}):
            found.verify()
        self.assertTrue(found.active)
        with patch.object(client, "request", return_value={"auth": True}), self.assertRaises(client.SignInRequired):
            found.verify()

    def test_no_playlists_on_the_server(self):
        from app.core.asmr.account import Account

        with patch.object(client, "request", return_value={"progress": "marked", "userRating": 3}) as request:
            mine = Account("tok").mine(123456)
        self.assertEqual((mine.progress, mine.rating, mine.playlists), ("marked", 3, ()))
        self.assertEqual(request.call_count, 1)


if __name__ == "__main__":
    unittest.main()
