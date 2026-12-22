"""One site and content-rating menu on the rail, drawer and preferences panel.

One flat list.  Sites in a submenu beside the content filter's were lost on the way: a mouse moving
straight to a site further down crossed "Content filter", which opened in place of the sites, and the
click landed on nothing.
"""
from __future__ import annotations

from collections.abc import Callable

import flet as ft

from ...core import providers
from ...core.rating import RATINGS, RATING_ECCHI, rating_label
from ...i18n import tr
from ..icons import AppIcon, SettingsIcon, StateIcon
from ..theme import palette_for, text_style
from ..tokens import TYPE, Radius, Size, Space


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
    for site in providers.choices():
        label = site.label + (f" · {_rating_label(site, site.fixed_rating)}" if site.fixed_rating else "")
        sites.append(ft.MenuItemButton(
            key=f"site-{site.key}", content=ft.Text(label), leading=_check(current.key == site.key),
            on_click=lambda _e, key=site.key: pick(key),
        ))
    return sites


def _ratings(shell) -> list[ft.Control]:
    current = shell.state.browse_site
    values = (current.fixed_rating,) if current.fixed_rating else RATINGS
    return [ft.MenuItemButton(
        key=f"rating-{value}", content=ft.Text(_rating_label(current, value)),
        leading=_check(shell.state.rating == value), disabled=bool(current.fixed_rating),
        on_click=lambda _e, value=value: shell.set_rating(value),
    ) for value in values]


def _menu(shell, pick: Callable[[str], None]) -> list[ft.Control]:
    return [
        _heading(tr("Site", "站点", "サイト")), *_sites(shell, pick),
        ft.Divider(height=Space.SM),
        _heading(tr("Content filter", "分级", "コンテンツ区分")), *_ratings(shell),
    ]


def site_button(shell, *, compact: bool = False, width: float | None = None, stay: bool = False) -> ft.Control:
    """``stay``: a choice keeps the page (Settings shows the chosen site's own); otherwise a page every
    site shares, such as Downloads, gives way to the site's Home."""
    state = shell.state
    palette = palette_for(shell.page)
    site = state.browse_site
    name = site.label
    rating = _rating_label(site, state.rating)
    accent = palette.primary if site.fixed_rating or state.rating != RATINGS[0] else palette.on_surface_variant
    expand = ft.Icon(StateIcon.EXPAND.rest, size=Size.ICON_SM, color=palette.on_surface_variant)
    if compact:
        face = ft.Column(tight=True, spacing=0, horizontal_alignment=ft.CrossAxisAlignment.CENTER, controls=[
            ft.Row(tight=True, spacing=0, controls=[ft.Text(site.short, style=text_style(TYPE.label)), expand]),
            ft.Text(rating, style=text_style(TYPE.badge, color=accent)),
        ])
    else:
        face = ft.Row(spacing=Space.XS, controls=[
            ft.Icon(AppIcon.BROWSER, size=Size.ICON, color=palette.primary),
            ft.Text(name, expand=True, style=text_style(TYPE.label), max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
            ft.Icon(SettingsIcon.RATING.pick(state.rating != RATINGS[0]), size=Size.ICON_SM, color=accent),
            ft.Text(rating, style=text_style(TYPE.badge, color=accent)),
            expand,
        ])
    hint = tr("Site and content filter", "站点与分级", "サイトとコンテンツ区分")
    trigger = ft.Container(
        width=Size.NAV_RAIL - Space.MD if compact else width or 220, height=44,
        alignment=ft.Alignment.CENTER, padding=ft.Padding.symmetric(horizontal=0 if compact else Space.SM),
        bgcolor=palette.field, border_radius=Radius.CONTROL, content=face,
    )
    return ft.MenuBar(
        style=ft.MenuStyle(padding=0, elevation=0, bgcolor=ft.Colors.TRANSPARENT),
        controls=[ft.SubmenuButton(
            tooltip=f"{hint} · {name} · {rating}", content=trigger, controls=_menu(shell, shell.set_site if stay else shell.pick_site),
            style=ft.ButtonStyle(padding=0, shape=ft.RoundedRectangleBorder(radius=Radius.CONTROL)),
        )],
    )
