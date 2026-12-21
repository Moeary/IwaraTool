"""What the pages list: libraries, a container's contents with sorts and filters, home shelves,
search, one item in full and what relates to it.

Jellyfin uses the routes it has had since 10.9 (``/Items?userId=…``, ``/UserViews``,
``/UserItems/Resume``; the ``/Users/{id}/…`` ones are obsolete there). Emby keeps
``/Users/{id}/…``. Emby has no ``/Items/Filters``: its genres, studios, tags and years come
from their own lists; Jellyfin has no ``/Tags`` list, so its filter values come from
``/Items/Filters``.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

from ...i18n import tr
from . import EMBY, JELLYFIN, MediaServerError, SignInRequired, TAG, label, parse_key, parse_special
from . import client
from .models import (CONTAINER_TYPES, SEARCH_TYPES, VIDEO_TYPES, Item, ItemsPage, _int, parse_item, parse_page)

PAGE_SIZE = 48
SHELF_SIZE = 24
EPISODES_PAGE = 200
# Fields a card needs beyond the defaults (both servers know these names).
LIST_FIELDS = "PrimaryImageAspectRatio,ChildCount,RecursiveItemCount,DateCreated,Genres,Studios,Tags,ParentId"
IMAGE_TYPES = "Primary,Backdrop,Thumb"

SORTS = ("SortName", "DateCreated", "PremiereDate", "ProductionYear", "CommunityRating", "Runtime", "PlayCount",
         "DatePlayed", "Random")
PLAYED_ANY, PLAYED, UNPLAYED, RESUMABLE = "", "played", "unplayed", "resumable"
PLAYED_FILTERS = (PLAYED_ANY, UNPLAYED, PLAYED, RESUMABLE)
_FILTER_NAMES = {PLAYED: "IsPlayed", UNPLAYED: "IsUnplayed", RESUMABLE: "IsResumable"}

# What a library lists by default, per collection type: its titles, not the files inside them.
_LIBRARY_TYPES = {
    "movies": ("Movie",),
    "tvshows": ("Series",),
    "music": ("MusicAlbum",),
    "musicvideos": ("MusicVideo",),
    "boxsets": ("BoxSet",),
    "playlists": ("Playlist",),
    "books": ("Book", "AudioBook"),
}


def library_title_types(collection_type: str) -> tuple[str, ...]:
    """The item types a library of this kind lists as its titles; ``()`` for a library of folders."""
    return _LIBRARY_TYPES.get(collection_type, ())


MODE_TITLES = "titles"  # a library's titles (movies, series, albums…)
MODE_FOLDERS = "folders"  # the folder tree as it is on disk
MODE_ALL = "all"  # every video below, however deep


def sort_label(sort: str) -> str:
    return {
        "SortName": tr("Name", "名称", "名前"),
        "DateCreated": tr("Date added", "添加日期", "追加日"),
        "PremiereDate": tr("Release date", "发行日期", "公開日"),
        "ProductionYear": tr("Year", "年份", "年"),
        "CommunityRating": tr("Rating", "评分", "評価"),
        "Runtime": tr("Length", "时长", "長さ"),
        "PlayCount": tr("Play count", "播放次数", "再生回数"),
        "DatePlayed": tr("Last played", "最近播放", "最近の再生"),
        "Random": tr("Random", "随机", "ランダム"),
        "IndexNumber": tr("Order", "顺序", "順番"),
    }.get(sort, sort)


def played_label(value: str) -> str:
    return {
        PLAYED_ANY: tr("All", "全部", "すべて"),
        UNPLAYED: tr("Unwatched", "未看", "未視聴"),
        PLAYED: tr("Watched", "已看", "視聴済み"),
        RESUMABLE: tr("In progress", "看到一半", "途中"),
    }.get(value, value)


def mode_label(mode: str) -> str:
    return {
        MODE_TITLES: tr("Titles", "按作品", "作品"),
        MODE_FOLDERS: tr("Folders", "按文件夹", "フォルダー"),
        MODE_ALL: tr("All videos", "全部视频", "すべての動画"),
    }.get(mode, mode)


@dataclass(frozen=True)
class Query:
    """One listing: where, what, in which order and with which filters."""

    parent_id: str = ""
    recursive: bool = False
    types: tuple[str, ...] = ()
    sort: str = "SortName"
    descending: bool = False
    played: str = PLAYED_ANY
    favorite: bool = False
    search: str = ""
    genres: tuple[str, ...] = ()
    tags: tuple[str, ...] = ()
    studios: tuple[str, ...] = ()
    years: tuple[int, ...] = ()
    person_ids: tuple[str, ...] = ()
    genre_ids: tuple[str, ...] = ()
    studio_ids: tuple[str, ...] = ()
    artist_ids: tuple[str, ...] = ()
    # A series' seasons or a season's episodes come from the shows routes.
    series_id: str = ""
    season_id: str = ""

    def _filters(self) -> tuple:
        return self.played, self.favorite, self.genres, self.tags, self.studios, self.years

    def filtered(self, base: "Query | None" = None) -> bool:
        """Filters beyond ``base``'s own (a tag page's tag, a year page's year are not filters)."""
        return self._filters() != (base or Query())._filters()

    def cleared(self, base: "Query | None" = None) -> "Query":
        """The filters back to ``base``'s (none by default); the order stays."""
        base = base or Query()
        return replace(self, played=base.played, favorite=base.favorite, genres=base.genres, tags=base.tags,
                       studios=base.studios, years=base.years)


