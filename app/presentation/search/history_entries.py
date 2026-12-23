"""Normalize, merge and decode stored search-history entries."""

from __future__ import annotations

import json

from ...core import dlsite, hanime1, providers, site as sites
from ...core.dlsite.models import AUDIO_TYPES
from ...core.hanime1.catalog import Refinements
from ...core.search.post_filter import PostFilter
from ..clipboard_links import browse_link
from .local_filters import filter_fields, filter_summary, local_filters


DEFAULT_SEARCH_HISTORY_LIMIT = 20


MAX_SEARCH_HISTORY_LIMIT = 100
SUBTITLED = "subtitle"  # ASMR.one passes "subtitles only" where Hanime1 passes its genre
_GENRES = {hanime1.SOURCE: frozenset(hanime1.GENRES), dlsite.SOURCE: frozenset(AUDIO_TYPES)}


def genre_of(source: str, value: object) -> str:
    """A category the source has: Hanime1's genres, DLsite Play's kinds of audio work; ``""`` for any other."""
    text = value if isinstance(value, str) else ""
    return text if text in _GENRES.get(source, ()) else ""


def normalize_entry(value: object) -> dict[str, str] | None:
    """Keep one persisted search-history item small, valid, and portable."""

    if not isinstance(value, dict):
        return None
    entry = {
        "keyword": str(value.get("keyword") or "").strip(),
        "source": str(value.get("source") or "oreno3d").strip().lower(),
        "scope": str(value.get("scope") or "videos").strip().lower(),
        "sort": str(value.get("sort") or "date").strip().lower(),
    }
    if entry["source"] not in providers.SEARCH_SOURCES:
        entry["source"] = "oreno3d"
    if entry["source"] == providers.IWARA and str(value.get("site", "")) in sites.SITES:
        entry["site"] = str(value["site"])
    if entry["source"] == providers.IWARA and entry["scope"] == "playlists" and "://" in entry["keyword"]:
        if (link := browse_link(entry["keyword"])) and link.kind == "playlist":
            entry["keyword"], entry["site"] = link.url, link.site
    if entry["source"] == hanime1.SOURCE:
        entry["scope"] = "videos"
        entry.update(Refinements.from_history(value).history())
    if genre := genre_of(entry["source"], value.get("genre")):
        entry["genre"] = genre
    if entry["source"] == providers.ASMR and str(value.get("subtitle", "")) == "1":
        entry["subtitle"] = "1"
    if entry["scope"] not in {"videos", "images", "authors", "tags", "playlists"}:
        entry["scope"] = "videos"
    if entry["source"] != hanime1.SOURCE and entry["scope"] != "authors" and any(
            str(key).startswith("local_") for key in value):
        entry.update(filter_fields(local_filters(value)))
    if not entry["keyword"] and entry["scope"] not in {"videos", "images"}:
        return None
    return entry


def history_site(item: dict[str, str]) -> str:
    """Old text searches belong to the original host. Explicit web links carry their own host."""
    source = item.get("source", "")
    if source == providers.IWARA:
        return sites.normalize(item.get("site") or sites.site_of_url(item.get("keyword", "")))
    if source == providers.ORENO3D:
        return sites.SITE_TV
    return source if source in providers.BROWSE_SITES else ""


def query_key(item: dict[str, str]) -> tuple[str, ...]:
    fields = ("keyword", "source", "scope", "sort", "genre", "date", "duration", "broad", "subtitle")
    local = tuple(f"{key}={item[key].casefold()}" for key in sorted(item) if key.startswith("local_"))
    return (history_site(item), *(item.get(field, "").casefold() for field in fields),
            "\n".join(sorted(item.get("tags", "").splitlines())), *local)


def _upsert_search_history(
    history: object,
    entry: object,
    limit: int = DEFAULT_SEARCH_HISTORY_LIMIT,
) -> list[dict[str, str]]:
    """Return an MRU history list with duplicate queries collapsed."""

    # An entry not worth keeping (no keyword outside browsing) leaves
    # the existing history as it is.
    normalized_entry = normalize_entry(entry)
    try:
        safe_limit = max(1, min(MAX_SEARCH_HISTORY_LIMIT, int(limit)))
    except (TypeError, ValueError):
        safe_limit = DEFAULT_SEARCH_HISTORY_LIMIT

    values = history if isinstance(history, list) else []
    normalized: list[dict[str, str]] = []
    seen: set[tuple[str, ...]] = set()
    for value in [normalized_entry, *values] if normalized_entry is not None else values:
        item = normalize_entry(value)
        if item is None:
            continue
        key = query_key(item)
        if key in seen:
            continue
        seen.add(key)
        normalized.append(item)
        if len(normalized) >= safe_limit:
            break
    return normalized


