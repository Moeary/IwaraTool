"""Home on a Jellyfin or Emby server: where "More ›" goes, and a shelf in full."""
from __future__ import annotations

import flet as ft

from ....core import mediaserver
from ....core.mediaserver import browse
from ... import routes
from ...components.cover_size import CoverSizeSlider
from ...components.media_items import ItemGrid, SignInPrompt, card_menu, open_item  # noqa: F401 - card_menu re-exported
from ...components.page_frame import PageFrame
from ...stores.app_state import subscribe, use_shell
from ...stores.home import RowControls
from ...stores.media_browse import ItemList
from ...stores.media_home import LATEST, LIBRARIES, is_library_row, load_shelf, section_kind


def show_more(shell, row: RowControls) -> None:
    """A library's latest, or a library row, opens the library; any other shelf, in full."""
    kind = shell.state.media_server
    tab = row.feed.tab
    value = dict(tab.params).get("value", "")
    if is_library_row(row.section) and value:  # the library, in the row's order
        sort = dict(tab.params).get("sort", "")
        shell.open(routes.route(routes.DETAIL, "video", mediaserver.key(kind, value), f"sort-{sort}"))
        return
    if section_kind(row.section) == LATEST and value:
        open_item(shell, mediaserver.key(kind, value))
        return
    shell.open(routes.route(routes.HOME, row.section.id, tab.id))


@ft.component
def ShelfPage(section_id: str, tab_id: str):
    shell = use_shell()
    kind = shell.state.media_server
    session = shell.media_accounts[kind]
    subscribe(session.state)
    store = shell.media_homes[kind]
    row = store.row(section_id)
    items, _ = ft.use_state(lambda: ItemList(shell, kind))
    epoch = session.state.epoch

    def start() -> None:
        if row is None or not session.signed_in:
            return
        section, tab = row.section, row.section.tab(tab_id)
        page_size = 200 if section_kind(section) in (LATEST, LIBRARIES) else browse.PAGE_SIZE
        items.page_size = page_size
        shell.page.run_task(items.load, lambda start, limit: load_shelf(kind, section, tab, start, limit))

    ft.use_effect(start, [section_id, tab_id, epoch])
    if row is None:
        return PageFrame(title=routes.label(routes.HOME), body=ft.Container())
    title = row.section.title
    tab = row.section.tab(tab_id)
    if len(row.section.tabs) > 1:
        title = f"{title} · {tab.label}"
    body = ItemGrid(items, scroll_key=f"{kind}:shelf:{section_id}:{tab_id}") if session.signed_in else SignInPrompt(kind)
    return PageFrame(title=title, body=body, actions=[CoverSizeSlider()])
