"""Normalize, merge and decode stored search-history entries."""

from __future__ import annotations

import json

from ...core import hanime1
from ...core.hanime1.catalog import Refinements


DEFAULT_SEARCH_HISTORY_LIMIT = 20


MAX_SEARCH_HISTORY_LIMIT = 100


def _normalize_search_history_entry(value: object) -> dict[str, str] | None:
    """Keep one persisted search-history item small, valid, and portable."""

    if not isinstance(value, dict):
        return None
    entry = {
        "keyword": str(value.get("keyword") or "").strip(),
        "source": str(value.get("source") or "oreno3d").strip().lower(),
        "scope": str(value.get("scope") or "videos").strip().lower(),
        "sort": str(value.get("sort") or "date").strip().lower(),
    }
    if entry["source"] not in {"oreno3d", "iwara", hanime1.SOURCE}:
        entry["source"] = "oreno3d"
    if entry["source"] == hanime1.SOURCE:
        entry["scope"] = "videos"
        if value.get("genre") in hanime1.GENRES:
            entry["genre"] = value["genre"]
        entry.update(Refinements.from_history(value).history())
    if entry["scope"] not in {"videos", "images", "authors", "tags", "playlists"}:
        entry["scope"] = "videos"
    if not entry["keyword"] and entry["scope"] != "videos":
        return None
    return entry


def _history_key(item: dict[str, str]) -> tuple[str, ...]:
    fields = ("keyword", "source", "scope", "sort", "genre", "date", "duration", "broad")
    return (*(item.get(field, "").casefold() for field in fields), *sorted(item.get("tags", "").splitlines()))


def _upsert_search_history(
    history: object,
    entry: object,
    limit: int = DEFAULT_SEARCH_HISTORY_LIMIT,
) -> list[dict[str, str]]:
    """Return an MRU history list with duplicate queries collapsed."""

    # An entry not worth keeping (no keyword outside video browsing) leaves
    # the existing history as it is.
    normalized_entry = _normalize_search_history_entry(entry)
    try:
        safe_limit = max(1, min(MAX_SEARCH_HISTORY_LIMIT, int(limit)))
    except (TypeError, ValueError):
        safe_limit = DEFAULT_SEARCH_HISTORY_LIMIT

    values = history if isinstance(history, list) else []
    normalized: list[dict[str, str]] = []
    seen: set[tuple[str, ...]] = set()
    for value in [normalized_entry, *values] if normalized_entry is not None else values:
        item = _normalize_search_history_entry(value)
        if item is None:
            continue
        key = _history_key(item)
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
        item = _normalize_search_history_entry(candidate)
        if item is None:
            continue
        key = _history_key(item)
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


def record_search(keyword: str, source: str, scope: str, sort: str, genre: str = "",
                  hanime: Refinements = Refinements()) -> list[dict[str, str]]:
    """Put this query on top of the saved recent searches; returns the new list."""

    import json

    from ...config import app_config

    history = _upsert_search_history(
        _decode_search_history(app_config.get_ui_value(SEARCH_HISTORY_KEY, "[]")),
        {"keyword": str(keyword or "").strip(), "source": source, "scope": scope, "sort": sort, "genre": genre,
         **hanime.history()},
        app_config.search_history_limit,
    )
    app_config.set_ui_value(SEARCH_HISTORY_KEY, json.dumps(history, ensure_ascii=False, separators=(",", ":")))
    return history


def search_history_label(entry: dict[str, str]) -> str:
    from ...i18n import tr
    from .options import scope_items, sort_choices, source_label

    keyword = entry.get("keyword", "") or tr("Latest videos", "最新视频", "最新動画")
    scopes = dict((key, label) for label, key in scope_items())
    scope = scopes.get(entry.get("scope", "videos"), entry.get("scope", "videos"))
    source_key = entry.get("source", "oreno3d")
    source = source_label(source_key, short=True) if source_key in ("iwara", "oreno3d", hanime1.SOURCE) else source_key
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
    return f"{keyword} · {scope} · {source}"


def clear_search_history() -> None:
    from ...config import app_config

    app_config.set_ui_value(SEARCH_HISTORY_KEY, "[]")
