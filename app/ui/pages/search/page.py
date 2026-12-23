"""Search: source, keyword, scope and sort over one cover grid.

Phones read the next page when the grid reaches its end; wider windows page
with buttons.  Selections can be saved locally or downloaded.
"""
from __future__ import annotations

import flet as ft

from ... import routes
from ...components.page_frame import PageFrame
from ...components.scroll_collapse import use_scroll_collapse
from ...components.selection_bar import SelectionBar
from ...stores.app_state import subscribe, use_shell
from ...tokens import Space
from .controls import OptionsRow, QueryBar, Suggestions
from .results import SCOPE, Results, StatusLine


@ft.component
def SearchPage(destination: str, path: str):
    shell = use_shell()
    state = shell.search.state
    subscribe(state)

    def first_visit() -> None:
        if not state.searched and not state.loading and not state.keyword.strip():
            shell.search.auto_search()  # opening the page shows results, as the classic page does

    # (DLsite Play and the media servers list nothing before a sign-in, which may come back after the page opened.)
    ft.use_effect(first_visit, [shell.state.browse_site.key, shell.state.dlsite_signed_in,
                                shell.state.server_names.get(shell.state.provider, "")])
    # Options hidden: the header leaves while the covers scroll down and returns on the way up.
    link = shell.search.link_target()
    collapsed, on_scroll = use_scroll_collapse(reveal_on_scroll_up=True, enabled=not state.options_open and not link)
    body = ft.Column(
        expand=True,
        spacing=Space.SM,
        controls=[
            Suggestions(key="suggestions"),
            *([OptionsRow(key="options")] if state.options_open and not link else []),
            StatusLine(key="status"),
            *([SelectionBar(shell.search, SCOPE, key="selection")] if state.selecting else []),
            Results(on_scroll, key="results"),
        ],
    )
    return PageFrame(title=routes.label(routes.SEARCH), body=body, title_content=QueryBar(key="query"),
                     compact_header=True, hide_header=collapsed, show_account=shell.state.layout.content_width >= 440)
