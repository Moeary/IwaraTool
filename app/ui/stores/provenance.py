"""The way to what plays: the pages opened before it, as the history keeps them (``play_history.trail``).

When a play starts, the window's back stack (the pages Back would return to) becomes a list of
``(path, label)`` steps, oldest first: "Search “rain” (Jellyfin) › City Lights › Season 1". A step
opens its page again; a search step runs that search again.

Pages that show one thing (a video, a work, a series, an author) name themselves with
``note_place`` so a step reads as that name rather than "Details".
"""
from __future__ import annotations

from urllib.parse import parse_qs, urlencode, urlsplit

from ...i18n import tr
from .. import routes

SEARCH_STEP = "search-step"  # search-step?source=…&scope=…&q=…
PLACES_KEPT = 400
_SKIPPED = {routes.SETTINGS, routes.TOOLS, routes.RULES, routes.REPAIR, routes.DOWNLOADS}


def note_place(shell, title: str, path: str = "") -> None:
    """The page showing now is called ``title`` (for the trails of what is played from it)."""
    if not title:
        return
    places = shell.__dict__.setdefault("place_titles", {})
    where = path or getattr(shell.state, "path", "")
    if not where:
        return
    places.pop(where, None)
    places[where] = title
    while len(places) > PLACES_KEPT:
        places.pop(next(iter(places)))


def _search_step(shell, place=None) -> tuple[str, str] | None:
    """``place``: the search of that step (``SearchPlace``); without one, the Search page's own."""
    state = place if place is not None else getattr(getattr(shell, "search", None), "state", None)
    keyword = str(getattr(state, "keyword", "") or "").strip()
    if not keyword:
        return None
    from ...presentation.search.options import source_label

    source = str(getattr(state, "source", "") or "")
    scope = str(getattr(state, "scope", "") or "videos")
    path = SEARCH_STEP + "?" + urlencode({"source": source, "scope": scope, "q": keyword})
    label = tr(f"Search “{keyword}” ({source_label(source, short=True)})",
               f"搜索“{keyword}”（{source_label(source, short=True)}）",
               f"検索「{keyword}」（{source_label(source, short=True)}）")
    return path, label


def _label(shell, path: str) -> str:
    places = getattr(shell, "place_titles", {}) or {}
    if path in places:
        return places[path]
    route = routes.parse(path)
    if route.destination == routes.HOME and route.parts:
        return tr("Home row", "首页栏目", "ホームの行")
    if route.destination == routes.LIBRARY and route.parts[:1] == ("played",):
        return tr("Play history", "播放历史", "再生履歴")
    return routes.label(route.destination)


def step_for(shell, path: str, place=None) -> tuple[str, str] | None:
    route = routes.parse(path)
    if route.destination in _SKIPPED:
        return None
    if route.destination == routes.SEARCH:
        return _search_step(shell, place) or (path, routes.label(routes.SEARCH))
    return path, _label(shell, path)


def current_trail(shell) -> tuple[tuple[str, str], ...]:
    """The steps that led to the page showing now (itself left out), oldest first."""
    navigator = getattr(shell, "navigator", None)
    if navigator is None:
        return ()
    try:
        entries = navigator.history.entries(navigator.current)
    except Exception:
        return ()
    steps: list[tuple[str, str]] = []
    here = getattr(navigator.current, "path", "")
    for entry in entries:
        state = getattr(entry, "state", None)
        path = state[0] if isinstance(state, tuple) and state else ""
        if not path or path == here:
            continue
        step = step_for(shell, path, state[1] if len(state) > 1 else None)
        if step is None:
            continue
        if steps and steps[-1][0] == step[0]:
            continue
        steps.append(step)
    return tuple(steps[-5:])


def from_history(trail) -> bool:
    """Played again from the history page: the way to it stays what it was."""
    return bool(trail) and routes.parse(trail[-1][0]).parts[:1] == ("played",) and \
        routes.parse(trail[-1][0]).destination == routes.LIBRARY


def open_step(shell, path: str) -> None:
    """Back to a step: its page, or its search run again."""
    if path.startswith(SEARCH_STEP + "?"):
        query = parse_qs(urlsplit(path).query)
        source, scope, keyword = (query.get(name, [""])[0] for name in ("source", "scope", "q"))
        if keyword:
            shell.open_search(lambda: shell.search.search_for(source, keyword, scope or "videos"))
        else:
            shell.open(routes.route(routes.SEARCH))
        return
    shell.open(path)
