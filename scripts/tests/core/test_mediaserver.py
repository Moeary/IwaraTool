"""Jellyfin and Emby: keys, addresses, the sign-in, items as the API lists them, and what a page asks for."""
from __future__ import annotations

import json
import unittest
from unittest.mock import Mock, patch

from app.config import app_config
from app.core import mediaserver
from app.core.mediaserver import browse, client, models

JF = "https://jf.example"
EMBY = "http://192.168.1.30:8096"

MOVIE = {
    "Id": "a1b2c3", "Name": "Big Movie", "Type": "Movie", "IsFolder": False, "ProductionYear": 2021,
    "PremiereDate": "2021-05-01T00:00:00.0000000Z", "RunTimeTicks": 72_000_000_000, "OfficialRating": "PG-13",
    "CommunityRating": 7.5, "Overview": "A story.", "GenreItems": [{"Name": "Drama", "Id": "g1"}],
    "Tags": ["dance"], "Studios": [{"Name": "Studio A", "Id": "s1"}],
    "People": [{"Name": "Ann", "Id": "p1", "Role": "Lead", "Type": "Actor", "PrimaryImageTag": "t9"}],
    "ImageTags": {"Primary": "poster1", "Thumb": "thumb1"}, "BackdropImageTags": ["back1"],
    "UserData": {"Played": False, "IsFavorite": True, "PlaybackPositionTicks": 600_000_000, "PlayedPercentage": 8.3},
    "MediaSources": [{"Id": "ms1", "Container": "mkv", "Size": 1234, "Path": "/m/big.mkv",
                      "MediaStreams": [{"Type": "Video", "Codec": "hevc", "Width": 1920, "Height": 1080},
                                       {"Type": "Audio", "Codec": "aac", "Channels": 2},
                                       {"Type": "Attachment"}]}],
}
EPISODE = {"Id": "e1", "Name": "Pilot", "Type": "Episode", "IndexNumber": 1, "ParentIndexNumber": 2,
           "SeriesName": "Show", "SeriesId": "sr1", "SeasonId": "ss2", "ImageTags": {},
           "ParentBackdropItemId": "sr1", "ParentBackdropImageTags": ["sb"], "SeriesPrimaryImageTag": "sp"}


class Configured(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.multiple(type(app_config), jellyfin_enabled=True, jellyfin_server=JF + "/web/#/home",
                                         emby_enabled=True, emby_server=EMBY, mediaserver_device_id="d" * 32))
        self.enterContext(patch.object(mediaserver, "available", return_value=True))
        client.clear_cache()
        self.addCleanup(client._accounts.clear)
        self.addCleanup(client.clear_cache)

    def sign(self, kind=mediaserver.JELLYFIN, base=JF):
        account = client.Account(kind, base, "tok", "u1", "me")
        client.set_account(kind, account)
        return account


class KeyTests(unittest.TestCase):
    def test_item_keys_carry_the_kind(self):
        self.assertEqual(mediaserver.key("jellyfin", "a1b2"), "jellyfin-a1b2")
        self.assertEqual(mediaserver.key("emby", "63547"), "emby-63547")
        self.assertEqual(mediaserver.key("plex", "1"), "")
        self.assertEqual(mediaserver.key("emby", "../x"), "")
        self.assertEqual(mediaserver.parse_key("emby-63547"), ("emby", "63547"))
        self.assertEqual(mediaserver.parse_key("asmr-1"), ("", ""))
        self.assertEqual(mediaserver.native_id("jellyfin-ff"), "ff")

    def test_tags_and_years_are_one_route_segment(self):
        key = mediaserver.tag_key("jellyfin", "  big /tag? ")
        self.assertRegex(key, r"^jellyfin-tag~[A-Za-z0-9_-]+$")
        self.assertEqual(mediaserver.parse_special(key), ("jellyfin", "tag", "big /tag?"))
        self.assertEqual(mediaserver.parse_key(key), ("", ""))  # not an item
        self.assertEqual(mediaserver.kind_of(key), "jellyfin")
        self.assertEqual(mediaserver.parse_special(mediaserver.year_key("emby", 2021)), ("emby", "year", "2021"))
        self.assertEqual(mediaserver.year_key("emby", "21"), "")
        self.assertEqual(mediaserver.parse_special("emby-year~abcd"), ("", "", ""))


class AddressTests(Configured):
    def test_a_page_of_the_web_client_gives_the_server(self):
        for text, expected in (("https://jf.example/web/#/home", "https://jf.example"),
                               ("https://example.com/jellyfin/web/index.html", "https://example.com/jellyfin"),
                               ("http://192.168.1.30:8096/", "http://192.168.1.30:8096"),
                               ("http://me@jf.example", ""), ("jf.example", ""), ("ftp://x.example", "")):
            self.assertEqual(mediaserver.server_address(text), expected, text)
        self.assertEqual(mediaserver.server("jellyfin"), JF)

    def test_links_to_items_on_the_server(self):
        self.assertEqual(mediaserver.key_from_url("jellyfin", JF + "/web/#/details?id=abc123&serverId=s"),
                         "jellyfin-abc123")
        self.assertEqual(mediaserver.key_from_url("emby", EMBY + "/web/index.html#!/item?id=42&serverId=s"), "emby-42")
        self.assertEqual(mediaserver.key_from_url("jellyfin", "https://other.example/web/#/details?id=abc"), "")
        self.assertEqual(mediaserver.watch_url("emby-42", "srv"), EMBY + "/web/index.html#!/item?id=42&serverId=srv")
        self.assertTrue(mediaserver.watch_url("jellyfin-ab").startswith(JF + "/web/#/details?id=ab"))



class AvailabilityTests(unittest.TestCase):
    def test_the_web_server_mode_offers_neither(self):
        with patch.dict("os.environ", {"IWARATOOL_HOST": "server"}):
            self.assertFalse(mediaserver.available())
        with patch.dict("os.environ", {"IWARATOOL_HOST": ""}), patch("sys.argv", ["main.py"]):
            self.assertTrue(mediaserver.available())
        with patch.multiple(type(app_config), jellyfin_enabled=False):
            self.assertFalse(mediaserver.enabled("jellyfin"))


