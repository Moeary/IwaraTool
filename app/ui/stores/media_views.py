"""How each Jellyfin / Emby container page was left, so coming back finds it as it was.

A library, folder or series page opened from a card and left for an item comes back on Back with
its view (titles, folders, every video), sort, filters and the cards already loaded, in the same
order (a random one too) and at the same scroll position. The last few pages are kept in this
window; a library's view and sort are also saved for the next start, as the server's own web
client does.
"""
from __future__ import annotations

import json
from collections import OrderedDict
from dataclasses import dataclass, replace

from ...config import app_config
from ...core.mediaserver import browse
from ...logging_setup import get_logger
from .media_browse import ItemList

logger = get_logger(__name__)

KEPT = 12  # container pages remembered in a window
SAVED = 200  # libraries whose view and sort are kept across starts
_SETTING = "mediaserver_views"


@dataclass
class ContainerView:
    epoch: int  # the sign-in it was read with
    mode: str
    query: browse.Query
    items: ItemList


def _saved() -> dict:
    try:
        data = json.loads(str(app_config.get_ui_value(_SETTING, "") or "{}"))
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


class MediaViews:
    def __init__(self):
        self._views: OrderedDict[str, ContainerView] = OrderedDict()

    def get(self, key: str, epoch: int) -> ContainerView | None:
        view = self._views.get(key)
        if view is None or view.epoch != epoch:
            return None
        self._views.move_to_end(key)
        return view

    def put(self, key: str, view: ContainerView) -> None:
        self._views[key] = view
        self._views.move_to_end(key)
        while len(self._views) > KEPT:
            self._views.popitem(last=False)

    def clear(self) -> None:
        self._views.clear()

    def stale(self, kind: str) -> None:
        """Something of ``kind`` was played or marked: kept lists read the server again on return
        (keeping their view, sort and filters); a random order is kept as it was."""
        for view in self._views.values():
            if view.items.kind == kind and view.query.sort != "Random":
                view.items.source = None

    # ── a library's view and sort across starts ───────────────────────────────

    @staticmethod
    def remembered(key: str) -> tuple[str, str, bool] | None:
        """``(mode, sort, descending)`` saved for a library, or None."""
        entry = _saved().get(key)
        if not isinstance(entry, dict):
            return None
        mode, sort = entry.get("mode"), entry.get("sort")
        if not isinstance(mode, str) or not isinstance(sort, str):
            return None
        return mode, sort, bool(entry.get("descending"))

    @staticmethod
    def remember(key: str, mode: str, query: browse.Query) -> None:
        data = _saved()
        data.pop(key, None)
        data[key] = {"mode": mode, "sort": query.sort, "descending": query.descending}
        while len(data) > SAVED:
            data.pop(next(iter(data)))
        try:
            app_config.set_ui_value(_SETTING, json.dumps(data, ensure_ascii=False))
        except Exception:
            logger.debug("Saving a library's view failed", exc_info=True)


def starting_view(listing_for, key: str, library: bool) -> tuple[str, browse.Query]:
    """The view and query a container page opens with: a library's saved view and sort, else the default.

    ``listing_for(mode)`` gives the container's ``browse.Listing`` for a view."""
    remembered = MediaViews.remembered(key) if library else None
    if remembered is None:
        listing = listing_for("")
        return listing.mode, listing.query
    mode, sort, descending = remembered
    listing = listing_for(mode)
    query = listing.query
    if sort in listing.sorts:
        query = replace(query, sort=sort, descending=descending)
    return listing.mode, query