@dataclass(frozen=True)
class Listing:
    """What a container page shows: its query, and the choices offered for it."""

    query: Query
    sorts: tuple[str, ...] = SORTS
    modes: tuple[str, ...] = ()
    mode: str = ""
    filters: bool = True  # genres, tags, studios, years and the watched state apply


@dataclass(frozen=True)
class FilterValues:
    genres: tuple[str, ...] = ()
    tags: tuple[str, ...] = ()
    studios: tuple[str, ...] = ()
    years: tuple[int, ...] = ()


# Routes ---------------------------------------------------------------------------

def _account(kind: str) -> client.Account:
    signed = client.account(kind)
    if signed is None:
        raise SignInRequired()
    return signed


def _user_path(kind: str, jellyfin: str, emby: str) -> tuple[str, dict[str, str]]:
    """The path and the user parameter: Jellyfin's newer route, or Emby's ``/Users/{id}/…``."""
    signed = _account(kind)
    if kind == JELLYFIN:
        return jellyfin, {"userId": signed.user_id}
    return emby.format(user=signed.user_id), {}


def _get(kind: str, jellyfin: str, emby: str, params: dict[str, Any] | None = None) -> Any:
    path, user = _user_path(kind, jellyfin, emby)
    return client.get(kind, path, {**user, **(params or {})})


def _params(query: Query, start: int, limit: int) -> dict[str, Any]:
    params: dict[str, Any] = {
        "StartIndex": max(0, int(start)), "Limit": max(1, int(limit)), "Fields": LIST_FIELDS,
        "EnableImageTypes": IMAGE_TYPES, "ImageTypeLimit": 1, "EnableTotalRecordCount": "true",
    }
    if query.sort:  # a playlist keeps its own order
        params["SortBy"] = query.sort if query.sort in ("SortName", "Random") or "," in query.sort else f"{query.sort},SortName"
        params["SortOrder"] = "Descending" if query.descending else "Ascending"
    if query.parent_id:
        params["ParentId"] = query.parent_id
    if query.recursive:
        params["Recursive"] = "true"
    if query.types:
        params["IncludeItemTypes"] = ",".join(query.types)
    filters = [_FILTER_NAMES[query.played]] if query.played in _FILTER_NAMES else []
    if query.favorite:
        filters.append("IsFavorite")
    if filters:
        params["Filters"] = ",".join(filters)
    if query.search:
        params["SearchTerm"] = query.search
    for name, values in (("Genres", query.genres), ("Tags", query.tags), ("Studios", query.studios),
                         ("PersonIds", query.person_ids), ("GenreIds", query.genre_ids),
                         ("StudioIds", query.studio_ids), ("ArtistIds", query.artist_ids)):
        if values:
            params[name] = "|".join(values)
    if query.years:
        params["Years"] = ",".join(str(year) for year in query.years)
    return params