class HeaderTests(Configured):
    def test_jellyfin_gets_the_authorization_header_only(self):
        headers = client.auth_headers("jellyfin", "tok")
        self.assertEqual(set(headers), {"Authorization"})
        self.assertIn('Token="tok"', headers["Authorization"])
        self.assertIn('DeviceId="' + "d" * 32 + '"', headers["Authorization"])

    def test_emby_gets_its_own_headers(self):
        headers = client.auth_headers("emby", "tok")
        self.assertEqual(headers["X-Emby-Token"], "tok")
        self.assertTrue(headers["X-Emby-Authorization"].startswith("MediaBrowser Client="))
        self.assertNotIn("X-Emby-Token", client.auth_headers("emby"))

    def test_a_device_id_is_made_once(self):
        with patch.object(type(app_config), "mediaserver_device_id", _Holder("")):
            first = client.device_id()
            self.assertEqual(client.device_id(), first)
            self.assertEqual(len(first), 32)


class _Holder:
    """A settable stand-in for one setting."""

    def __init__(self, value):
        self.value = value

    def __get__(self, obj, objtype=None):
        return self.value

    def __set__(self, obj, value):
        self.value = value


def _response(status=200, data=None):
    response = Mock(status_code=status)
    response.content = b"" if data is None else json.dumps(data).encode()
    response.json.side_effect = lambda: data
    return response


class SignInTests(Configured):
    def test_sign_in_keeps_the_token_and_who_it_is(self):
        info = _response(data={"Id": "srv", "ServerName": "Home", "Version": "10.10.7", "ProductName": "Jellyfin Server"})
        auth = _response(data={"AccessToken": "tok", "User": {"Id": "u1", "Name": "me",
                                                              "Policy": {"IsAdministrator": True}}})
        with patch.object(client, "_send", side_effect=[info, auth]) as send:
            account = client.sign_in("jellyfin", " me ", "pw")
        self.assertEqual((account.token, account.user_id, account.server, account.server_id), ("tok", "u1", JF, "srv"))
        self.assertTrue(account.admin)
        self.assertEqual(send.call_args_list[1].kwargs["body"], {"Username": "me", "Pw": "pw"})
        stored = client.Account.from_storage(account.for_storage())
        self.assertEqual(stored, account)
        self.assertNotIn("pw", account.for_storage())

    def test_a_wrong_password_says_so(self):
        info = _response(data={"Id": "srv", "ProductName": "Jellyfin Server"})
        with patch.object(client, "_send", side_effect=[info, _response(401)]):
            with self.assertRaisesRegex(mediaserver.MediaServerError, "(?i)password|密码"):
                client.sign_in("jellyfin", "me", "bad")

    def test_the_other_kind_of_server_is_refused(self):
        with patch.object(client, "_send", return_value=_response(data={"Id": "srv", "Version": "4.9"})):
            with self.assertRaises(mediaserver.MediaServerError):
                client.server_info("jellyfin", JF)
            self.assertEqual(client.server_info("emby", EMBY).product, "Emby")

    def test_a_refused_token_signs_the_kind_out(self):
        self.sign()
        with patch.object(client, "_send", return_value=_response(401)):
            with self.assertRaises(mediaserver.SignInRequired):
                client.get("jellyfin", "/Items")
        self.assertIsNone(client.account("jellyfin"))

    def test_a_token_goes_to_its_own_server_only(self):
        self.sign()
        with patch.multiple(type(app_config), jellyfin_server="https://elsewhere.example"):
            self.assertIsNone(client.account("jellyfin"))
            with patch.object(client, "_send") as send, self.assertRaises(mediaserver.SignInRequired):
                client.get("jellyfin", "/Items")
            send.assert_not_called()

    def test_a_disabled_kind_asks_nothing(self):
        self.sign()
        with patch.multiple(type(app_config), jellyfin_enabled=False), patch.object(client, "_send") as send:
            with self.assertRaises(mediaserver.MediaServerError):
                client.get("jellyfin", "/Items")
            send.assert_not_called()


class ItemTests(Configured):
    def test_a_movie_as_the_api_lists_it(self):
        item = models.parse_item("jellyfin", MOVIE)
        self.assertEqual((item.key, item.year, item.duration, item.playable), ("jellyfin-a1b2c3", 2021, 7200.0, True))
        self.assertEqual(item.genres, (("g1", "Drama"),))
        self.assertEqual(item.tags, ("dance",))
        self.assertEqual(item.people[0].role, "Lead")
        self.assertEqual([stream.type for stream in item.sources[0].streams], ["Video", "Audio"])
        self.assertTrue(item.user.favorite)
        # A poster type on a 16:9 card: the thumb first
        self.assertIn("/Items/a1b2c3/Images/Thumb?", item.picture())
        self.assertIn("/Images/Primary?", item.poster())
        self.assertIn("/Images/Backdrop/0?", item.backdrop())

    def test_an_episode_borrows_its_series_pictures(self):
        item = models.parse_item("emby", EPISODE)
        self.assertEqual(item.episode_code, "S02E01")
        self.assertEqual(item.owner, "Show")
        self.assertIn("/Items/sr1/Images/Backdrop/0?", item.picture())
        video = item.search_video()
        self.assertEqual(video.title, "S02E01 · Pilot")
        self.assertEqual(video.video_id, "emby-e1")
        self.assertTrue(video.downloadable)  # an episode plays, so it can be queued

    def test_odd_shapes_do_not_break_a_page(self):
        page = models.parse_page("jellyfin", {"Items": [None, {"Name": "no id"}, {"Id": "x", "Genres": "nope",
                                                                                  "People": [3], "UserData": []}],
                                              "TotalRecordCount": "many"})
        self.assertEqual([item.id for item in page.items], ["x"])
        self.assertEqual(page.total, 1)
        latest = models.parse_page("emby", [MOVIE, EPISODE])
        self.assertEqual(len(latest.items), 2)

    def test_emby_tag_items(self):
        item = models.parse_item("emby", {"Id": "1", "Name": "x", "TagItems": [{"Name": "solo", "Id": 5}]})
        self.assertEqual(item.tags, ("solo",))


