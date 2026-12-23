"""One site and content-rating menu on the rail, the drawer, the preferences panel and a phone's page header.

It lists the sites in use, in the user's order; "Manage sites" turns others on.  One flat list: sites in a
submenu beside the content filter's were lost on the way: a mouse moving straight to a site further down crossed
"Content filter", which opened in place of the sites, and the click landed on nothing.
"""
from __future__ import annotations

from collections.abc import Callable

import flet as ft

from ...core import hanime1, providers
from ...core.rating import RATINGS, RATING_ECCHI, rating_label
from ...i18n import tr
from .. import routes
from ..icons import AppIcon, IconPair, SettingsIcon, StateIcon
from ..theme import palette_for, text_style
from ..tokens import TYPE, Radius, Size, Space

SITE_ICONS: dict[str, IconPair] = {
    providers.IWARA: SettingsIcon.SITE_VIDEO,
    hanime1.SOURCE: SettingsIcon.SITE_ANIME,
    providers.ASMR: SettingsIcon.SITE_AUDIO,
    providers.DLSITE: SettingsIcon.SITE_BOUGHT,
    providers.JELLYFIN: SettingsIcon.SITE_SERVER,
    providers.EMBY: SettingsIcon.SITE_SERVER,
}


def site_icon(site: providers.BrowseSite, *, active: bool = False, size: float = Size.ICON,
              color: str | None = None) -> ft.Icon:
    return ft.Icon(SITE_ICONS[site.provider].pick(active), size=size, color=color)


def _check(selected: bool) -> ft.Control:
    return ft.Icon(AppIcon.CHECK, size=Size.ICON_SM, opacity=1 if selected else 0)


def _rating_label(site: providers.BrowseSite, value: str) -> str:
    return "18+" if site.fixed_rating == RATING_ECCHI else rating_label(value)


def _heading(text: str) -> ft.Control:
    return ft.Container(padding=ft.Padding.only(left=Space.MD, right=Space.MD, top=Space.SM, bottom=Space.XXS),
                        content=ft.Text(text, style=text_style(TYPE.meta)))


def _sites(shell, pick: Callable[[str], None]) -> list[ft.Control]:
    current = shell.state.browse_site
    sites = []
    for site in providers.listed(current.key):
        label = site.label + (" · 18+" if site.fixed_rating == RATING_ECCHI else "")
        sites.append(ft.MenuItemButton(
            key=f"site-{site.key}", leading=_check(current.key == site.key),
            content=ft.Row(tight=True, spacing=Space.SM, controls=[
                site_icon(site, active=current.key == site.key), ft.Text(label)]),
            on_click=lambda _e, key=site.key: pick(key),
        ))
    return sites


def manage_text() -> str:
    return tr("Manage sites", "管理站点", "サイトの管理")


def open_manager(shell) -> None:
    shell.open(routes.route(routes.SETTINGS, "sites"))


def _ratings(shell) -> list[ft.Control]:
    """The shared filter; none on a site with one of its own (Hanime1 is 18+, a media server has its own rules)."""
    if shell.state.browse_site.fixed_rating:
        return []
    return [ft.MenuItemButton(
        key=f"rating-{value}", content=ft.Text(rating_label(value)), leading=_check(shell.state.rating == value),
        on_click=lambda _e, value=value: shell.set_rating(value),
    ) for value in RATINGS]


def _menu(shell, pick: Callable[[str], None]) -> list[ft.Control]:
    ratings = _ratings(shell)
    return [
        _heading(tr("Site", "站点", "サイト")), *_sites(shell, pick),
        ft.MenuItemButton(key="manage-sites", leading=_check(False), on_click=lambda _e: open_manager(shell),
                          content=ft.Row(tight=True, spacing=Space.SM, controls=[
                              ft.Icon(AppIcon.TUNE, size=Size.ICON), ft.Text(manage_text() + "…")])),
        *([ft.Divider(height=Space.SM), _heading(tr("Content filter", "分级", "コンテンツ区分")), *ratings]
          if ratings else []),
    ]