# Lists ----------------------------------------------------------------------------

def items(kind: str, query: Query, start: int = 0, limit: int = PAGE_SIZE) -> ItemsPage:
    """One page of ``query``'s results."""
    if query.series_id:
        return _shows(kind, query, start, limit)
    params = _params(query, start, limit)
    data = _get(kind, "/Items", "/Users/{user}/Items", params)
    return parse_page(kind, data, start)


def _shows(kind: str, query: Query, start: int, limit: int) -> ItemsPage:
    """A series' seasons, or a season's episodes (the shows routes keep their own order)."""
    signed = _account(kind)
    params: dict[str, Any] = {"UserId": signed.user_id, "Fields": LIST_FIELDS + ",Overview",
                              "EnableImageTypes": IMAGE_TYPES, "ImageTypeLimit": 1}
    if query.season_id:
        params.update({"SeasonId": query.season_id, "StartIndex": max(0, start), "Limit": max(1, limit)})
        filters = [_FILTER_NAMES[query.played]] if query.played in _FILTER_NAMES else []
        if query.favorite:
            filters.append("IsFavorite")
        if filters:
            params["Filters"] = ",".join(filters)
        data = client.get(kind, f"/Shows/{query.series_id}/Episodes", params)
        return parse_page(kind, data, start)
    data = client.get(kind, f"/Shows/{query.series_id}/Seasons", params)
    page = parse_page(kind, data, 0)
    return ItemsPage(page.items[start:start + limit], len(page.items), start)


def libraries(kind: str) -> tuple[Item, ...]:
    """The account's libraries, in the server's order."""
    def load() -> tuple[Item, ...]:
        data = _get(kind, "/UserViews", "/Users/{user}/Views")
        return parse_page(kind, data).items

    return client.cached(kind, ("views",), load, seconds=300)


def resume(kind: str, start: int = 0, limit: int = SHELF_SIZE, *, audio: bool = False) -> ItemsPage:
    params = {"StartIndex": start, "Limit": limit, "Fields": LIST_FIELDS, "EnableImageTypes": IMAGE_TYPES,
              "ImageTypeLimit": 1, "MediaTypes": "Audio" if audio else "Video", "EnableTotalRecordCount": "true"}
    data = _get(kind, "/UserItems/Resume", "/Users/{user}/Items/Resume", params)
    return parse_page(kind, data, start)


def next_up(kind: str, start: int = 0, limit: int = SHELF_SIZE) -> ItemsPage:
    signed = _account(kind)
    data = client.get(kind, "/Shows/NextUp", {"UserId": signed.user_id, "StartIndex": start, "Limit": limit,
                                               "Fields": LIST_FIELDS, "EnableImageTypes": IMAGE_TYPES,
                                               "ImageTypeLimit": 1, "EnableTotalRecordCount": "true"})
    return parse_page(kind, data, start)


def latest(kind: str, parent_id: str = "", limit: int = SHELF_SIZE) -> ItemsPage:
    """What was added last (to one library), newest first; episodes of one series come as the series."""
    params: dict[str, Any] = {"Limit": limit, "Fields": LIST_FIELDS, "EnableImageTypes": IMAGE_TYPES,
                              "ImageTypeLimit": 1, "GroupItems": "true"}
    if parent_id:
        params["ParentId"] = parent_id
    data = _get(kind, "/Items/Latest", "/Users/{user}/Items/Latest", params)
    return parse_page(kind, data)


def favorites(kind: str, start: int = 0, limit: int = SHELF_SIZE) -> ItemsPage:
    query = Query(recursive=True, favorite=True, sort="DateCreated", descending=True,
                  types=(*VIDEO_TYPES, "Series", "BoxSet", "MusicAlbum", "Audio", "Playlist", "Folder"))
    return items(kind, query, start, limit)


def recently_played(kind: str, start: int = 0, limit: int = SHELF_SIZE) -> ItemsPage:
    query = Query(recursive=True, played=PLAYED, sort="DatePlayed", descending=True, types=VIDEO_TYPES)
    return items(kind, query, start, limit)


