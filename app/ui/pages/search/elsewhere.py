"""The same words on another site: offered after a change of site, and where a search found nothing."""
from __future__ import annotations

import flet as ft

from ....core import providers
from ....core.rating import RATING_ECCHI, RATING_GENERAL
from ....i18n import tr
from ....presentation import preferences
from ....presentation.search import carry
from ...components.site_switcher import site_icon
from ...icons import AppIcon
from ...theme import palette_for, text_style
from ...tokens import TYPE, Size, Space


def offer(shell) -> ft.Control | None:
    """What was searched on the site just left, one tap away on this one."""
    store = shell.search
    words = store.state.offer
    if not words or not shell.can_browse(shell.state.browse_site):
        return None
    name = carry.shown(words)
    return ft.Chip(
        key="offer", leading=ft.Icon(AppIcon.SEARCH, size=Size.ICON_SM),
        label=tr(f"Search “{name}” here too", f"在这里也搜“{name}”", f"「{name}」をここでも検索"),
        on_click=lambda _e: store.search_words(words), on_delete=lambda _e: store.drop_offer(),
        delete_icon_tooltip=tr("Dismiss", "不用了", "閉じる"),
    )


def other_sites(shell) -> list[tuple[providers.BrowseSite, str]]:
    """The other sites of the menu that can be searched now, each with the words that make sense there."""
    store = shell.search
    sfw = preferences.current_rating() == RATING_GENERAL
    found = []
    for site in providers.listed():
        if site.key == store.site_key or not shell.can_browse(site) or sfw and site.fixed_rating == RATING_ECCHI:
            continue
        if words := store.words_for(site):
            found.append((site, words))
    return found


def elsewhere(shell) -> ft.Control | None:
    """Where else to look for words that found nothing here."""
    sites = other_sites(shell)
    if not sites:
        return None
    palette = palette_for(shell.page)
    return ft.Column(tight=True, spacing=Space.SM, horizontal_alignment=ft.CrossAxisAlignment.CENTER, controls=[
        ft.Text(tr("Look on another site", "去其他站点搜", "ほかのサイトで検索"),
                style=text_style(TYPE.meta, color=palette.on_surface_variant)),
        ft.Row(wrap=True, tight=True, spacing=Space.SM, run_spacing=Space.SM, alignment=ft.MainAxisAlignment.CENTER,
               controls=[
                   ft.OutlinedButton(key=f"elsewhere-{site.key}", content=site.label, icon=site_icon(site),
                                     on_click=lambda _e, key=site.key, words=words: shell.search_on(key, words))
                   for site, words in sites]),
    ])