def _decode_search_history(value: object) -> list[dict[str, str]]:
    """Decode persisted JSON while tolerating old or manually edited values."""

    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError, json.JSONDecodeError):
            return []
    if isinstance(value, dict):
        value = [value]
    if not isinstance(value, list):
        return []
    decoded: list[dict[str, str]] = []
    seen: set[tuple[str, ...]] = set()
    for candidate in value:
        item = normalize_entry(candidate)
        if item is None:
            continue
        key = query_key(item)
        if key in seen:
            continue
        seen.add(key)
        decoded.append(item)
    return decoded


SEARCH_HISTORY_KEY = "search_history_v1"


def read_search_history() -> list[dict[str, str]]:
    from ...config import app_config

    history = _decode_search_history(app_config.get_ui_value(SEARCH_HISTORY_KEY, "[]"))
    return history[: app_config.search_history_limit]


def query_entry(site: str, keyword: str, source: str, scope: str, sort: str, genre: str = "",
                hanime: Refinements = Refinements(), post_filter: PostFilter = PostFilter()) -> dict[str, str]:
    entry = {"keyword": keyword.strip(), "source": source, "scope": scope, "sort": sort}
    if source == providers.IWARA:
        entry["site"] = site
    if genre_of(source, genre):
        entry["genre"] = genre
    if source == hanime1.SOURCE:
        entry.update(hanime.history())
    elif source == dlsite.SOURCE:
        pass  # no filters beyond the kind of work
    elif source == providers.ASMR:
        if genre == SUBTITLED:
            entry["subtitle"] = "1"
    elif scope != "authors" and post_filter.is_active():
        entry.update(filter_fields(post_filter))
    return entry


def remember_query(history: list[dict[str, str]], limit: int, keyword: str, source: str, scope: str,
                   sort: str, genre: str = "", hanime: Refinements = Refinements(),
                   post_filter: PostFilter = PostFilter()) -> list[dict[str, str]]:
    entry = query_entry(sites.current_site(), keyword, source, scope, sort, genre, hanime, post_filter)
    return _upsert_search_history(history, entry, limit)


def write_search_history(history: list[dict[str, str]]) -> None:
    from ...config import app_config

    app_config.set_ui_value(SEARCH_HISTORY_KEY, json.dumps(history, ensure_ascii=False, separators=(",", ":")))


def record_search(keyword: str, source: str, scope: str, sort: str, genre: str = "",
                  hanime: Refinements = Refinements(), post_filter: PostFilter = PostFilter()) -> list[dict[str, str]]:
    """Put this query on top of the saved recent searches; returns the new list."""
    from ...config import app_config

    history = remember_query(read_search_history(), app_config.search_history_limit,
                             keyword, source, scope, sort, genre, hanime, post_filter)
    write_search_history(history)
    return history


def without_searches(history: list[dict[str, str]], site: str, entry: dict[str, str] | None) -> list[dict[str, str]]:
    """Remove exactly one set of filters, or all searches for this site."""
    key = query_key(entry) if entry is not None else None
    return [row for row in history if history_site(row) != site or (key is not None and query_key(row) != key)]


def management_label() -> str:
    from ...i18n import tr

    return tr("Manage search history", "管理搜索记录", "検索履歴の管理")


def search_history_label(entry: dict[str, str]) -> str:
    from .options import scope_items, sort_choices, source_label

    keyword = entry.get("keyword", "")
    source_key = entry.get("source", "oreno3d")
    scopes = dict((key, label) for label, key in scope_items(source_key))
    scope = scopes.get(entry.get("scope", "videos"), entry.get("scope", "videos"))
    source = (source_label(source_key, short=True)
              if source_key in providers.SEARCH_SOURCES else source_key)
    if source_key == hanime1.SOURCE:
        from .hanime import date_label, duration_label, genre_label

        filters = Refinements.from_history(entry)
        tags = (" / " if filters.broad else " + ").join(filters.tags[:3])
        if len(filters.tags) > 3:
            tags += f" +{len(filters.tags) - 3}"
        sort = next((label for label, key in sort_choices(source_key, "videos", "")
                     if key == entry.get("sort", "date")), "")
        parts = [entry.get("keyword"), genre_label(entry["genre"]) if entry.get("genre") else "", tags,
                 date_label(filters.date) if filters.date else "", duration_label(filters.duration) if filters.duration else "",
                 sort, source]
        return " · ".join(part for part in parts if part)
    sort = next((label for label, key in sort_choices(source_key, entry.get("scope", "videos"), entry.get("keyword", ""))
                 if key == entry.get("sort", "date")), "")
    local = filter_summary(local_filters(entry)) if any(k.startswith("local_") for k in entry) else ""
    if entry.get("subtitle") == "1":
        from ...i18n import tr

        local = tr("Subtitles", "有字幕", "字幕あり")
    elif source_key == dlsite.SOURCE and entry.get("genre"):
        from .options import kind_label

        local = kind_label(entry["genre"])
    return " · ".join(part for part in (keyword, scope, sort, local, source) if part)


def clear_search_history() -> None:
    from ...config import app_config

    app_config.set_ui_value(SEARCH_HISTORY_KEY, "[]")