class BrowseTests(Configured):
    def test_jellyfin_uses_its_newer_routes(self):
        self.sign()
        with patch.object(client, "get", return_value={"Items": [MOVIE], "TotalRecordCount": 1}) as get:
            page = browse.items("jellyfin", browse.Query(parent_id="lib", sort="DateCreated", descending=True,
                                                         played=browse.UNPLAYED, favorite=True, genres=("A", "B")))
        path, params = get.call_args.args[1], get.call_args.args[2]
        self.assertEqual(path, "/Items")
        self.assertEqual(params["userId"], "u1")
        self.assertEqual((params["SortBy"], params["SortOrder"]), ("DateCreated,SortName", "Descending"))
        self.assertEqual(params["Filters"], "IsUnplayed,IsFavorite")
        self.assertEqual(params["Genres"], "A|B")
        self.assertEqual(page.items[0].name, "Big Movie")

    def test_emby_uses_the_user_routes(self):
        self.sign("emby", EMBY)
        with patch.object(client, "get", return_value={"Items": [], "TotalRecordCount": 0}) as get:
            browse.items("emby", browse.Query())
            browse.libraries("emby")
        self.assertEqual(get.call_args_list[0].args[1], "/Users/u1/Items")
        self.assertEqual(get.call_args_list[1].args[1], "/Users/u1/Views")

    def test_a_playlist_keeps_its_order(self):
        self.sign()
        with patch.object(client, "get", return_value={"Items": []}) as get:
            browse.items("jellyfin", browse.listing(models.Item("jellyfin", "pl", "List", type="Playlist")).query)
        self.assertNotIn("SortBy", get.call_args.args[2])

    def test_what_each_container_lists(self):
        library = models.Item("jellyfin", "lib", "Films", type="CollectionFolder", collection_type="movies")
        listing = browse.listing(library)
        self.assertEqual((listing.mode, listing.query.types, listing.query.recursive), ("titles", ("Movie",), True))
        folders = browse.listing(library, browse.MODE_FOLDERS)
        self.assertFalse(folders.query.recursive)
        home = models.Item("jellyfin", "h", "Clips", type="CollectionFolder", collection_type="homevideos")
        self.assertEqual(browse.listing(home).modes, (browse.MODE_FOLDERS, browse.MODE_ALL))
        self.assertTrue(browse.listing(home, browse.MODE_ALL).query.recursive)
        season = models.Item("emby", "s2", "Season 2", type="Season", series_id="sr1")
        self.assertEqual((browse.listing(season).query.series_id, browse.listing(season).query.season_id), ("sr1", "s2"))
        person = models.Item("emby", "p1", "Ann", type="Person")
        self.assertEqual(browse.listing(person).query.person_ids, ("p1",))
        tag = browse.resolve(mediaserver.tag_key("emby", "dance"))
        self.assertEqual(browse.listing(tag).query.tags, ("dance",))
        year = browse.resolve(mediaserver.year_key("emby", 2020))
        self.assertEqual(browse.listing(year).query.years, (2020,))

    def test_a_pages_own_tag_is_not_a_filter(self):
        base = browse.listing(browse.resolve(mediaserver.tag_key("emby", "dance"))).query
        self.assertFalse(base.filtered(base))
        narrowed = browse.replace(base, played=browse.UNPLAYED, genres=("Drama",))
        self.assertTrue(narrowed.filtered(base))
        cleared = narrowed.cleared(base)
        self.assertEqual((cleared.tags, cleared.genres, cleared.played), (("dance",), (), ""))
        self.assertTrue(base.filtered())  # against no page at all, a tag is a filter

    def test_seasons_page_locally(self):
        self.sign()
        seasons = {"Items": [{"Id": f"s{i}", "Name": f"Season {i}", "Type": "Season"} for i in range(5)]}
        with patch.object(client, "get", return_value=seasons) as get:
            page = browse.items("jellyfin", browse.Query(series_id="sr1"), 2, 2)
        self.assertEqual(get.call_args.args[1], "/Shows/sr1/Seasons")
        self.assertEqual(([item.id for item in page.items], page.total, page.has_more), (["s2", "s3"], 5, True))

    def test_emby_filter_values_come_from_their_lists(self):
        self.sign("emby", EMBY)
        answers = {"/Genres": {"Items": [{"Name": "Drama"}]}, "/Tags": {"Items": [{"Name": "dance"}]},
                   "/Studios": {"Items": [{"Name": "A"}, {"Name": "A"}]}, "/Years": {"Items": [{"Name": "2020"},
                                                                                         {"Name": "x"}]}}
        with patch.object(client, "get", side_effect=lambda _k, path, _p=None: answers[path]):
            values = browse.filter_values("emby", browse.Query(parent_id="lib"))
        self.assertEqual(values, browse.FilterValues(("Drama",), ("dance",), ("A",), (2020,)))

    def test_jellyfin_filter_values(self):
        self.sign()
        answers = {"/Items/Filters": {"Genres": ["Drama"], "Tags": ["dance"], "Years": [2021, 2019]},
                   "/Studios": {"Items": [{"Name": "A"}]}}
        with patch.object(client, "get", side_effect=lambda _k, path, _p=None: answers[path]):
            values = browse.filter_values("jellyfin", browse.Query(parent_id="lib"))
        self.assertEqual(values, browse.FilterValues(("Drama",), ("dance",), ("A",), (2021, 2019)))

    def test_people_search(self):
        self.sign()
        with patch.object(client, "get", return_value={"Items": [{"Id": "p1", "Name": "Ann", "Type": "Person"}],
                                                       "TotalRecordCount": 1}) as get:
            page = browse.search("jellyfin", "an", "people")
        self.assertEqual(get.call_args.args[1], "/Persons")
        self.assertEqual(page.items[0].type, "Person")
        self.assertTrue(page.items[0].is_container)

    def test_answers_do_not_outlive_a_sign_in(self):
        self.sign()
        with patch.object(client, "get", return_value={"Items": [MOVIE]}) as get:
            browse.libraries("jellyfin")
            browse.libraries("jellyfin")
            self.assertEqual(get.call_count, 1)
            self.sign()  # the same account again: kept
            client.set_account("jellyfin", client.Account("jellyfin", JF, "other", "u2"))
            browse.libraries("jellyfin")
            self.assertEqual(get.call_count, 2)


