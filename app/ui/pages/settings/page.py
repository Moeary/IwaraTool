"""Settings: groups by purpose, and the cards of the chosen one.

Wide windows show the group list beside the cards; phones list the groups and
open ``/settings/<group>``.  The groups are the new interface's own
(``presentation/settings/groups.py``): the shared ones, "Manage sites" and one
page per site in use.  Old links that name a Classic category or a card still
land on the right group.  Every change saves at once, so there is no "Save all"
button.  ``/settings/rows/<site>`` customizes that site's Home.
"""
from __future__ import annotations

import flet as ft

from ....config import app_config
from ....core import hanime1, providers
from ....i18n import tr
from ....presentation.settings import groups
from ... import layout, routes
from ...components.card_columns import card_columns
from ...components.field_clear import clear_suffix
from ...components.list_detail import ListDetail
from ...components.navigation import SETTINGS_GROUP_ICONS as ICONS
from ...components.page_frame import PageFrame
from ...icons import AppIcon
from ...stores.app_state import subscribe, use_shell
from ...theme import palette_for, text_style
from ...tokens import TYPE, Radius, Size, Space
from .cards import CARDS
from .home_rows import HomeRowsPage
from .media_home_rows import MediaHomeRowsPage

NAV_WIDTH = 248
LIST_WIDTH_KEY = "flet_settings_list_width"

DESKTOP_CARDS = {"ffmpeg", "window"}  # cards that only mean something on the desktop
# This device's download settings: the NAS's own apply while downloads go there (core/remote).
SERVER_CARDS = {"paired_devices"}  # only the server has devices paired with it
LOCAL_DOWNLOAD_CARDS = {"behavior", "concurrency", "download_policy", "aria2", "download_dir"}


def cards_of(group: groups.Group, *, desktop: bool, remote: bool = False, server: bool = False) -> tuple[str, ...]:
    shown = tuple(c for c in group.cards
                  if (desktop or c not in DESKTOP_CARDS) and groups.card_shown(c)
                  and not (remote and c in LOCAL_DOWNLOAD_CARDS) and not (server and c == "nas")
                  and not (not server and c in SERVER_CARDS))
    if group.provider and not any(site.enabled() for site in providers.BROWSE_SITES.values()
                                  if site.provider == group.provider):
        return shown[:1]  # a site that is off: the card that turns it on
    return shown


def rows_editor(parts: list[str], provider: str) -> ft.Control | None:
    """``rows/<site>[/<row>]`` edits that site's Home rows; the older ``home/rows`` those of the site browsed."""
    if parts[:2] == ["home", "rows"]:
        parts = ["rows", provider, *parts[2:]]
    if parts[:1] != ["rows"] or len(parts) < 2:
        return None
    site = parts[1]
    if site in providers.MEDIA_SERVERS:
        return MediaHomeRowsPage(site, key=f"home-rows:{site}")
    if site in (providers.IWARA, hanime1.SOURCE):
        return HomeRowsPage(site, parts[2] if len(parts) > 2 else "", key=f"home-rows:{site}")
    return None


@ft.component
def GroupCards(key: str, width: float):
    shell = use_shell()
    subscribe(shell.state)  # connecting to a NAS (state.nas) changes which download cards show
    desktop = shell.state.layout.is_desktop
    group = groups.find(key, desktop=desktop) or groups.groups()[0]
    controls = [CARDS[name](key=f"card:{name}")
                for name in cards_of(group, desktop=desktop, remote=shell.remote, server=shell.caps.server) if name in CARDS]
    # Two columns when the pane is wide enough, so the right half is not left empty.
    return card_columns(controls, width)


@ft.component
def SearchResults(query: str, width: float):
    """The cards whose title (or group) matches ``query``, from every group, each under its group's name."""
    shell = use_shell()
    subscribe(shell.state)
    desktop = shell.state.layout.is_desktop
    palette = palette_for(shell.page)
    shown = [(g, c) for g in groups.every(desktop=desktop)
             for c in cards_of(g, desktop=desktop, remote=shell.remote, server=shell.caps.server) if c in CARDS]
    found = groups.search(query, shown)
    if not found:
        return ft.Container(padding=ft.Padding.only(top=Space.LG), content=ft.Text(
            tr(f"No settings match “{query.strip()}”.", f"没有与“{query.strip()}”匹配的设置。",
               f"「{query.strip()}」に一致する設定はありません。"),
            style=text_style(TYPE.body, color=palette.on_surface_variant)))
    return card_columns([
        ft.Column(spacing=Space.XS, horizontal_alignment=ft.CrossAxisAlignment.STRETCH, controls=[
            ft.Text(group.title, style=text_style(TYPE.meta, color=palette.on_surface_variant)),
            CARDS[name](key=f"card:{name}"),
        ])
        for group, name in found
    ], width)


def search_field(query: str, set_query) -> ft.Control:
    return ft.TextField(
        value=query, dense=True, prefix_icon=AppIcon.SEARCH,
        hint_text=tr("Search settings", "搜索设置", "設定を検索"),
        on_change=lambda e: set_query(e.control.value or ""),
        suffix=clear_suffix(lambda _e: set_query("")) if query else None,
        key="settings-search",
    )