SEARCH_SCOPE_TYPES = {"videos": (*VIDEO_TYPES, "Audio"),
                      "collections": ("Series", "BoxSet", "MusicAlbum", "Playlist", "Folder", "MusicArtist")}


def search_query(text: str, scope: str = "videos", sort: str = "", descending: bool = False, *,
                 library: str = "", filters: Query | None = None) -> Query:
    """The listing a search asks for: ``scope``'s types below ``library`` (every library when ""),
    with ``filters``' watched state, favorites, genres, tags, studios and years."""
    words = " ".join(str(text or "").split())[:200]
    base = filters or Query()
    return replace(base, parent_id=str(library or ""), recursive=True, search=words,
                   types=SEARCH_SCOPE_TYPES.get(scope, SEARCH_TYPES),
                   sort=sort if sort in SORTS else ("SortName" if words else "DateCreated"),
                   descending=descending if sort in SORTS else not words, series_id="", season_id="")


def search(kind: str, text: str, scope: str = "videos", start: int = 0, limit: int = PAGE_SIZE,
           sort: str = "", descending: bool = False, *, library: str = "",
           filters: Query | None = None) -> ItemsPage:
    """Items whose name holds ``text``: ``videos`` (what plays), ``collections`` (series, albums,
    folders, collections), ``people``, or ``all``; within ``library`` when one is given."""
    if scope == "people":
        return people(kind, " ".join(str(text or "").split())[:200], start, limit)
    query = search_query(text, scope, sort, descending, library=library, filters=filters)
    return items(kind, query, start, limit)


def people(kind: str, text: str = "", start: int = 0, limit: int = PAGE_SIZE) -> ItemsPage:
    params = {"StartIndex": start, "Limit": limit, "EnableImageTypes": "Primary", "ImageTypeLimit": 1,
              "EnableTotalRecordCount": "true", "Fields": "PrimaryImageAspectRatio"}
    if text:
        params["SearchTerm"] = text
    signed = _account(kind)
    params["UserId"] = signed.user_id
    data = client.get(kind, "/Persons", params)
    return parse_page(kind, data, start)


# One item ---------------------------------------------------------------------------

def item(kind: str, item_id: str) -> Item:
    """One item in full (every field, its versions and their streams)."""
    def load() -> Item:
        data = _get(kind, f"/Items/{item_id}", "/Users/{user}/Items/" + item_id)
        found = parse_item(kind, data)
        if found is None:
            raise MediaServerError(tr(f"Not found on {label(kind)}.", f"{label(kind)} 上找不到该内容。",
                                      f"{label(kind)} に見つかりません。"))
        return found

    return client.cached(kind, ("item", item_id), load, seconds=30)


def forget(kind: str, item_id: str) -> None:
    """The next ``item`` asks the server again (after a change to it)."""
    client.drop(kind, ("item", item_id))


def similar(kind: str, item_id: str, limit: int = 12) -> tuple[Item, ...]:
    signed = _account(kind)
    data = client.get(kind, f"/Items/{item_id}/Similar", {"UserId": signed.user_id, "Limit": limit,
                                                           "Fields": LIST_FIELDS, "EnableImageTypes": IMAGE_TYPES,
                                                           "ImageTypeLimit": 1})
    return parse_page(kind, data).items


def ancestors(kind: str, item_id: str) -> tuple[Item, ...]:
    """The folders above an item, the library first (the server's own root left out)."""
    signed = _account(kind)
    data = client.get(kind, f"/Items/{item_id}/Ancestors", {"UserId": signed.user_id})
    found = parse_page(kind, data).items
    return tuple(reversed([entry for entry in found if entry.type not in ("UserRootFolder", "AggregateFolder")]))


def adjacent_episodes(item: Item) -> tuple[Item | None, Item | None]:
    """The episodes before and after ``item`` in its series' order (across seasons)."""
    if item.type != "Episode" or not item.series_id:
        return None, None
    signed = _account(item.kind)

    def load() -> tuple[Item, ...]:
        data = client.get(item.kind, f"/Shows/{item.series_id}/Episodes",
                          {"UserId": signed.user_id, "Fields": "ParentId", "EnableImages": "false"})
        return parse_page(item.kind, data).items

    episodes = client.cached(item.kind, ("episodes", item.series_id), load, seconds=60)
    ids = [entry.id for entry in episodes]
    if item.id not in ids:
        return None, None
    at = ids.index(item.id)
    return (episodes[at - 1] if at > 0 else None), (episodes[at + 1] if at + 1 < len(episodes) else None)


