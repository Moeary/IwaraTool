"""Search pages for a Jellyfin or Emby server, in the shapes the shared search page shows.

Scopes:

* ``videos`` — what plays (movies, episodes, videos, music videos, tracks).
* ``playlists`` — what holds them: series, collections, albums, playlists, folders, artists
  (cards in the playlist shape; opening one lists what it holds).
* ``authors`` — people (cast and crew), in the author shape.

A blank keyword lists everything in the chosen order (newest first by default). The search can
keep to one library and take a grid's filters (watched state, favorites, genres, tags, studios,
years), so the page also browses a library in any order.
"""
from __future__ import annotations

from ...i18n import tr
from ..search.models import SearchAuthor, SearchFilters, SearchPageResult, SearchPlaylist
from . import browse
from .models import Item, type_label

PAGE_SIZE = 48
SORTS = {
    "name": "SortName",
    "date_added": "DateCreated",
    "premiere": "PremiereDate",
    "rating": "CommunityRating",
    "runtime": "Runtime",
    "played": "DatePlayed",
    "random": "Random",
}
_DESCENDING = {"date_added", "premiere", "rating", "played"}


def sort_choices(keyword: str = "") -> list[tuple[str, str]]:
    choices = [
        (tr("Date added", "添加日期", "追加日"), "date_added"),
        (tr("Name", "名称", "名前"), "name"),
        (tr("Release date", "发行日期", "公開日"), "premiere"),
        (tr("Rating", "评分", "評価"), "rating"),
        (tr("Length", "时长", "長さ"), "runtime"),
        (tr("Last played", "最近播放", "最近の再生"), "played"),
        (tr("Random", "随机", "ランダム"), "random"),
    ]
    if str(keyword or "").strip():  # a search reads best by name
        choices.insert(0, choices.pop(1))
    return choices


def _author(item: Item) -> SearchAuthor:
    return SearchAuthor(author_id=item.key, username="", name=item.name, avatar_url=item.poster(240),
                        raw={"role": type_label(item.type)})


def _collection(item: Item) -> SearchPlaylist:
    count = item.child_count or item.recursive_count
    return SearchPlaylist(playlist_id=item.key, title=item.name, video_count=count,
                          author_name=type_label(item.type, item.collection_type), thumbnail_url=item.picture())


def run(kind: str, filters: SearchFilters, scope: str, page: int) -> SearchPageResult:
    """One page of results; the page number counts from 0. Raises ``MediaServerError``."""
    page = max(0, int(page))
    keyword = " ".join(str(filters.keyword or "").split())[:200]
    start = page * PAGE_SIZE
    if scope == "authors":
        found = browse.people(kind, keyword, start, PAGE_SIZE)
    else:
        sort = filters.sort if filters.sort in SORTS else ("name" if keyword else "date_added")
        which = "collections" if scope == "playlists" else "videos"
        media_filter = filters.media_filter if isinstance(filters.media_filter, browse.Query) else None
        found = browse.search(kind, keyword, which, start, PAGE_SIZE, sort=SORTS[sort],
                              descending=sort in _DESCENDING, library=filters.library, filters=media_filter)
    last = max(0, -(-found.total // PAGE_SIZE) - 1)
    result = SearchPageResult(scope=scope, total=found.total, has_more=page < last,
                              next_page=page + 1 if page < last else None, scanned_pages=1, current_page=page,
                              last_page=last)
    if scope == "authors":
        result.authors = [_author(item) for item in found.items]
    elif scope == "playlists":
        result.playlists = [_collection(item) for item in found.items]
    else:
        result.videos = [item.search_video() for item in found.items]
    return result