@ft.component
def GroupList(selected: str, on_pick):
    shell = use_shell()
    palette = palette_for(shell.page)
    two_pane = shell.state.layout.two_pane

    def item(g: groups.Group) -> ft.Control:
        chosen = two_pane and g.key == selected
        return ft.Container(
            padding=ft.Padding.symmetric(horizontal=Space.MD, vertical=Space.SM + 2), border_radius=Radius.CONTROL,
            bgcolor=palette.primary_container if chosen else None,
            on_click=lambda _e, k=g.key: on_pick(k), tooltip=g.summary if two_pane else None,
            content=ft.Row(spacing=Space.MD, controls=[
                ft.Icon(ICONS[g.key].pick(chosen), size=Size.ICON),
                ft.Column(spacing=0, expand=True, controls=[
                    ft.Text(g.title, style=text_style(TYPE.label)),
                    *([] if two_pane else [ft.Text(g.summary, style=text_style(TYPE.meta, color=palette.on_surface_variant))]),
                ]),
            ]),
        )

    every = groups.visible(desktop=shell.state.layout.is_desktop)

    def heading(section: str) -> ft.Control:
        return ft.Container(padding=ft.Padding.only(left=Space.MD, top=Space.SM, bottom=Space.XXS), content=ft.Text(
            groups.section_title(section), style=text_style(TYPE.meta, color=palette.on_surface_variant)))

    listed: list[ft.Control] = []
    for section in (groups.GENERAL, groups.SITES):
        members = [g for g in every if g.section == section and g.key != "about"]
        if members:
            listed += [heading(section), *[item(g) for g in members]]
    # "About" ends the list and scrolls with it: pinned to the foot it covered the last site.
    listed += [ft.Divider(height=Space.LG), *[item(g) for g in every if g.key == "about"], ft.Container(height=Space.SM)]
    return ft.ListView(expand=True, spacing=Space.XXS, controls=listed)


@ft.component
def SettingsPage(destination: str, path: str):
    shell = use_shell()
    route = routes.parse(path)
    parts = list(route.parts)
    editor = rows_editor(parts, shell.state.provider)
    if editor is not None:
        return editor
    view = shell.state.layout
    desktop = view.is_desktop
    remembered, set_remembered = ft.use_state(
        lambda: str(app_config.get_ui_value(groups.GROUP_KEY, "appearance") or "appearance"))
    query, set_query = ft.use_state("")
    searching = bool(query.strip())
    # "Account settings" from anywhere opens the page of the site in use.
    name = groups.site_group(shell.state.provider) if parts[:1] == ["account"] else parts[0] if parts else ""
    asked = groups.find(name, desktop=desktop)

    def pick(key: str) -> None:
        set_query("")  # a group picked from the list replaces the search results
        app_config.set_ui_value(groups.GROUP_KEY, key)
        if not view.two_pane:
            shell.open(routes.route(routes.SETTINGS, key))
            return
        # Side by side, picking a group is not a step: stay at /settings and show the group.
        set_remembered(key)
        shell.navigator.show(routes.route(routes.SETTINGS))

    if not view.two_pane:
        if asked is None:
            found = (SearchResults(query, view.body_width(layout.MAX_WIDTH_FORM), key="settings-results") if searching
                     else GroupList("", pick))
            return PageFrame(title=routes.label(routes.SETTINGS), max_width=layout.MAX_WIDTH_FORM,
                             body=ft.Column(expand=True, spacing=Space.MD,
                                            horizontal_alignment=ft.CrossAxisAlignment.STRETCH, controls=[
                                 search_field(query, set_query), ft.Container(expand=True, content=found)]))
        return PageFrame(title=asked.title, max_width=layout.MAX_WIDTH_FORM,
                         body=GroupCards(asked.key, view.body_width(layout.MAX_WIDTH_FORM),
                                         key=f"cards:{asked.key}"))
    current = asked or groups.find(remembered, desktop=desktop) or groups.groups()[0]
    palette = palette_for(shell.page)

    def detail(width: float) -> ft.Control:
        if searching:
            return ft.Column(expand=True, spacing=Space.SM, controls=[
                ft.Text(tr("Search results", "搜索结果", "検索結果"), style=text_style(TYPE.section_title_compact)),
                ft.Container(expand=True, content=SearchResults(query, width, key="settings-results")),
            ])
        return ft.Column(expand=True, spacing=Space.SM, controls=[
            ft.Text(current.title, style=text_style(TYPE.section_title_compact)),
            ft.Text(current.summary, style=text_style(TYPE.meta, color=palette.on_surface_variant)),
            ft.Container(expand=True, content=GroupCards(current.key, width, key=f"cards:{current.key}")),
        ])

    groups_pane = ft.Column(expand=True, spacing=Space.SM, controls=[
        search_field(query, set_query),
        ft.Container(expand=True, content=GroupList("" if searching else current.key, pick)),
    ])
    body = ListDetail(groups_pane, detail, total_width=view.body_width(layout.MAX_WIDTH_GRID),
                      store_key=LIST_WIDTH_KEY, default=NAV_WIDTH, key="settings-groups")
    return PageFrame(title=routes.label(routes.SETTINGS), body=body, max_width=layout.MAX_WIDTH_GRID)
