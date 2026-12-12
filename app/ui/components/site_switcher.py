"""One site and content-rating menu on the rail, drawer and preferences panel."""
from __future__ import annotations

import flet as ft

from ...core import hanime1, site as sites
from ...core.rating import RATINGS, RATING_GENERAL, rating_label
from ...i18n import tr
from ..icons import AppIcon, SettingsIcon, StateIcon
from ..theme import palette_for, text_style
from ..tokens import TYPE, Radius, Size, Space


def site_button(shell, *, compact: bool = False, width: float | None = None) -> ft.Control:
    state = shell.state
    palette = palette_for(shell.page)
    current = hanime1.SOURCE if state.hanime else state.site
    name = "Hanime1" if state.hanime else sites.site(current).label
    rating = "18+" if state.hanime else rating_label(state.rating)
    accent = palette.primary if state.hanime or state.rating != RATINGS[0] else palette.on_surface_variant
    expand = ft.Icon(StateIcon.EXPAND.rest, size=Size.ICON_SM, color=palette.on_surface_variant)
    if compact:
        short = "H1" if state.hanime else current.upper()
        face = ft.Column(tight=True, spacing=0, horizontal_alignment=ft.CrossAxisAlignment.CENTER, controls=[
            ft.Row(tight=True, spacing=0, controls=[ft.Text(short, style=text_style(TYPE.label)), expand]),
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
    items = [ft.PopupMenuItem(content=site.label, checked=current == key,
                              on_click=lambda _e, key=key: shell.set_site(key))
             for key, site in sites.SITES.items()]
    if hanime1.available():
        sfw = state.rating == RATING_GENERAL
        suffix = tr("Unavailable in SFW", "SFW 下不可用", "SFW では利用不可") if sfw else "18+"
        items.append(ft.PopupMenuItem(
            content=f"Hanime1 · {suffix}", checked=state.hanime, disabled=sfw,
            on_click=lambda _e: shell.page.run_task(shell.choose_site, hanime1.SOURCE),
        ))
    heading = tr("Iwara content filter", "Iwara 内容分级", "Iwara のコンテンツ区分")
    if state.hanime:
        heading = tr("Return to", "切回", "戻る") + " " + sites.site(state.site).label
    items.append(ft.PopupMenuItem(disabled=True, height=36, content=ft.Text(
        heading, style=text_style(TYPE.meta, color=palette.on_surface_variant))))
    items.extend(ft.PopupMenuItem(content=rating_label(value), checked=not state.hanime and state.rating == value,
                                  on_click=lambda _e, value=value: shell.set_rating(value)) for value in RATINGS)
    hint = tr("Site and content filter", "站点与分级", "サイトとコンテンツ区分")
    return ft.PopupMenuButton(
        tooltip=f"{hint} · {name} · {rating}", items=items, padding=0,
        content=ft.Container(
            width=Size.NAV_RAIL - Space.MD if compact else width, height=44,
            alignment=ft.Alignment.CENTER, padding=ft.Padding.symmetric(horizontal=0 if compact else Space.SM),
            bgcolor=palette.field, border_radius=Radius.CONTROL, content=face,
        ),
    )
