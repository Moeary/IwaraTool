"""An author: ``/author/<username>``.

The header card has the avatar, the name and the subscribe / follow buttons
(``AuthorStatus``) in one line; below, "Videos / Images" tabs over a paged grid
that can be selected and queued.  Scrolling the grid down leaves a slim line
with the name and the two buttons as icons.
"""
from __future__ import annotations

import asyncio

import flet as ft

from ....core import hanime1, site as sites
from ....i18n import tr
from ....core.home.loading import call_with_client
from ....core.search.normalize import avatar_url
from ....presentation.author import page as author_page
from ....presentation.author.status import clean_username, profile_follow
from ... import layout, routes
from ...components.author_status import author_status_buttons, use_author_status
from ...components.cover import Cover
from ...components.feed_grid import FeedGrid
from ...components.page_frame import PageFrame
from ...components.scroll_collapse import use_scroll_collapse
from ...icons import AppIcon
from ...stores.app_state import use_shell
from ...stores.provenance import note_place
from ...theme import palette_for, text_style
from ...tokens import TYPE, Radius, Space

SCOPE = "subscription"  # the old author page queued with the subscription page's rule
AVATAR = 64
AVATAR_COMPACT = 48
AVATAR_SLIM = 28


@ft.component
def AuthorBody(username: str):
    shell = use_shell()
    palette = palette_for(shell.page)
    compact = shell.state.layout.width_class == layout.WIDTH_COMPACT
    profile, set_profile = ft.use_state(lambda: {"name": "", "avatar": "", "user_id": ""})
    tab_id, set_tab_id = ft.use_state("videos")
    # Scrolling the works down swaps the header card for one slim line (it took half a tablet's height).
    collapsed, on_scroll = use_scroll_collapse()
    note_place(shell, profile["name"] or username)

    async def load_profile() -> None:
        result, error = await asyncio.to_thread(call_with_client, shell.home.manager,
                                                lambda client: client.get_user_profile(username))
        user, _problem = profile_follow(result, error)
        if user is not None:
            set_profile({"name": str(user.get("name") or ""), "avatar": avatar_url(user), "user_id": str(user.get("id") or "")})

    ft.use_effect(load_profile, [username])
    name = profile["name"] or username
    section = author_page.author_section(username, name)
    browser = ft.IconButton(icon=AppIcon.BROWSER, tooltip=author_page.open_on_site_text(),
                            on_click=lambda _e: shell.page.run_task(ft.UrlLauncher().launch_url, sites.profile_url(username)))

    author = use_author_status(username, name, profile["user_id"], profile["avatar"])  # one state for both bars

    def status(icon_only: bool) -> ft.Control:
        return author_status_buttons(author, icon_only=icon_only)

    def names(style) -> ft.Control:
        return ft.Column(spacing=0, expand=True, controls=[
            ft.Text(name, style=text_style(style), max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
            ft.Text(f"@{username}", style=text_style(TYPE.meta, color=palette.on_surface_variant), max_lines=1,
                    overflow=ft.TextOverflow.ELLIPSIS),
        ])

    avatar = Cover("avatar", username, profile["avatar"], AVATAR if not compact else AVATAR_COMPACT, aspect=1, round=True,
                   icon=AppIcon.AUTHOR)
    if compact:
        # Phones: the buttons get their own line under the name.
        full_content: ft.Control = ft.Column(spacing=Space.SM, controls=[
            ft.Row(spacing=Space.MD, vertical_alignment=ft.CrossAxisAlignment.CENTER,
                   controls=[avatar, names(TYPE.section_title_compact), browser]),
            status(False),
        ])
    else:
        full_content = ft.Row(spacing=Space.MD, vertical_alignment=ft.CrossAxisAlignment.CENTER,
                              controls=[avatar, names(TYPE.section_title), status(False), browser])
    full = ft.Container(padding=Space.LG if not compact else Space.MD, border_radius=Radius.CARD, bgcolor=palette.card,
                        content=full_content, visible=not collapsed)
    slim = ft.Container(
        padding=ft.Padding.symmetric(horizontal=Space.MD, vertical=Space.XS), border_radius=Radius.CARD,
        bgcolor=palette.card, visible=collapsed,
        content=ft.Row(spacing=Space.SM, vertical_alignment=ft.CrossAxisAlignment.CENTER, controls=[
            Cover("avatar", username, profile["avatar"], AVATAR_SLIM, aspect=1, round=True, icon=AppIcon.AUTHOR),
            ft.Text(name, style=text_style(TYPE.label), max_lines=1, overflow=ft.TextOverflow.ELLIPSIS, expand=True),
            status(True),
        ]),
    )
    tabs = ft.Row(spacing=Space.SM, visible=not collapsed, controls=[
        ft.Chip(label=tab.label, selected=tab.id == tab_id, show_checkmark=False,
                on_select=lambda _e, tab_id=tab.id: set_tab_id(tab_id))
        for tab in section.tabs
    ])
    if shell.search.hanime_available():
        def find_hanime(_event):
            shell.search.search_for(hanime1.SOURCE, name)
            shell.open(routes.route(routes.SEARCH))

        tabs.controls.append(ft.TextButton(
            content="Hanime1", icon=AppIcon.SEARCH, on_click=find_hanime,
            tooltip=tr("Find creator on Hanime1", "在 Hanime1 查找作者", "Hanime1 で作者を検索")))
        tabs.scroll = ft.ScrollMode.AUTO
    return ft.Column(expand=True, spacing=Space.SM if collapsed else Space.MD, controls=[
        full, slim, tabs,
        ft.Container(expand=True, content=FeedGrid(section, tab_id, shell.state.rating, SCOPE, on_scroll,
                                                   key=f"{username}:{tab_id}")),
    ])


@ft.component
def AuthorPage(destination: str, path: str):
    route = routes.parse(path)
    username = clean_username(route.parts[0] if route.parts else "")
    return PageFrame(title=routes.label(routes.AUTHOR), body=AuthorBody(username, key=username))
