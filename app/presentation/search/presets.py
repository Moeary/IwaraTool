"""Named searches use the same query fields as history, without its retention limit."""
from __future__ import annotations

import json
from dataclasses import dataclass

from ...core import hanime1, providers
from ...core.hanime1.parsing import parse_search_link
from ...i18n import tr
from ..clipboard_links import browse_link
from . import options
from .hanime import match_tag
from .history_entries import history_site, normalize_entry, query_entry, query_key, search_history_label
from .request import request_problem

NAME_LIMIT = 64


@dataclass(frozen=True, slots=True)
class SearchPreset:
    name: str
    entry: dict[str, str]

    def with_keyword(self, text: str) -> tuple[dict[str, str] | None, str]:
        """An ad hoc variant, without changing the saved query or silently opening a link."""
        keyword = text.strip()
        if "://" in keyword:
            return None, tr("Enter a keyword instead of a link.", "换词搜索只接受关键词。", "リンクではなくキーワードを入力してください。")
        source, scope = self.entry["source"], self.entry["scope"]
        if problem := request_problem(scope, source, keyword):
            return None, problem[1]
        variant = dict(self.entry, keyword=keyword)
        orders = [key for _, key in options.sort_choices(source, scope, keyword)]
        if variant["sort"] not in orders:
            variant["sort"] = orders[0]
        return variant, ""


def quick_label() -> str:
    return tr("Quick search", "快捷搜索", "クイック検索")


def saved_label() -> str:
    return tr("Saved searches", "常用搜索", "保存した検索")


def clean_name(value: object) -> str:
    name = value.strip() if isinstance(value, str) else ""
    return name if len(name) <= NAME_LIMIT and all(c.isprintable() or c in "\u3000\u200d" for c in name) else ""


def savable_entry(site: str, entry: object) -> dict[str, str] | None:
    """Never turn a malformed shortcut into a query against a different provider or host."""
    if site not in providers.BROWSE_SITES or not isinstance(entry, dict):
        return None
    if not all(isinstance(k, str) and isinstance(v, str) for k, v in entry.items()):
        return None
    source, scope = entry.get("source"), entry.get("scope")
    if source not in providers.SEARCH_SOURCES or scope not in options.supported_scopes(source):
        return None
    if history_site(entry) != site or "keyword" not in entry or "sort" not in entry:
        return None
    if source == providers.IWARA:
        # Legacy history rows may lack a host. Persist the inferred one explicitly.
        if entry.get("site", site) != site:
            return None
        entry = {**entry, "site": site}
    keyword = entry.get("keyword", "").strip()
    if "://" in keyword:
        # A shared results URL is a set of editable conditions. Work links are one-time actions.
        if source == hanime1.SOURCE and (filters := parse_search_link(keyword)):
            entry = query_entry(site, filters.keyword, source, scope, filters.sort, filters.genre, filters.hanime)
        elif (link := browse_link(keyword)) and link.kind == "playlist" and link.site == site:
            if source == providers.IWARA and scope == "playlists":
                entry = dict(entry, keyword=link.url)
            else:
                return query_entry(site, link.url, providers.IWARA, "playlists", "date")
        else:
            return None
    item = normalize_entry(entry)
    if item is None or item["sort"] not in {k for _, k in options.sort_choices(source, scope, item["keyword"])}:
        return None
    return item


def decode_presets(site: str, raw: object) -> tuple[SearchPreset, ...]:
    try:
        rows = json.loads(raw) if isinstance(raw, str) else raw
    except (ValueError, RecursionError):
        return ()
    if not isinstance(rows, list):
        return ()
    result = []
    names, queries = set(), set()
    for row in rows:
        if not isinstance(row, dict):
            continue
        name = clean_name(row.get("name"))
        item = savable_entry(site, row.get("entry"))
        if not name or not item or name.casefold() in names or query_key(item) in queries:
            continue
        names.add(name.casefold())
        queries.add(query_key(item))
        result.append(SearchPreset(name, item))
    return tuple(result)


def encode_presets(items: tuple[SearchPreset, ...]) -> str:
    rows = [{"name": item.name, "entry": item.entry} for item in items]
    return json.dumps(rows, ensure_ascii=False, separators=(",", ":"))


def suggested_name(entry: dict[str, str]) -> str:
    title = entry.get("keyword") or search_history_label(entry).rsplit(" · ", 1)[0]
    if (link := browse_link(title)) and link.kind == "playlist":
        title = tr(f"Playlist {link.key}", f"播放列表 {link.key}", f"プレイリスト {link.key}")
    return title[:NAME_LIMIT].strip()


def matches(entry: dict[str, str], label: str, text: str, name: str = "") -> bool:
    """Include every tag, even when the summary elides all but the first three."""
    haystack = " ".join((name, label, entry.get("tags", ""), entry.get("genre", "")))
    return all(match_tag(haystack, term) for term in text.split())


def name_issue(name: str, items: tuple[SearchPreset, ...], previous: SearchPreset | None = None) -> str:
    name = clean_name(name)
    if not name:
        return tr(f"Enter a name up to {NAME_LIMIT} characters.", f"请输入不超过 {NAME_LIMIT} 字的名称。",
                  f"名前を {NAME_LIMIT} 文字以内で入力してください。")
    if any(item != previous and item.name.casefold() == name.casefold() for item in items):
        return tr("This site already has a search with that name.", "本站已有同名搜索，请换个名称。",
                  "このサイトではすでにその名前を使っています。")
    return ""


class SearchChoices:
    """Index this dialog's labels once. Never keep query text in a process-wide cache."""

    def __init__(self, saved: tuple[SearchPreset, ...], recent: list[dict[str, str]]):
        self.keys = {query_key(item.entry) for item in saved}
        self.saved = [(item, search_history_label(item.entry)) for item in saved]
        self.recent = [(entry, search_history_label(entry)) for entry in recent if query_key(entry) not in self.keys]

    def named(self, text: str) -> list[tuple[SearchPreset, str]]:
        names = [(item, label) for item, label in self.saved if matches(item.entry, label, text, item.name)]
        if text:
            key = text.casefold()
            names.sort(key=lambda pair: pair[0].name.casefold() != key)
        return names

    def history(self, text: str) -> list[tuple[dict[str, str], str]]:
        if not text:
            return self.recent
        return [(entry, label) for entry, label in self.recent if matches(entry, label, text)]
