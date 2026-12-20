"""The Home of a Jellyfin / Emby server as the user arranged it.

Two lists, kept per server kind in the UI settings:

* the rows: the four built in (libraries, continue watching, recently added, favorites), which can
  be hidden and moved, and rows of one library's items in a chosen order (newest, random…), which
  can also be removed;
* the libraries' own order, and which of them Home leaves out (the "Libraries" row and the
  "Recently added" tabs follow it).
"""
from __future__ import annotations

import json
import uuid
from dataclasses import asdict, dataclass, field, replace
from typing import Any

from ...i18n import tr
from . import browse

CONTINUE, LATEST, LIBRARIES, FAVORITES, LIBRARY = "continue", "latest", "libraries", "favorites", "library"
BUILT_IN = (LIBRARIES, CONTINUE, LATEST, FAVORITES)
# The orders a library row can show (the server sorts; Random draws again on each load).
ROW_SORTS = ("DateCreated", "Random", "DatePlayed", "PremiereDate", "CommunityRating", "SortName")
MAX_ROWS = 24
LATEST_TABS = 8  # libraries with a tab in Recently added (the first ones in the chosen order)
_SETTING = "mediaserver_home_{kind}"


@dataclass(frozen=True)
class RowSpec:
    id: str  # a built-in row's name, or "library-<hex>"
    what: str
    library: str = ""  # a library row's library id
    library_name: str = ""  # its name when it was added (the title while the server is out of reach)
    sort: str = "DateCreated"
    title: str = ""
    enabled: bool = True

    @property
    def built_in(self) -> bool:
        return self.what != LIBRARY

    def display_title(self, libraries: dict[str, str] | None = None) -> str:
        if self.title:
            return self.title
        if self.what == LIBRARY:
            name = (libraries or {}).get(self.library) or self.library_name or tr("Library", "媒体库", "ライブラリ")
            return f"{name} · {browse.sort_label(self.sort)}"
        return built_in_title(self.what)


@dataclass(frozen=True)
class HomeLayout:
    rows: tuple[RowSpec, ...] = field(default_factory=lambda: default_rows())
    order: tuple[str, ...] = ()  # library ids, first ones first; libraries not named follow in the server's order
    hidden: tuple[str, ...] = ()  # library ids Home leaves out

    def arrange(self, libraries: tuple[tuple[str, str], ...]) -> tuple[tuple[str, str], ...]:
        """The server's libraries in the chosen order, without the hidden ones."""
        place = {ident: n for n, ident in enumerate(self.order)}
        shown = [entry for entry in libraries if entry[0] not in self.hidden]
        return tuple(sorted(shown, key=lambda entry: place.get(entry[0], len(place))))

    def to_json(self) -> dict[str, Any]:
        return {"rows": [asdict(row) for row in self.rows], "order": list(self.order), "hidden": list(self.hidden)}

    @classmethod
    def from_json(cls, data: Any) -> "HomeLayout":
        if not isinstance(data, dict):
            return cls()
        rows: list[RowSpec] = []
        seen: set[str] = set()
        for entry in data.get("rows") or ():
            if not isinstance(entry, dict):
                continue
            what = str(entry.get("what") or "")
            ident = str(entry.get("id") or "")
            if what not in (*BUILT_IN, LIBRARY) or not ident or ident in seen:
                continue
            if what == LIBRARY and not entry.get("library"):
                continue
            sort = str(entry.get("sort") or "DateCreated")
            rows.append(RowSpec(
                id=ident, what=what, library=str(entry.get("library") or ""),
                library_name=str(entry.get("library_name") or ""),
                sort=sort if sort in ROW_SORTS else "DateCreated", title=str(entry.get("title") or "")[:80],
                enabled=bool(entry.get("enabled", True))))
            seen.add(ident)
        # A built-in row missing from what was saved (a newer version added it) comes back at the end.
        rows += [row for row in default_rows() if row.id not in seen]
        strings = lambda key: tuple(dict.fromkeys(str(v) for v in (data.get(key) or ()) if v))  # noqa: E731
        return cls(rows=tuple(rows[:MAX_ROWS + len(BUILT_IN)]), order=strings("order"), hidden=strings("hidden"))


def default_rows() -> tuple[RowSpec, ...]:
    # The libraries first, as the servers' own clients put "My media": the way into each one.
    return tuple(RowSpec(id=what, what=what) for what in BUILT_IN)


def built_in_title(what: str) -> str:
    return {
        LIBRARIES: tr("Libraries", "媒体库", "ライブラリ"),
        CONTINUE: tr("Continue watching", "继续观看", "続きを見る"),
        LATEST: tr("Recently added", "最近添加", "最近追加"),
        FAVORITES: tr("Favorites", "收藏", "お気に入り"),
    }.get(what, what)


def library_row(library: str, name: str, sort: str = "DateCreated") -> RowSpec:
    return RowSpec(id=f"library-{uuid.uuid4().hex[:10]}", what=LIBRARY, library=library, library_name=name,
                   sort=sort if sort in ROW_SORTS else "DateCreated")


def row_query(library: str, collection_type: str, sort: str) -> browse.Query:
    """A library row's items: its titles (movies, series, albums) when the library has such, else
    every video under it, however deep (a library of folders)."""
    titles = browse.library_title_types(collection_type)
    return browse.Query(parent_id=library, recursive=True, types=titles or browse.VIDEO_TYPES, sort=sort,
                        descending=sort not in ("SortName", "Random"))


def load(kind: str) -> HomeLayout:
    from ...config import app_config

    raw = app_config.get_ui_value(_SETTING.format(kind=kind), "")
    try:
        return HomeLayout.from_json(json.loads(raw) if raw else None)
    except (TypeError, ValueError):
        return HomeLayout()


def save(kind: str, layout: HomeLayout) -> None:
    from ...config import app_config

    app_config.set_ui_value(_SETTING.format(kind=kind), json.dumps(layout.to_json(), ensure_ascii=False))


def move(rows: tuple, index: int, step: int) -> tuple:
    target = index + step
    if not 0 <= index < len(rows) or not 0 <= target < len(rows):
        return rows
    items = list(rows)
    items[index], items[target] = items[target], items[index]
    return tuple(items)


def with_row(layout: HomeLayout, index: int, row: RowSpec) -> HomeLayout:
    return replace(layout, rows=tuple(row if n == index else old for n, old in enumerate(layout.rows)))
