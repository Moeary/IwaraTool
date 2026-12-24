"""Library filtering, sorting, record presentation and export.

Record states come from record_state.compute_record_state. The presentation
rules operate on plain records from either the local or the remote library.
"""
from __future__ import annotations

import csv
import json
import re
import unicodedata
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from typing import Any

from ...core import providers
from ...core import site as sites
from ...core.media_identity import record_site, site_label
from ...core.search.models import SearchVideo
from ...core.search.normalize import normalize_video
from ...core.sqlite_utils import local_time
from ...i18n import tr
from ...logging_setup import get_logger
from ..formatting import short_date
from ..media.cards import CardView, video_card
from .record_state import compute_record_state as compute_record_state
from .record_state import record_search_text

logger = get_logger(__name__)

# ── ways in ──────────────────────────────────────────────────────────────────

SCOPE_ALL = "all"
SCOPE_RECENT = "recent"
SCOPE_UNWATCHED = "unwatched"
SCOPE_AUTHOR = "author"
SCOPES = (SCOPE_ALL, SCOPE_RECENT, SCOPE_UNWATCHED, SCOPE_AUTHOR)
RECENT_DAYS = 30

STATE_ALL, STATE_OK, STATE_MOVED = 0, 1, 2  # the state filter (legacy combo indices)

AUTHOR_SORT_COUNT = "count"  # most videos first
AUTHOR_SORT_NAME = "name"  # A → Z in the UI language's order (pinyin for Chinese)

# Search fields, in the legacy combo's order (``record_search_text`` takes the index).
SEARCH_FIELDS = ("all", "state", "title", "author", "quality", "published", "id", "source_url", "path")

# Sort columns; numbers and dates start newest / largest first.
SORT_COLUMNS = ("state", "title", "author", "quality", "published", "likes", "views", "downloaded", "id", "path", "source_url")
DESCENDING_FIRST = frozenset({"published", "likes", "views", "downloaded"})


def scope_choices() -> list[tuple[str, str, str]]:
    """``(key, label, tooltip)`` for the ways in."""
    return [
        (SCOPE_ALL, tr("All", "全部", "すべて"), ""),
        (SCOPE_RECENT, tr("Recently downloaded", "最近下载", "最近の保存"), tr(
            f"Downloaded in the last {RECENT_DAYS} days", f"最近 {RECENT_DAYS} 天内下载的作品", f"直近 {RECENT_DAYS} 日に保存",
        )),
        (SCOPE_UNWATCHED, tr("Unwatched", "未观看", "未視聴"), tr(
            "Files on disk that were never played from IwaraTool",
            "文件仍在、但从未在 IwaraTool 中播放过的作品",
            "IwaraTool で再生したことのない保存済み動画",
        )),
        (SCOPE_AUTHOR, tr("By author", "按作者", "作者別"), ""),
    ]


def state_choices() -> list[tuple[int, str]]:
    return [
        (STATE_ALL, tr("All States", "全部状态", "全状態")),
        (STATE_OK, tr("OK", "正常", "正常")),
        (STATE_MOVED, tr("Moved", "已移走", "移動済み")),
    ]


def search_field_choices() -> list[tuple[str, str]]:
    labels = (
        tr("All Columns", "全部字段", "全列"),
        tr("State", "状态", "状態"),
        tr("Title", "标题", "タイトル"),
        tr("Author", "作者", "作者"),
        tr("Quality", "画质", "画質"),
        tr("Published", "发布日期", "公開日"),
        "ID",
        tr("Source URL", "来源URL", "元URL"),
        tr("Path", "路径", "パス"),
    )
    return list(zip(SEARCH_FIELDS, labels))


def sort_choices() -> list[tuple[str, str]]:
    """The orders offered outside the table (cards, phone list)."""

    return [
        ("downloaded", tr("Downloaded at", "下载时间", "保存日時")),
        ("published", tr("Published", "发布日期", "公開日")),
        ("title", tr("Title", "标题", "タイトル")),
        ("author", tr("Author", "作者", "作者")),
        ("likes", tr("Likes", "点赞", "いいね")),
        ("views", tr("Views", "播放", "再生")),
    ]


def recent_cutoff(now: datetime | None = None) -> str:
    # downloaded_at is SQLite's CURRENT_TIMESTAMP (UTC, "YYYY-MM-DD HH:MM:SS").
    moment = now or datetime.now(timezone.utc)
    return (moment - timedelta(days=RECENT_DAYS)).strftime("%Y-%m-%d %H:%M:%S")


