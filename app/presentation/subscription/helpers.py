"""Formatting, parsing and sorting helpers for subscriptions, without a UI framework.

Colours are returned as semantic role names (``success``, ``info``, ``warning``,
``danger``, ``neutral``, ``purple``, ``text_secondary``); each interface maps
them to its own colours.
"""
from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlparse

from ...i18n import tr
from ...core import site as sites


def _title_matcher(query: str, *, regex_mode: bool):
    """Build a title predicate for the transient subscription-list search."""
    if regex_mode:
        pattern = re.compile(query, re.IGNORECASE)
        return lambda title: bool(pattern.search(str(title or "")))
    needle = str(query or "").casefold()
    return lambda title: needle in str(title or "").casefold()


def _source_type_label(source_type: str) -> str:
    if source_type == "feed":
        return tr("Feed", "账号流", "フィード")
    if source_type == "author":
        return tr("Author", "作者", "作者")
    if source_type == "playlist":
        return tr("Playlist", "播放列表", "リスト")
    return source_type


def _source_origin_label(source: dict[str, Any]) -> str:
    origin = str(source.get("source_origin", "") or "").strip().casefold()
    source_type = str(source.get("source_type", "") or "").strip().casefold()
    if origin == "oreno3d":
        return tr("Oreno3D author", "Oreno3D 作者", "Oreno3D作者")
    if origin == "account" or source_type == "feed":
        return tr("Iwara account", "Iwara 账户订阅", "Iwaraアカウント")
    if origin == "playlist" or source_type == "playlist":
        return tr("Subscription list", "订阅列表", "購読リスト")
    return tr("Local author", "本地作者", "ローカル作者")


def _source_sort_label(field: str) -> str:
    labels = {
        "title": tr("Display Name", "作者名", "表示名"),
        "created_at": tr("Import Time", "导入时间", "取込日時"),
        "last_checked_at": tr("Last Check", "上次刷新", "最終確認"),
        "new_count": tr("New", "新增", "新規"),
        "undownloaded_count": tr("Missing", "未下载", "未保存"),
        "item_count": tr("Items", "项目", "項目"),
        "source_origin": tr("Subscription Source", "订阅来源", "購読元"),
        "source_key": tr("Username", "用户名", "ユーザー名"),
    }
    return labels.get(str(field or "").strip().casefold(), str(field or ""))


def _source_sort_key(source: dict[str, Any], field: str = "title") -> tuple[Any, ...]:
    """Return a stable key for source-table field sorting.

    ``field`` is intentionally data-oriented so the UI combo can persist a
    compact value without coupling the table to translated labels.
    """

    source_key = str(source.get("source_key", "") or "").casefold()
    source_type = str(source.get("source_type", "") or "").casefold()
    field = str(field or "title").strip().casefold()
    if field == "title":
        title = str(source.get("title", "") or "").casefold()
        return (title or source_key, source_key, source_type)
    if field in {"new_count", "undownloaded_count", "item_count"}:
        try:
            numeric = int(source.get(field, 0) or 0)
        except (TypeError, ValueError):
            numeric = 0
        return (numeric, source_key, source_type)
    value = str(source.get(field, "") or "").casefold()
    return (value, source_key, source_type)


def _source_search_text(source: dict[str, Any]) -> str:
    values = [
        source.get("title", ""),
        source.get("source_key", ""),
        source.get("source_type", ""),
        source.get("source_origin", ""),
        _source_type_label(str(source.get("source_type", "") or "")),
        _source_origin_label(source),
        source.get("created_at", ""),
        source.get("last_checked_at", ""),
        _source_url(source),
    ]
    return " ".join(str(value or "") for value in values).casefold()


def _item_date_key(item: dict[str, Any]) -> str:
    return str(
        item.get("published_at", "")
        or item.get("discovered_at", "")
        or item.get("updated_at", "")
        or ""
    )


def _extract_author_key(text: str) -> str:
    parsed = _parse_iwara_path(text)
    if parsed:
        parts = parsed
        for key in ("user", "profile"):
            if key in parts:
                idx = parts.index(key)
                if idx + 1 < len(parts):
                    return parts[idx + 1]
    return text.strip().strip("/")


def _extract_playlist_key(text: str) -> str:
    parsed = _parse_iwara_path(text)
    if parsed and "playlist" in parsed:
        idx = parsed.index("playlist")
        if idx + 1 < len(parsed):
            return parsed[idx + 1]
    return text.strip().strip("/")


def _detect_source_input(text: str) -> tuple[str, str]:
    lowered = text.strip().lower()
    for prefix in ("playlist:", "list:"):
        if lowered.startswith(prefix):
            return "playlist", text.split(":", 1)[1].strip().strip("/")
    parsed = _parse_iwara_path(text)
    if parsed and "playlist" in parsed:
        return "playlist", _extract_playlist_key(text)
    return "author", _extract_author_key(text)


def _source_url(source: dict[str, Any]) -> str:
    source_type = str(source.get("source_type", "") or "")
    key = str(source.get("source_key", "") or "").strip()
    durable_url = str(source.get("source_url", "") or "").strip()
    if source_type == "author" and durable_url:
        return durable_url
    site = str(source.get("site", "") or "") or None
    if source_type == "author" and key:
        return sites.profile_url(key, site)
    if source_type == "playlist" and key:
        return sites.web_url("playlist", key, site)
    if source_type == "feed":
        return sites.home_url(site) + "subscriptions"
    return ""


def _parse_iwara_path(text: str) -> list[str] | None:
    if "iwara.tv" not in text and "iwara.ai" not in text:
        return None
    normalized = text if "://" in text else f"https://{text.lstrip('/')}"
    try:
        parsed = urlparse(normalized)
    except Exception:
        return None
    return [part for part in parsed.path.split("/") if part]