if __name__ == "__main__":
    unittest.main()


class BackupTests(unittest.TestCase):
    def test_a_backup_keeps_the_address_but_not_the_sign_in(self):
        from app.core import backup

        text = ("[General]\njellyfin_server=https://jf.example\njellyfin_remembered=true\nemby_remembered=true\n"
                "mediaserver_device_id=abc\njellyfin_enabled=true\n")
        kept = backup.strip_sensitive(text)
        self.assertIn("jellyfin_server=https://jf.example", kept)
        self.assertIn("jellyfin_enabled=true", kept)
        for key in ("jellyfin_remembered", "emby_remembered", "mediaserver_device_id"):
            self.assertNotIn(key, kept)


class SearchTests(Configured):
    def test_scopes_map_to_the_shared_shapes(self):
        from app.core.mediaserver import search
        from app.core.search.models import SearchFilters

        self.sign()
        people = models.ItemsPage((models.parse_item("jellyfin", {"Id": "p1", "Name": "Ann", "Type": "Person",
                                                                  "ImageTags": {"Primary": "t"}}),), 1, 0)
        shows = models.ItemsPage((models.parse_item("jellyfin", {"Id": "s1", "Name": "Show", "Type": "Series",
                                                                 "ChildCount": 3}),), 100, 0)
        with patch.object(browse, "people", return_value=people):
            found = search.run("jellyfin", SearchFilters(keyword="an"), "authors", 0)
        self.assertEqual((found.authors[0].author_id, found.authors[0].name), ("jellyfin-p1", "Ann"))
        with patch.object(browse, "search", return_value=shows) as call:
            found = search.run("jellyfin", SearchFilters(keyword="", sort="rating"), "playlists", 1)
        self.assertEqual(found.playlists[0].playlist_id, "jellyfin-s1")
        self.assertEqual(found.playlists[0].video_count, 3)
        self.assertEqual((found.current_page, found.last_page, found.next_page), (1, 2, 2))
        self.assertEqual(call.call_args.args[2:4], ("collections", 48))
        self.assertEqual(call.call_args.kwargs, {"sort": "CommunityRating", "descending": True, "library": "",
                                                 "filters": None})

    def test_a_search_keeps_to_a_library_with_the_grid_filters(self):
        from app.core.mediaserver import search
        from app.core.search.models import SearchFilters

        self.sign()
        chosen = browse.Query(played=browse.UNPLAYED, genres=("Drama",), years=(2020,), sort="Runtime")
        with patch.object(client, "get", return_value={"Items": [MOVIE], "TotalRecordCount": 1}) as get:
            search.run("jellyfin", SearchFilters(keyword="", sort="random", library="lib1", media_filter=chosen),
                       "videos", 0)
        params = get.call_args.args[2]
        self.assertEqual(params["ParentId"], "lib1")
        self.assertEqual(params["Recursive"], "true")
        self.assertEqual(params["SortBy"], "Random")  # the page's sort, not the filter's
        self.assertEqual(params["Filters"], "IsUnplayed")
        self.assertEqual((params["Genres"], params["Years"]), ("Drama", "2020"))
        self.assertIn("Movie", params["IncludeItemTypes"])
        self.assertNotIn("SearchTerm", params)

    def test_a_search_query_drops_a_series_listing(self):
        query = browse.search_query("rain", "collections", library="lib",
                                    filters=browse.Query(series_id="s", season_id="x", favorite=True))
        self.assertEqual((query.series_id, query.season_id, query.parent_id), ("", "", "lib"))
        self.assertTrue(query.favorite)
        self.assertEqual((query.search, query.sort, query.descending), ("rain", "SortName", False))
        self.assertIn("Series", query.types)

    def test_the_search_page_offers_the_servers_own_choices(self):
        from app.presentation.search import options

        self.assertEqual(options.source_label("emby"), "Emby")
        self.assertEqual(options.supported_scopes("jellyfin"), {"videos", "playlists", "authors"})
        self.assertEqual([key for _label, key in options.scope_items("jellyfin")], ["videos", "playlists", "authors"])
        self.assertEqual(options.sort_choices("jellyfin", "videos", "")[0][1], "date_added")
        self.assertEqual(options.sort_choices("jellyfin", "videos", "miku")[0][1], "name")
        self.assertEqual(options.keyword_route("中文", "videos", "emby", pinned=False, auto_routed=False), (None, False))


class SiteTests(Configured):
    def test_a_server_is_offered_once_its_address_is_set(self):
        from app.core import providers

        self.assertIn("jellyfin", [site.key for site in providers.choices()])
        with patch.multiple(type(app_config), emby_server=""):
            self.assertNotIn("emby", [site.key for site in providers.choices()])
        self.assertEqual(providers.media_site("emby-42").key, "emby")
        self.assertEqual(providers.BROWSE_SITES["jellyfin"].fixed_rating, "all")

    def test_cards_name_the_owner_not_an_unknown_author(self):
        from app.presentation.media.cards import video_card

        card = video_card(models.parse_item("emby", EPISODE).search_video())
        self.assertEqual(card.subtitle, "Show")
        self.assertFalse(card.selectable)  # queued from its own page, not by selecting cards
        folder = video_card(models.parse_item("jellyfin", {"Id": "f", "Name": "Clips", "Type": "Folder",
                                                           "IsFolder": True, "ChildCount": 7}).search_video())
        self.assertEqual(folder.subtitle, "")
        self.assertIn("7", folder.meta)

    def test_media_server_keys_are_their_sources(self):
        from app.core import media_sources

        source = media_sources.source_for("jellyfin-ab")
        self.assertEqual(source.key, "jellyfin")
        self.assertTrue(media_sources.is_foreign("emby-tag~ZGFuY2U"))
        self.assertEqual(source.trusted_media_url(JF + "/Items/ab/Images/Primary"), JF + "/Items/ab/Images/Primary")
        self.assertEqual(source.trusted_media_url("https://evil.example/x.jpg"), "")