def scope_accepts(record: dict[str, Any], scope: str, state_key: str, cutoff: str, author: str = "") -> bool:
    if scope == SCOPE_RECENT:
        return str(record.get("downloaded_at", "") or "") >= cutoff
    if scope == SCOPE_UNWATCHED:
        return state_key in ("ok", "remote") and not str(record.get("watched_at", "") or "")
    if scope == SCOPE_AUTHOR and author:
        return str(record.get("author", "") or "") == author
    return True


# ── filtering and counting ───────────────────────────────────────────────────


@dataclass(frozen=True)
class LibraryCounts:
    total: int = 0
    visible: int = 0
    ok: int = 0
    moved: int = 0
    remote: int = 0
    unwatched: int = 0


StateOf = Callable[[dict[str, Any]], tuple[str, str, str]]
TagsOf = Callable[[dict[str, Any]], tuple[str, ...]]


def filter_records(
    records: Iterable[dict[str, Any]],
    *,
    state_of: StateOf,
    query: str = "",
    field: int = 0,
    state_filter: int = STATE_ALL,
    scope: str = SCOPE_ALL,
    author: str = "",
    cutoff: str | None = None,
    tags: Iterable[str] = (),
    tags_of: TagsOf | None = None,
) -> tuple[list[dict[str, Any]], LibraryCounts]:
    """The records that pass the scope, state, tag and text filters, plus the page's counts.

    ``tags`` must all be among the record's ``tags_of`` (NFO genres and tags, else the saved Iwara tags);
    with the "all" field the text query matches a tag too.
    """

    query = str(query or "").strip().lower()
    wanted = {str(tag).casefold() for tag in tags if str(tag).strip()}
    cutoff = recent_cutoff() if cutoff is None else cutoff
    visible: list[dict[str, Any]] = []
    total = ok = moved = remote = unwatched = 0
    for record in records:
        total += 1
        label, state_key, detail = state_of(record)
        if state_key in ("ok", "remote"):
            if state_key == "ok":
                ok += 1
            else:
                remote += 1  # on the aria2 host: neither here nor "moved"
            if not str(record.get("watched_at", "") or ""):
                unwatched += 1
        else:
            moved += 1
        if not scope_accepts(record, scope, state_key, cutoff, author):
            continue
        if state_filter == STATE_OK and state_key not in ("ok", "remote"):
            continue
        if state_filter == STATE_MOVED and state_key != "moved":
            continue
        own = tags_of(record) if tags_of is not None and (wanted or (query and field == 0)) else ()
        if wanted and not wanted <= {tag.casefold() for tag in own}:
            continue
        if query and query not in record_search_text(record, field, (label, state_key, detail)) \
                and not (field == 0 and any(query in tag.lower() for tag in own)):
            continue
        visible.append(record)
    return visible, LibraryCounts(total, len(visible), ok, moved, remote, unwatched)


def summary_parts(counts: LibraryCounts) -> list[tuple[str, int]]:
    return [
        (tr("Records", "记录数", "履歴"), counts.total),
        (tr("Visible", "当前显示", "表示"), counts.visible),
        (tr("OK", "正常", "正常"), counts.ok),
        (tr("Moved", "已移走", "移動済み"), counts.moved),
        *([(tr("On NAS", "远端", "リモート"), counts.remote)] if counts.remote else []),
        (tr("Unwatched", "未观看", "未視聴"), counts.unwatched),
    ]


def summary_text(counts: LibraryCounts) -> str:
    return "  ·  ".join(f"{label} {value}" for label, value in summary_parts(counts))


# ── sorting ──────────────────────────────────────────────────────────────────


def _text(value: Any) -> str:
    return str(value or "").lower()


def _number(value: Any) -> int:
    try:
        return int(value or 0)
    except Exception:
        return 0


def sort_key(record: dict[str, Any], column: str, state: tuple[str, str, str]):
    label, state_key, _detail = state
    if column == "state":
        return (0 if state_key == "ok" else 1, _text(label))
    if column == "title":
        return _text(record.get("title") or record.get("video_id"))
    if column in ("likes", "views"):
        return _number(record.get(column))
    field = {"author": "author", "quality": "quality", "published": "published_at", "downloaded": "downloaded_at",
             "id": "video_id", "path": "file_path"}.get(column)
    if field:
        return _text(record.get(field))
    if column == "source_url":
        return _text(record_url(record))
    return _text(record.get("downloaded_at"))