def all_episodes(kind: str, series_id: str, season_id: str = "") -> tuple[Item, ...]:
    """Every episode there is a file for, of a season or the whole series, with its size and download right."""
    signed = _account(kind)
    params: dict[str, Any] = {"UserId": signed.user_id, "Fields": "MediaSources,Path,CanDownload,Genres,Tags,Overview",
                              "EnableImageTypes": IMAGE_TYPES, "ImageTypeLimit": 1, "IsMissing": "false",
                              "Limit": EPISODES_PAGE}
    if season_id:
        params["SeasonId"] = season_id
    found: dict[str, Item] = {}
    start = 0
    while True:
        data = client.get(kind, f"/Shows/{series_id}/Episodes", {**params, "StartIndex": start})
        fresh = {entry.id: entry for entry in parse_page(kind, data).items if entry.id not in found}
        found.update(fresh)
        rows = data.get("Items") if isinstance(data, dict) else None
        start += len(rows) if isinstance(rows, list) else 0  # what came: a server may send fewer than asked for
        total = _int(data.get("TotalRecordCount")) if isinstance(data, dict) else 0
        if not fresh or total and start >= total:  # (a server that ignores the paging repeats itself)
            return tuple(entry for entry in found.values() if entry.playable)


def special_item(kind: str, what: str, value: str) -> Item:
    """A tag or a year as a container page sees it."""
    name = value if what == TAG else str(value)
    return Item(kind=kind, id=f"{what}~{value}", name=name, type="Tag" if what == TAG else "Year", is_folder=True)


def resolve(value: str) -> Item:
    """The item a page key names: an item, a tag or a year."""
    kind, ident = parse_key(value)
    if kind:
        return item(kind, ident)
    kind, what, special = parse_special(value)
    if kind:
        return special_item(kind, what, special)
    raise MediaServerError(tr("Not a media server item.", "不是媒体服务器条目。", "メディアサーバーの項目ではありません。"))


# What a container lists --------------------------------------------------------------

def listing(container: Item, mode: str = "") -> Listing:
    """The query a container page starts with, and the choices it offers."""
    kind_type = container.type
    playable = (*VIDEO_TYPES, "Series", "MusicAlbum", "Audio", "BoxSet")
    if kind_type == "Tag":
        return Listing(Query(recursive=True, tags=(container.name,), types=playable, sort="DateCreated",
                             descending=True))
    if kind_type == "Year":
        return Listing(Query(recursive=True, years=(int(container.name),), types=playable, sort="PremiereDate",
                             descending=True))
    if kind_type == "Series":
        return Listing(Query(series_id=container.id), sorts=(), filters=False)
    if kind_type == "Season":
        return Listing(Query(series_id=container.series_id or container.parent_id, season_id=container.id),
                       sorts=(), filters=False)
    if kind_type == "MusicAlbum":
        return Listing(Query(parent_id=container.id, sort="ParentIndexNumber,IndexNumber,SortName"), sorts=(),
                       filters=False)
    if kind_type == "MusicArtist":
        return Listing(Query(recursive=True, artist_ids=(container.id,), types=("MusicAlbum",), sort="PremiereDate",
                             descending=True))
    if kind_type == "Person":
        return Listing(Query(recursive=True, person_ids=(container.id,), types=playable, sort="PremiereDate",
                             descending=True))
    if kind_type in ("Genre", "MusicGenre"):
        return Listing(Query(recursive=True, genre_ids=(container.id,), types=playable, sort="DateCreated",
                             descending=True))
    if kind_type == "Studio":
        return Listing(Query(recursive=True, studio_ids=(container.id,), types=playable, sort="PremiereDate",
                             descending=True))
    if kind_type == "Playlist":
        return Listing(Query(parent_id=container.id, sort="", recursive=False), sorts=(), filters=False)
    if kind_type == "CollectionFolder":
        titles = _LIBRARY_TYPES.get(container.collection_type)
        modes = (MODE_TITLES, MODE_FOLDERS) if titles else (MODE_FOLDERS, MODE_ALL)
        mode = mode if mode in modes else modes[0]
        if mode == MODE_TITLES:
            query = Query(parent_id=container.id, recursive=True, types=titles, sort="SortName")
        elif mode == MODE_ALL:
            query = Query(parent_id=container.id, recursive=True, types=VIDEO_TYPES, sort="DateCreated", descending=True)
        else:
            query = Query(parent_id=container.id, sort="SortName")
        return Listing(query, modes=modes, mode=mode)
    if kind_type == "Folder":
        modes = (MODE_FOLDERS, MODE_ALL)
        mode = mode if mode in modes else MODE_FOLDERS
        if mode == MODE_ALL:
            return Listing(Query(parent_id=container.id, recursive=True, types=VIDEO_TYPES, sort="DateCreated",
                                 descending=True), modes=modes, mode=mode)
        return Listing(Query(parent_id=container.id, sort="SortName"), modes=modes, mode=mode)
    # BoxSet and anything else that holds items
    return Listing(Query(parent_id=container.id, sort="SortName"))