class ShelfTests(Configured):
    def test_each_shelf_reads_its_own_list(self):
        from app.ui.stores.media_home import load_shelf, sections

        rows = {section.id: section for section in sections("jellyfin", (("lib1", "Films"),))}
        latest = rows["jellyfin_latest"]
        self.assertEqual([tab.id for tab in latest.tabs], ["all", "lib-lib1"])
        with patch.object(browse, "latest", return_value=models.ItemsPage()) as call:
            load_shelf("jellyfin", latest, latest.tab("lib-lib1"))
        call.assert_called_once_with("jellyfin", "lib1", 24)
        self.assertEqual(load_shelf("jellyfin", latest, latest.tab("all"), start=24).items, ())
        cont = rows["jellyfin_continue"]
        with patch.object(browse, "next_up", return_value=models.ItemsPage()) as call:
            load_shelf("jellyfin", cont, cont.tab("next_up"))
        call.assert_called_once()


class HomeLayoutTests(Configured):
    def test_rows_and_libraries_follow_the_saved_layout(self):
        from app.core.mediaserver import home_layout as hl
        from app.ui.stores.media_home import is_library_row, load_shelf, sections

        libraries = (("a", "Films"), ("b", "AV"), ("c", "Music"))
        pinned = hl.library_row("b", "AV", "Random")
        rows = (pinned, *(hl.RowSpec(id=r.id, what=r.what, enabled=r.what != hl.FAVORITES) for r in hl.default_rows()))
        layout = hl.HomeLayout(rows=rows, order=("b",), hidden=("c",))
        found = sections("jellyfin", libraries, layout, {"b": "homevideos"})
        self.assertEqual([section.id for section in found],
                         [f"jellyfin_{pinned.id}", "jellyfin_libraries", "jellyfin_continue", "jellyfin_latest"])
        self.assertTrue(is_library_row(found[0]))
        self.assertEqual(found[0].title, "AV · " + browse.sort_label("Random"))
        latest = found[3]
        self.assertEqual([tab.id for tab in latest.tabs], ["all", "lib-b", "lib-a"])  # AV first, Music hidden
        with patch.object(browse, "items", return_value=models.ItemsPage()) as call:
            load_shelf("jellyfin", found[0], found[0].tabs[0])
        query = call.call_args.args[1]
        self.assertEqual((query.parent_id, query.sort, query.recursive), ("b", "Random", True))
        self.assertEqual(query.types, models.VIDEO_TYPES)  # a library of folders: its videos, however deep

    def test_the_layout_survives_a_round_trip_and_bad_data(self):
        from app.core.mediaserver import home_layout as hl

        layout = hl.HomeLayout(rows=(hl.library_row("x", "X"), *hl.default_rows()), order=("x",), hidden=("y",))
        again = hl.HomeLayout.from_json(layout.to_json())
        self.assertEqual(again, layout)
        self.assertEqual(hl.HomeLayout.from_json({"rows": [{"id": "z", "what": "nope"}]}).rows, hl.default_rows())
        partial = hl.HomeLayout.from_json({"rows": [{"id": "latest", "what": "latest"}]})
        self.assertEqual([row.id for row in partial.rows], ["latest", "libraries", "continue", "favorites"])
        self.assertEqual(hl.move(("a", "b", "c"), 2, 1), ("a", "b", "c"))
        self.assertEqual(hl.move(("a", "b", "c"), 2, -1), ("a", "c", "b"))


class PlaybackTests(Configured):
    def test_the_original_file_without_a_token(self):
        from app.core.mediaserver import playback

        movie = models.parse_item("jellyfin", MOVIE)
        self.assertEqual(playback.stream_url(movie), JF + "/Videos/a1b2c3/stream?static=true&mediaSourceId=ms1")
        track = models.parse_item("emby", {"Id": "t1", "Name": "Song", "Type": "Audio", "MediaType": "Audio"})
        self.assertEqual(playback.stream_url(track), EMBY + "/Audio/t1/stream?static=true&mediaSourceId=t1")
        folder = models.parse_item("jellyfin", {"Id": "f", "Name": "F", "Type": "Folder", "IsFolder": True})
        with self.assertRaises(mediaserver.MediaServerError):
            playback.stream_url(folder)

    def test_the_token_goes_to_the_server_only(self):
        from app.core.mediaserver import playback

        self.sign()
        hop = Mock(status_code=302, headers={"Location": "https://cdn.example/file.mp4"})
        final = Mock(status_code=206, headers={})
        session = Mock()
        session.get.side_effect = [hop, final]
        with patch.object(client, "_session", return_value=session):
            response = playback.open_file("jellyfin", JF + "/Videos/a/stream?static=true", headers={"Range": "bytes=0-"})
        self.assertIs(response, final)
        first, second = session.get.call_args_list
        self.assertIn('Token="tok"', first.kwargs["headers"]["Authorization"])
        self.assertEqual(second.args[0], "https://cdn.example/file.mp4")
        self.assertEqual(second.kwargs["headers"], {"Range": "bytes=0-"})

    def test_no_redirect_to_plain_http_elsewhere(self):
        from app.core.mediaserver import playback

        self.sign()
        session = Mock()
        session.get.return_value = Mock(status_code=302, headers={"Location": "http://elsewhere.example/f"})
        with patch.object(client, "_session", return_value=session), self.assertRaises(mediaserver.MediaServerError):
            playback.open_file("jellyfin", JF + "/Videos/a/stream")

    def test_reports_and_marks_use_each_kinds_routes(self):
        from app.core.mediaserver import playback

        self.sign()
        self.sign("emby", EMBY)
        movie = models.parse_item("jellyfin", MOVIE)
        with patch.object(client, "request", return_value={}) as request:
            playback.report_start(movie, 1500)
            playback.report_stop(movie, 60_000)
            playback.set_favorite("jellyfin-a1b2c3", True)
            playback.set_played("emby-42", False)
        start, stop, favorite, unplayed = request.call_args_list
        self.assertEqual((start.args[2], start.kwargs["body"]["PositionTicks"]), ("/Sessions/Playing", 15_000_000))
        self.assertEqual(start.kwargs["body"]["MediaSourceId"], "ms1")
        self.assertEqual(stop.args[2], "/Sessions/Playing/Stopped")
        self.assertEqual((favorite.args[1:3], favorite.kwargs["params"]), (("POST", "/UserFavoriteItems/a1b2c3"),
                                                                           {"userId": "u1"}))
        self.assertEqual(unplayed.args[1:3], ("DELETE", "/Users/u1/PlayedItems/42"))

    def test_the_player_asks_the_source(self):
        from app.core import media_sources

        self.sign()
        with patch.object(browse, "item", return_value=models.parse_item("jellyfin", MOVIE)):
            url, quality, title, offered = media_sources.source_for("jellyfin-a1b2c3").stream("jellyfin-a1b2c3", "")
        self.assertEqual((quality, title, offered), ("Source", "Big Movie", ("Source", "1080", "720", "480")))
        self.assertNotIn("tok", url)
        self.assertIsNotNone(media_sources.source_for("jellyfin-a1b2c3").stream_fetch("jellyfin-a1b2c3"))