def sort_records(records: list[dict[str, Any]], column: str, reverse: bool, *, state_of: StateOf) -> list[dict[str, Any]]:
    return sorted(records, key=lambda record: sort_key(record, column, state_of(record)), reverse=reverse)


# ── authors ──────────────────────────────────────────────────────────────────

_NAME_PART = re.compile(r"\d+|.", re.S)


def chinese_name_key(name: str) -> list[tuple]:
    """Digits by value, then Latin A → Z, then Chinese by pinyin.

    GB2312's 3,755 common characters are encoded in pinyin order, and GBK
    keeps that order (rarer characters follow, by radical and stroke).
    """

    key: list[tuple] = []
    for part in _NAME_PART.findall(unicodedata.normalize("NFKC", name).casefold()):
        if part.isascii() and part.isdigit():
            key.append((0, int(part), part))
        elif ord(part) < 0x2E80:  # Latin, Greek, Cyrillic, punctuation…
            key.append((1, part))
        else:
            try:
                key.append((2, part.encode("gbk")))
            except UnicodeEncodeError:
                key.append((3, part))
    return key


def natural_name_key(name: str) -> list[tuple]:
    """Case-insensitive, numbers by value ("2B" before "10A"): the order without a platform collator."""
    return [(0, int(part), part) if part.isascii() and part.isdigit() else (1, part)
            for part in _NAME_PART.findall(unicodedata.normalize("NFKC", name).casefold())]


def sort_authors(
    counts: dict[str, int],
    order: str,
    *,
    language: str,
    name_sort: Callable[[list[tuple[str, int]]], list[tuple[str, int]]] | None = None,
) -> list[tuple[str, int]]:
    """Named authors with their record counts, by count or by name.

    ``name_sort`` orders the names for languages other than Chinese (the Qt
    interface passes its locale collator); the default is ``natural_name_key``.
    """

    names = [(name, n) for name, n in counts.items() if name]
    if language == "zh":
        named = sorted(names, key=lambda pair: (chinese_name_key(pair[0]), pair[0]))
    elif name_sort is not None:
        named = name_sort(names)
    else:
        named = sorted(names, key=lambda pair: (natural_name_key(pair[0]), pair[0]))
    if order == AUTHOR_SORT_NAME:
        return named
    return sorted(named, key=lambda pair: -pair[1])  # stable: equal counts stay in name order


def author_counts(records: Iterable[dict[str, Any]]) -> Counter:
    return Counter(str(r.get("author", "") or "") for r in records)


def all_authors_text(total: int) -> str:
    return tr(f"All authors ({total})", f"全部作者（{total}）", f"すべての作者（{total}）")


# ── records as videos and rows ───────────────────────────────────────────────


def record_url(record: dict[str, Any]) -> str:
    key = str(record.get("video_id") or "")
    owner = providers.media_site(key)
    if owner:
        return owner.media_keys.watch_url(key)
    return str(record.get("source_url") or sites.video_url(key, record_site(record)))


def record_video(record: dict[str, Any]) -> SearchVideo:
    """The post a record was saved from (its stored API answer), or what the record itself knows."""

    video_id = str(record.get("video_id", "") or "")
    owner = providers.media_site(video_id)
    if owner:
        return SearchVideo(
            video_id=video_id, download_video_id=video_id, source_kind=owner.provider,
            source_url=owner.media_keys.watch_url(video_id), title=str(record.get("title") or video_id),
            author_username=str(record.get("author") or ""), published_at=str(record.get("published_at") or ""),
            likes=_number(record.get("likes")), likes_known=record.get("likes") is not None,
            views=_number(record.get("views")),
            duration=float(_number(record.get("duration"))), rating=owner.fixed_rating, downloadable=owner.enabled(),
        )
    try:
        raw = json.loads(str(record.get("raw_json", "") or "") or "{}")
    except (TypeError, ValueError):
        raw = {}
    video = normalize_video(raw) if isinstance(raw, dict) and raw else None
    if video is not None and video.video_id == video_id:
        return replace(video, source_url=record_url(record))
    return SearchVideo(
        video_id=video_id,
        title=str(record.get("title", "") or video_id),
        author_username=str(record.get("author", "") or ""),
        published_at=str(record.get("published_at", "") or ""),
        likes=_number(record.get("likes")),
        views=_number(record.get("views")),
        duration=float(_number(record.get("duration"))),
        source_url=record_url(record),
    )


