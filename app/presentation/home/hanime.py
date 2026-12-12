"""Hanime1 Home preferences. Private feed content is never part of the saved layout."""
from __future__ import annotations

import json
import re
import uuid
from dataclasses import asdict, dataclass

from ...config import app_config
from ...core import hanime1
from ...core.home.feed import MAX_SECTIONS, FeedSection, FeedTab
from ...i18n import tr
from ..search.hanime import genre_label
from ..search.options import sort_choices

ROWS_KEY = f"{hanime1.SOURCE}_home_rows_v1"
UPDATES = "updates"
LATEST = "latest"
RANKINGS = "rankings"
CUSTOM = "custom"
MODES = (UPDATES, LATEST, RANKINGS, CUSTOM)
_ORDERS = {
    LATEST: ("date", "release", "watching"),
    RANKINGS: ("daily", "weekly", "monthly", "views", "ratio"),
}


def mode_label(mode: str) -> str:
    return {
        UPDATES: tr("Subscription updates", "订阅更新", "購読の新着"),
        LATEST: tr("All videos", "全部视频", "すべての動画"),
        RANKINGS: tr("Rankings", "热度排行", "人気ランキング"),
        CUSTOM: tr("Custom search", "自定义搜索", "カスタム検索"),
    }[mode]


def orders() -> dict[str, str]:
    return {key: label for label, key in sort_choices(hanime1.SOURCE, "videos", "")}


@dataclass(frozen=True)
class RowSpec:
    id: str
    mode: str
    title: str = ""
    keyword: str = ""
    genre: str = ""
    sort: str = "date"
    enabled: bool = True

    def to_json(self) -> dict:
        return asdict(self)

    def display_title(self) -> str:
        if self.title:
            return self.title
        if self.mode == CUSTOM:
            return self.keyword or (genre_label(self.genre) if self.genre else orders()[self.sort])
        name = mode_label(self.mode)
        return f"{name} · {genre_label(self.genre)}" if self.genre else name

    def section(self) -> FeedSection:
        if self.mode == UPDATES:
            tabs = (FeedTab(UPDATES, mode_label(UPDATES), "video", (), needs_login=True, mode=UPDATES),)
        else:
            labels = orders()
            tabs = tuple(FeedTab(key, labels[key], "video", (("sort", key), ("genre", self.genre)),
                                 value=self.keyword) for key in _ORDERS.get(self.mode, (self.sort,)))
        return FeedSection(f"{hanime1.SOURCE}_{self.id}", self.display_title(), tabs)


def spec_summary(spec: RowSpec) -> str:
    if spec.mode == UPDATES:
        return tr("Updates from creators you follow", "已关注作者的最新视频", "フォロー中の作者の新着動画")
    return " · ".join([genre_label(spec.genre), *(tab.label for tab in spec.section().tabs),
                        *([spec.keyword] if spec.keyword else [])])


def customize_hint() -> str:
    return tr("Choose and reorder Hanime1 rows, or add a search by keyword and category.",
              "调整 Hanime1 栏目的顺序和显示状态，也可按关键词、分类和排序添加栏目。",
              "Hanime1 の行の表示と順番を変更したり、キーワードやカテゴリーで行を追加できます。")


def default_specs() -> list[RowSpec]:
    return [RowSpec(mode, mode) for mode in (UPDATES, LATEST, RANKINGS)]


def new_id() -> str:
    return uuid.uuid4().hex[:12]


def _text(value, limit: int) -> str:
    return value.strip()[:limit] if isinstance(value, str) and value.isprintable() else ""


def _read(rows) -> list[RowSpec]:
    specs, seen = [], set()
    if not isinstance(rows, list):
        return []
    for row in rows:
        if not isinstance(row, dict) or row.get("mode") not in MODES:
            continue
        mode = row["mode"]
        key = _text(row.get("id"), 40)
        if not re.fullmatch(r"[A-Za-z0-9_-]+", key) or key in seen:
            continue
        if mode == UPDATES and any(s.mode == UPDATES for s in specs):
            continue
        keyword = _text(row.get("keyword"), 120) if mode == CUSTOM else ""
        genre = row.get("genre") if mode != UPDATES and row.get("genre") in hanime1.GENRES else ""
        sort = _text(row.get("sort"), 16)
        if mode != CUSTOM or sort not in hanime1.SORTS:
            sort = "date"
        specs.append(RowSpec(key, mode, _text(row.get("title"), 60), keyword, genre, sort,
                             enabled=row.get("enabled", True) is not False))
        seen.add(key)
        if len(specs) == MAX_SECTIONS:
            break
    return specs


def load_specs(store=app_config) -> list[RowSpec]:
    saved = store.get_ui_value(ROWS_KEY, "")
    if not saved:
        # Preserve an explicitly chosen chart/category from earlier dual-site builds.
        rows = default_specs()
        chart = _text(store.get_ui_value("hanime1_home_chart", "date"), 16)
        genre = store.get_ui_value("hanime1_home_genre", "")
        chart = chart if chart in hanime1.SORTS else "date"
        genre = genre if genre in hanime1.GENRES else ""
        if chart != "date" or genre:
            rows.append(RowSpec("previous", CUSTOM, genre=genre, sort=chart))
        return rows
    try:
        rows = _read(json.loads(saved) if isinstance(saved, str) else saved)
    except (ValueError, RecursionError):
        return default_specs()
    return rows if any(row.enabled for row in rows) else default_specs()


def save_specs(specs: list[RowSpec], store=app_config) -> None:
    rows = _read([spec.to_json() for spec in specs])
    if not any(row.enabled for row in rows):
        rows = default_specs()
    store.set_ui_value(ROWS_KEY, json.dumps([row.to_json() for row in rows], ensure_ascii=False))