class DownloadTests(Configured):
    def test_the_record_a_download_keeps(self):
        movie = models.parse_item("jellyfin", MOVIE)
        meta = movie.metadata()
        self.assertEqual((meta["id"], meta["provider"], meta["file"]["duration"]), ("jellyfin-a1b2c3", "jellyfin", 7200))
        self.assertEqual(meta["user"]["name"], "Studio A")
        self.assertEqual(meta["tags"], ["Drama", "dance"])
        self.assertTrue(movie.search_video().downloadable)
        self.assertEqual((movie.file_name(), movie.folder_name()), ("big.mkv", "m"))
        episode = models.parse_item("emby", {**EPISODE, "SeasonName": "Season 2", "Path": "/tv/Show/S2/e1.strm",
                                             "Container": "mp4"})
        self.assertEqual((episode.file_name(), episode.folder_name()), ("Pilot.mp4", "Show/Season 2"))
        windows = models.parse_item("jellyfin", {"Id": "w", "Name": "W", "Type": "Video",
                                                 "Path": "E:\\Videos\\Clips\\a.mp4"})
        self.assertEqual((windows.file_name(), windows.folder_name()), ("a.mp4", "Clips"))
        self.assertFalse(models.parse_item("jellyfin", {"Id": "f", "Name": "F", "Type": "Folder",
                                                        "IsFolder": True}).search_video().downloadable)

    def test_the_source_answers_the_queue(self):
        from types import SimpleNamespace

        from app.core import media_sources

        self.sign()
        source = media_sources.source_for("jellyfin-a1b2c3")
        task = SimpleNamespace(video_id="jellyfin-a1b2c3", file_id="", url="", thumbnail_url="",
                               download_url=JF + "/Videos/a1b2c3/stream?static=true")
        with patch.object(browse, "item", return_value=models.parse_item("jellyfin", MOVIE)):
            url, quality = source.resolve(task, "Source")
            self.assertEqual((url, quality, task.file_id), (JF + "/Videos/a1b2c3/stream?static=true&mediaSourceId=ms1",
                                                            "Source", "jellyfin-a1b2c3"))
            self.assertEqual(source.output_path(task, {}, "Source"), "Jellyfin/m/big.mkv".replace("/", __import__("os").sep))
            info = source.task_info(task)
            self.assertTrue(task.url.startswith(JF + "/web/#/details?id=a1b2c3"))
            self.assertIn("/Images/Thumb?", task.thumbnail_url)
            self.assertEqual(source.cover_url(task), task.thumbnail_url)
            self.assertEqual(info["title"], "Big Movie")
        with patch("app.core.mediaserver.playback.open_file", return_value="response") as open_file:
            self.assertEqual(source.open_file(task, {"Range": "bytes=5-"}, None), "response")
        open_file.assert_called_once_with("jellyfin", task.download_url, headers={"Range": "bytes=5-"}, proxies=None)
        self.assertTrue(source.native_only)

    def test_a_folder_is_not_a_download(self):
        from app.core import media_sources

        self.sign()
        with patch.object(browse, "item", return_value=models.parse_item("jellyfin", {"Id": "f", "Name": "F",
                                                                                      "Type": "Folder", "IsFolder": True})):
            with self.assertRaises(media_sources.SourceError):
                media_sources.source_for("jellyfin-f").check_available("jellyfin-f")