def saved_post(video_id: str, manager) -> SearchVideo:
    """The post of a downloaded copy as its record knows it: this device's, or the connected NAS's.  Blocking."""
    from ...core.remote import connection

    try:
        record = (connection.active() or manager).history.get_record(video_id, include_raw=True)
    except Exception:
        logger.debug("Reading the record of a downloaded copy failed", exc_info=True)
        record = None
    return record_video({**(record or {}), "video_id": video_id})  # none (a temporary copy, too): its id alone


def record_card(record: dict[str, Any]) -> CardView:
    """A poster card with the local thumbnail first (``cover_local``)."""

    video_id = str(record.get("video_id", "") or "")
    return replace(video_card(record_video(record)), key=f"record:{video_id}", history_id=video_id,
                   cover_local=str(record.get("thumbnail_path", "") or ""))


def record_line(record: dict[str, Any], *, show_site: bool = True) -> str:
    """"author · downloaded date · quality" under the title of a list row."""
    parts = [str(record.get("author", "") or ""), short_date(local_time(record.get("downloaded_at"))),
             str(record.get("quality", "") or "")]
    if show_site:
        parts.insert(0, site_label(record_site(record)))
    return " · ".join(part for part in parts if part)


def record_title(record: dict[str, Any], *, show_site: bool = True) -> str:
    """Desktop table title, including the site when the author alone is ambiguous."""
    video_id = str(record.get("video_id") or "")
    title = str(record.get("title") or video_id)
    return f"{site_label(record_site(record))} · {title}" if show_site else title


def count_text(value: Any) -> str:
    """1.2K / 67.2K for the number columns."""
    from ..media.cards import _format_count

    return "—" if value is None else _format_count(_number(value))


# ── export ───────────────────────────────────────────────────────────────────

HISTORY_CSV_FIELDS = (
    "video_id",
    "title",
    "author",
    "quality",
    "published_at",
    "likes",
    "views",
    "downloaded_at",
    "file_path",
    "storage",  # local / remote (saved by aria2 on a NAS / server)
    "remote_path",
    "source_site",
    "native_id",
    "source_url",
)


def write_history_csv(path: str, records: list[dict[str, Any]]) -> None:
    """Write history rows as UTF-8 CSV with a BOM so Excel opens CJK text."""
    with open(path, "w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(HISTORY_CSV_FIELDS)
        for record in records:
            key = str(record.get("video_id") or "")
            owner = providers.media_site(key)
            native = owner.media_keys.native_id(key) if owner else key
            values = {**record, "source_site": record_site(record), "native_id": native,
                      "source_url": record_url(record), "downloaded_at": local_time(record.get("downloaded_at"))}
            writer.writerow([values.get(field) for field in HISTORY_CSV_FIELDS])


def moved_ids(records: Iterable[dict[str, Any]], state_of: StateOf) -> list[str]:
    return [str(r.get("video_id", "") or "") for r in records if state_of(r)[1] == "moved" and r.get("video_id")]


# ── tags (NFO files and saved Iwara tags) ────────────────────────────────────


def merge_tags(nfo_tags: Iterable[str], saved: Iterable[str]) -> tuple[str, ...]:
    """The NFO's tags first (the user may have edited them), then the saved ones it lacks; case-insensitive."""
    seen: set[str] = set()
    out: list[str] = []
    for tag in (*nfo_tags, *saved):
        text = str(tag or "").strip()
        if text and text.casefold() not in seen:
            seen.add(text.casefold())
            out.append(text)
    return tuple(out)


def tag_counts(records: Iterable[dict[str, Any]], tags_of: TagsOf) -> list[tuple[str, int]]:
    """Every tag with how many records carry it: most used first, then by name."""
    counts: Counter = Counter()
    spelling: dict[str, str] = {}
    for record in records:
        for tag in tags_of(record):
            key = tag.casefold()
            spelling.setdefault(key, tag)
            counts[key] += 1
    return sorted(((spelling[key], count) for key, count in counts.items()), key=lambda item: (-item[1], item[0].casefold()))