def _menu_button(shell, face: ft.Control) -> ft.Control:
    site, state = shell.state.browse_site, shell.state
    hint = tr("Site and content filter", "站点与分级", "サイトとコンテンツ区分")
    return ft.MenuBar(
        style=ft.MenuStyle(padding=0, elevation=0, bgcolor=ft.Colors.TRANSPARENT),
        controls=[ft.SubmenuButton(
            tooltip=f"{hint} · {site.label} · {_rating_label(site, state.rating)}", content=face,
            controls=_menu(shell, shell.pick_site),
            style=ft.ButtonStyle(padding=0, shape=ft.RoundedRectangleBorder(radius=Radius.CONTROL)),
        )],
    )


def site_button(shell, *, compact: bool = False, width: float | None = None) -> ft.Control:
    """The site in use and its content filter; a tap opens the menu of both."""
    state = shell.state
    palette = palette_for(shell.page)
    site = state.browse_site
    own_rules = bool(site.fixed_rating) and site.fixed_rating != RATING_ECCHI  # a media server's: no filter to name
    filtered = state.rating != RATINGS[0] and not own_rules
    rating = ft.Text(_rating_label(site, state.rating), style=text_style(
        TYPE.badge, color=palette.primary if filtered else palette.on_surface_variant))
    if compact:
        face = ft.Column(tight=True, spacing=0, horizontal_alignment=ft.CrossAxisAlignment.CENTER, controls=[
            ft.Row(tight=True, spacing=Space.XXS, controls=[
                site_icon(site, active=True, size=Size.ICON_SM, color=palette.primary),
                ft.Text(site.short, style=text_style(TYPE.badge, color=palette.on_surface))]),
            *([] if own_rules else [rating]),
        ])
    else:
        face = ft.Row(spacing=Space.XS, controls=[
            site_icon(site, active=True, color=palette.primary),
            ft.Text(site.label, expand=True, style=text_style(TYPE.label), max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
            *([] if own_rules else [
                ft.Icon(SettingsIcon.RATING.pick(filtered), size=Size.ICON_SM, color=rating.style.color), rating]),
            ft.Icon(StateIcon.EXPAND.rest, size=Size.ICON_SM, color=palette.on_surface_variant),
        ])
    return _menu_button(shell, ft.Container(
        width=Size.NAV_RAIL - Space.MD if compact else width or 220, height=44,
        alignment=ft.Alignment.CENTER, padding=ft.Padding.symmetric(horizontal=0 if compact else Space.SM),
        bgcolor=palette.field, border_radius=Radius.CONTROL, content=face,
    ))


def site_title(shell) -> ft.Control:
    """A phone's pages that follow the site: its name in the title's place (the bar below names the page)."""
    state = shell.state
    palette = palette_for(shell.page)
    site = state.browse_site
    return _menu_button(shell, ft.Container(
        height=Size.TOUCH_TARGET, padding=ft.Padding.symmetric(horizontal=Space.XS), content=ft.Row(
            tight=True, spacing=Space.XS, controls=[
                site_icon(site, active=True, color=palette.primary),
                ft.Text(site.label, style=text_style(TYPE.page_title_compact), max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS),
                *([ft.Text(_rating_label(site, state.rating), style=text_style(TYPE.badge, color=palette.primary))]
                  if state.rating != RATINGS[0] else []),
                ft.Icon(StateIcon.EXPAND.rest, size=Size.ICON, color=palette.on_surface_variant),
            ])))


def site_chip(shell) -> ft.Control:
    """The same on a phone's Search page, whose header is the query bar: small, before the search options."""
    palette = palette_for(shell.page)
    site = shell.state.browse_site
    return _menu_button(shell, ft.Container(
        height=32, padding=ft.Padding.only(left=Space.SM, right=Space.XS), border_radius=Radius.CONTROL,
        bgcolor=palette.field, alignment=ft.Alignment.CENTER, content=ft.Row(tight=True, spacing=Space.XXS, controls=[
            site_icon(site, active=True, size=Size.ICON_SM, color=palette.primary),
            ft.Text(site.label, style=text_style(TYPE.label)),
            ft.Icon(StateIcon.EXPAND.rest, size=Size.ICON_SM, color=palette.on_surface_variant),
        ])))