class SubtitleTests(Configured):
    SUBBED = {**MOVIE, "MediaSources": [{"Id": "ms1", "Container": "mkv", "MediaStreams": [
        {"Type": "Video", "Codec": "h264", "Index": 0},
        {"Type": "Subtitle", "Codec": "ass", "Index": 2, "Title": "中文", "IsTextSubtitleStream": True},
        {"Type": "Subtitle", "Codec": "PGSSUB", "Index": 3, "Language": "eng", "IsTextSubtitleStream": False},
        {"Type": "Subtitle", "Codec": "srt", "Index": 4, "Language": "jpn", "IsExternal": True}]}]}

    def test_text_subtitles_only(self):
        from app.core.mediaserver import playback

        item = models.parse_item("jellyfin", self.SUBBED)
        found = playback.subtitles(item)
        self.assertEqual([ident for ident, _label in found], ["2", "4"])
        self.assertEqual(found[0][1], "中文")

    def test_each_kinds_subtitle_route_and_encodings(self):
        from app.core.mediaserver import playback

        self.sign()
        self.sign("emby", EMBY)
        response = Mock(status_code=200)
        response.raw.read.return_value = "1\n00:00:01,000 --> 00:00:02,000\n字幕\n".encode("gb18030")
        with patch.object(playback, "open_file", return_value=response) as open_file:
            text = playback.subtitle_text(models.parse_item("jellyfin", self.SUBBED), "2")
            playback.subtitle_text(models.parse_item("emby", self.SUBBED), "4")
        self.assertIn("字幕", text)
        self.assertEqual(open_file.call_args_list[0].args[1], JF + "/Videos/a1b2c3/ms1/Subtitles/2/0/Stream.srt")
        self.assertEqual(open_file.call_args_list[1].args[1], EMBY + "/Videos/a1b2c3/ms1/Subtitles/4/Stream.srt")
        with self.assertRaises(mediaserver.MediaServerError):
            playback.subtitle_text(models.parse_item("jellyfin", self.SUBBED), "3")  # a picture format

    def test_all_episodes_reads_every_page_and_stops_with_a_server_that_repeats_itself(self):
        self.sign()
        rows = [{"Id": f"e{i}", "Name": f"E{i}", "Type": "Episode"} for i in range(5)]

        def answer(_kind, _path, params):
            start = params["StartIndex"]
            return {"Items": rows[start:start + 2], "TotalRecordCount": 5}

        with patch.object(browse, "EPISODES_PAGE", 2), patch.object(client, "get", side_effect=answer) as get:
            self.assertEqual([e.id for e in browse.all_episodes("jellyfin", "sr1", "se1")], ["e0", "e1", "e2", "e3", "e4"])
        self.assertEqual((get.call_count, get.call_args.args[1], get.call_args.args[2]["SeasonId"]),
                         (3, "/Shows/sr1/Episodes", "se1"))
        with patch.object(client, "get", side_effect=answer):  # fewer in a page than asked for
            self.assertEqual(len(browse.all_episodes("jellyfin", "sr1")), 5)
        for total in ("5", None, "many"):
            with patch.object(client, "get", side_effect=lambda *a, t=total: {**answer(*a), "TotalRecordCount": t}):
                self.assertEqual(len(browse.all_episodes("jellyfin", "sr1")), 5)
        with patch.object(browse, "EPISODES_PAGE", 2), \
                patch.object(client, "get", return_value={"Items": rows[:2], "TotalRecordCount": 5}) as get:
            self.assertEqual(len(browse.all_episodes("jellyfin", "sr1")), 2)
        self.assertEqual(get.call_count, 2)

    def test_adjacent_episodes_cross_seasons(self):
        self.sign()
        episodes = {"Items": [{"Id": f"e{i}", "Name": f"E{i}", "Type": "Episode"} for i in range(1, 4)]}
        current = models.parse_item("jellyfin", {**EPISODE, "Id": "e2"})
        with patch.object(client, "get", return_value=episodes) as get:
            before, after = browse.adjacent_episodes(current)
        self.assertEqual((before.id, after.id), ("e1", "e3"))
        self.assertEqual(get.call_args.args[1], "/Shows/sr1/Episodes")
        last = models.parse_item("jellyfin", {**EPISODE, "Id": "e3"})
        with patch.object(client, "get", return_value=episodes):
            self.assertEqual(browse.adjacent_episodes(last)[1], None)
        self.assertEqual(browse.adjacent_episodes(models.parse_item("jellyfin", MOVIE)), (None, None))


class OriginTests(unittest.TestCase):
    def test_an_iwaratool_download_names_its_post(self):
        iwara = models.parse_item("jellyfin", {"Id": "x", "Name": "x", "Type": "Video",
                                               "ProviderIds": {"Iwara": "Q9XbKsyz3OCl14W10"}})
        self.assertEqual(iwara.origin(), ("iwara", "q9xbksyz3ocl14w10"))  # Iwara IDs are case-insensitive
        hanime = models.parse_item("emby", {"Id": "y", "Name": "y", "Type": "Video", "ProviderIds": {"hanime1": "12345"}})
        self.assertEqual(hanime.origin(), ("hanime1", "hanime1-12345"))
        for ids in ({}, {"Tmdb": "603"}, {"iwara": "../x"}, {"hanime1": "abc"}):
            item = models.parse_item("emby", {"Id": "z", "Name": "z", "Type": "Video", "ProviderIds": ids})
            self.assertEqual(item.origin(), ("", ""), ids)


class MediaNfoTests(unittest.TestCase):
    def test_a_media_server_download_names_its_server_in_the_nfo(self):
        import os
        import tempfile
        from types import SimpleNamespace

        from app.core import nfo

        task = SimpleNamespace(video_id="jellyfin-a1b2c3", title="Big Movie", url=JF + "/web/#/details?id=a1b2c3",
                               raw_json="", published_at="2021-05-01", author="Studio A", duration=7200, rating="",
                               likes=0, views=0, comments=0, slug="", quality="Source", tags_json="", thumbnail_path="")
        text = nfo.build_nfo_text(task, ["Drama"])
        self.assertIn('<uniqueid type="jellyfin" default="true">a1b2c3</uniqueid>', text)
        self.assertNotIn('type="iwara"', text)
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "big.nfo")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(text)
            self.assertEqual(nfo.read_nfo(path).video_keys, ("jellyfin-a1b2c3",))


class PreviewPathTests(Configured):
    def test_the_waiting_list_shows_where_a_file_lands(self):
        import os

        from app.core import media_sources
        from app.presentation.downloads.staging import video_payload

        video = models.parse_item("jellyfin", MOVIE).search_video()
        payload = video_payload(video)
        self.assertEqual(payload["provider"], "jellyfin")
        self.assertEqual(media_sources.source_for(video.video_id).preview_path(payload),
                         os.path.join("Jellyfin", "m", "big.mkv"))
        self.assertEqual(media_sources.source_for("emby-1").preview_path({"id": "emby-1"}), "")


