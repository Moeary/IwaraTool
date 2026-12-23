"""The frame every page sits in: header (back, title, actions) over a width-limited body.

On phones (bottom bar) the header doubles as the app bar and carries the
account button; on wider windows the account button lives in the rail.  The
pages that follow the site (Home, Subscriptions) show its name there instead of
their own, which the bar below gives, and change it from there.
"""
from __future__ import annotations

import flet as ft

from ...i18n import tr
from .. import layout, routes
from ..icons import AppIcon
from ..stores.app_state import use_shell
from ..theme import text_style
from ..tokens import TYPE, Space
from .navigation import account_button
from .site_switcher import site_title


@ft.component
def PageFrame(
    title: str,
    body: ft.Control,
    actions: list[ft.Control] | None = None,
    max_width: float = layout.MAX_WIDTH_GRID,
    scroll: bool = False,
    below: ft.Control | None = None,  # under the title row (the Tools tabs)
    compact_header: bool = False,
    show_account: bool = True,  # narrow search keeps account access in the drawer
    title_content: ft.Control | None = None,  # takes the title's place (Search puts its query bar there)
    hide_header: bool = False,  # scrolled away (components/scroll_collapse.py)
):
    shell = use_shell()
    state = shell.state
    # Phones, and landscape phones (little height): the smaller title and tighter header.
    compact = (compact_header or state.layout.width_class == layout.WIDTH_COMPACT
               or state.layout.height_class == layout.HEIGHT_COMPACT)
    padding = state.layout.page_padding
    leading: list[ft.Control] = []
    if state.can_back or shell.secondary_page():
        leading.append(
            ft.IconButton(
                icon=AppIcon.BACK,
                tooltip=tr("Back", "返回", "戻る"),
                on_click=lambda _e: shell.back(),
            )
        )
    elif state.layout.nav_mode == layout.NAV_BAR:
        # Phones: the drawer with every destination and the settings groups (components/nav_drawer.py).
        leading.append(
            ft.IconButton(
                icon=AppIcon.MENU,
                tooltip=tr("Menu", "菜单", "メニュー"),
                on_click=lambda _e: shell.open_drawer(),
            )
        )
        if title_content is None and state.destination in routes.BROWSING:
            title_content = site_title(shell)
    trailing = list(actions or [])
    if show_account and state.layout.nav_mode == layout.NAV_BAR:
        trailing.append(account_button(shell))
    header = ft.Container(
        padding=ft.Padding.only(
            left=padding - (Space.SM if leading else 0),
            right=padding - Space.SM,
            top=Space.XS if compact else Space.LG,
            bottom=Space.XS if compact else Space.SM,
        ),
        content=ft.Column(spacing=Space.SM, controls=[c for c in (ft.Row(
            spacing=Space.XS,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                *leading,
                ft.Container(expand=True, content=title_content) if title_content is not None else ft.Text(
                    title,
                    style=text_style(TYPE.page_title_compact if compact else TYPE.page_title),
                    max_lines=1,
                    overflow=ft.TextOverflow.ELLIPSIS,
                    expand=True,
                ),
                *trailing,
            ],
        ), below) if c is not None]),
    )
    content = ft.Container(
        expand=True,
        padding=ft.Padding.only(left=padding, right=padding, bottom=padding),
        content=body,
    )
    # Hidden, not removed: the body keeps its place in the tree, so its grid keeps the scroll offset.
    header.visible = not hide_header
    if hide_header:
        content.padding = ft.Padding.only(left=padding, right=padding, bottom=padding, top=Space.XS)
    column = ft.Column(
        expand=True,
        spacing=0,
        scroll=ft.ScrollMode.AUTO if scroll else None,
        controls=[header, content],
    )
    return ft.Container(
        expand=True,
        alignment=ft.Alignment.TOP_CENTER,
        content=ft.Container(
            expand=True,
            width=None if state.layout.content_width <= max_width else max_width,
            content=column,
        ),
    )