def filter_values(kind: str, query: Query) -> FilterValues:
    """The genres, tags, studios and years found in ``query``'s place (for its filter menus)."""
    signed = _account(kind)
    params: dict[str, Any] = {"UserId": signed.user_id}
    if query.parent_id:
        params["ParentId"] = query.parent_id
    if query.types:
        params["IncludeItemTypes"] = ",".join(query.types)

    def load() -> FilterValues:
        if kind == JELLYFIN:
            data = client.get(kind, "/Items/Filters", params)
            data = data if isinstance(data, dict) else {}
            return FilterValues(
                genres=_strings(data.get("Genres")), tags=_strings(data.get("Tags")),
                studios=_studio_names(kind, params), years=_years(data.get("Years")),
            )
        lists = {}
        for name in ("Genres", "Tags", "Studios", "Years"):
            try:
                found = client.get(kind, f"/{name}", {**params, "Recursive": "true", "Limit": 500,
                                                      "SortBy": "SortName", "EnableImages": "false"})
            except MediaServerError:
                found = None
            lists[name] = parse_names(found)
        return FilterValues(genres=lists["Genres"], tags=lists["Tags"], studios=lists["Studios"],
                            years=_years(lists["Years"]))

    return client.cached(kind, ("filters", query.parent_id, query.types), load, seconds=300)


def _studio_names(kind: str, params: dict[str, Any]) -> tuple[str, ...]:
    try:
        found = client.get(kind, "/Studios", {**params, "Recursive": "true", "Limit": 500, "EnableImages": "false"})
    except MediaServerError:
        return ()
    return parse_names(found)


def parse_names(data: Any) -> tuple[str, ...]:
    raw = data.get("Items") if isinstance(data, dict) else None
    names = []
    for entry in raw if isinstance(raw, list) else ():
        name = str(entry.get("Name") or "").strip() if isinstance(entry, dict) else ""
        if name and name not in names:
            names.append(name[:200])
    return tuple(names[:500])


def _strings(value: Any) -> tuple[str, ...]:
    found = []
    for entry in value if isinstance(value, list) else ():
        text = str(entry).strip() if isinstance(entry, (str, int)) else ""
        if text and text not in found:
            found.append(text[:200])
    return tuple(found[:500])


def _years(value: Any) -> tuple[int, ...]:
    years = set()
    for entry in value if isinstance(value, (list, tuple)) else ():
        try:
            year = int(str(entry))
        except ValueError:
            continue
        if 1800 <= year <= 2200:
            years.add(year)
    return tuple(sorted(years, reverse=True))


__all__ = ["Query", "Listing", "FilterValues", "items", "libraries", "resume", "next_up", "latest", "favorites",
           "recently_played", "search", "people", "item", "similar", "ancestors", "resolve", "listing",
           "filter_values", "PAGE_SIZE", "SORTS", "EMBY", "JELLYFIN", "CONTAINER_TYPES"]