class TranscodeTests(Configured):
    def test_the_original_by_default_and_hls_on_request(self):
        from urllib.parse import parse_qs, urlsplit

        from app.core.mediaserver import playback

        movie = models.parse_item("jellyfin", MOVIE)
        self.assertEqual(playback.stream_for(movie, ""), (playback.stream_url(movie), "Source"))
        url, quality = playback.stream_for(movie, "720")
        parts = urlsplit(url)
        params = {k: v[0] for k, v in parse_qs(parts.query).items()}
        self.assertEqual((parts.path, quality), ("/Videos/a1b2c3/master.m3u8", "720"))
        self.assertEqual((params["VideoCodec"], params["MaxWidth"], params["MediaSourceId"]), ("h264", "1280", "ms1"))
        self.assertNotIn("tok", url)
        self.assertEqual(playback.qualities(movie), ("Source", "1080", "720", "480"))
        track = models.parse_item("emby", {"Id": "t", "Name": "t", "Type": "Audio", "MediaType": "Audio"})
        self.assertEqual(playback.qualities(track), ("Source",))
        self.assertEqual(playback.stream_for(track, "720")[1], "Source")


class PlaylistProxyTests(unittest.TestCase):
    MASTER = ("#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=4000000\nmain.m3u8?x=1\n")
    MEDIA = ('#EXTM3U\n#EXT-X-MAP:URI="init.mp4"\n#EXTINF:6.0,\nhls1/main/0.ts?r=1\n#EXTINF:6.0,\n'
             'https://jf.example/Videos/a/hls1/main/1.ts\n#EXT-X-ENDLIST\n')

    def test_every_address_goes_through_the_proxy(self):
        from app.core.playback.stream_proxy import rewrite_playlist

        seen = []

        def register(address):
            seen.append(address)
            return f"http://127.0.0.1:1/s/{len(seen)}"

        out = rewrite_playlist(self.MEDIA, "https://jf.example/Videos/a/main.m3u8?x=1", register)
        self.assertEqual(seen, ["https://jf.example/Videos/a/init.mp4", "https://jf.example/Videos/a/hls1/main/0.ts?r=1",
                                "https://jf.example/Videos/a/hls1/main/1.ts"])
        self.assertIn('#EXT-X-MAP:URI="http://127.0.0.1:1/s/1"', out)
        self.assertNotIn("jf.example", out)
        self.assertIn("#EXT-X-ENDLIST", out)

    def test_a_playlist_served_end_to_end_with_its_children_released(self):
        import urllib.request
        from unittest.mock import Mock

        from app.core.playback.stream_proxy import StreamProxy, StreamSource

        bodies = {"https://jf.example/Videos/a/master.m3u8": self.MASTER,
                  "https://jf.example/Videos/a/main.m3u8?x=1": self.MEDIA}
        asked = []

        def fetch(url, headers=None, proxies=None, timeout=30):
            asked.append((url, dict(headers or {})))
            response = Mock(status_code=200, url=url)
            body = bodies.get(url, "segment").encode()
            response.headers = {"Content-Type": "application/vnd.apple.mpegurl" if url in bodies else "video/mp2t",
                                "Content-Length": str(len(body))}
            response.iter_content.return_value = [body]
            return response

        proxy = StreamProxy(lambda: None)
        self.addCleanup(proxy.stop)
        master = proxy.register(StreamSource("https://jf.example/Videos/a/master.m3u8", fetch=fetch,
                                             headers=lambda: {"Authorization": "secret"}))
        text = urllib.request.urlopen(master, timeout=5).read().decode()
        variant = text.splitlines()[-1]
        self.assertTrue(variant.startswith("http://127.0.0.1:"))
        media = urllib.request.urlopen(variant, timeout=5).read().decode()
        segment = [line for line in media.splitlines() if line.startswith("http")][1]
        self.assertEqual(urllib.request.urlopen(segment, timeout=5).read(), b"segment")
        self.assertTrue(all(headers.get("Authorization") == "secret" for _url, headers in asked))
        self.assertNotIn("secret", text + media)
        proxy.unregister(master)
        with self.assertRaises(Exception):
            urllib.request.urlopen(segment, timeout=5)

    def test_another_hosts_address_gets_no_headers(self):
        from app.core.playback.stream_proxy import StreamProxy, StreamSource

        proxy = StreamProxy(lambda: None)
        self.addCleanup(proxy.stop)
        fetch = Mock()
        parent = StreamSource("https://jf.example/a/master.m3u8", fetch=fetch, headers=lambda: {"Authorization": "x"})
        proxy.register(parent)
        same = proxy.source_for("/s/" + proxy.register_child(parent, "https://JF.example:443/a/1.ts").rsplit("/s/", 1)[1])
        other = proxy.source_for("/s/" + proxy.register_child(parent, "https://cdn.example/a/1.ts").rsplit("/s/", 1)[1])
        self.assertIs(same.fetch, fetch)
        self.assertEqual(same.headers(), {"Authorization": "x"})
        self.assertIs(other.fetch, fetch)  # signs only its own server, and keeps its https-only rule
        self.assertEqual(other.headers(), {})


class StopTranscodeTests(Configured):
    def test_a_released_transcode_is_stopped_on_the_server(self):
        from app.core.mediaserver import playback

        self.sign()
        url = playback.transcode_url(models.parse_item("jellyfin", MOVIE), "480")
        session = url.split("PlaySessionId=", 1)[1].split("&", 1)[0]
        with patch.object(client, "request") as request:
            playback.stop_transcode("jellyfin", url)
            playback.stop_transcode("jellyfin", playback.stream_url(models.parse_item("jellyfin", MOVIE)))  # original
            playback.stop_transcode("jellyfin", "https://elsewhere.example/Videos/a/master.m3u8?PlaySessionId=x")
        request.assert_called_once_with("jellyfin", "DELETE", "/Videos/ActiveEncodings",
                                        params={"DeviceId": "d" * 32, "PlaySessionId": session})
