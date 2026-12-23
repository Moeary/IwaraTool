"""Home's "Continue" row: what was left part-way on this site, from the local play history.

Iwara, Hanime1, ASMR.one and DLsite Play only (a Jellyfin or Emby server has its own "Continue watching").
Hidden under the SFW rating (the history keeps no rating), when Settings turns it off, and when
nothing is part-way. A card opens the item's page: a video continues from its resume point, a
work offers "Continue" at the track it stopped.
"""
from __future__ import annotations

import flet as ft

from ....config import app_config
from ....core import providers
from ....core.play_history import Entry
from ....i18n import tr
from ....presentation import play_history as words
from ... import layout, routes
from ...components.cover import Cover
from ...icons import AppIcon
from ...stores.app_state import subscribe
from ...theme import palette_for, text_style
from ...tokens import TYPE, Radius, Space

LIMIT = 12
CARD = 200
CARD_COMPACT = 156


def _title(provider: str) -> str:
    if provider in providers.AUDIO_WORKS:
        return tr("Continue listening", "继续收听", "続きを聴く")
    return tr("Continue watching", "继续观看", "続きを見る")


def _card(shell, entry: Entry, width: float) -> ft.Control:
    palette = palette_for(shell.page)
    height = width * 9 / 16
    store = shell.play_history
    return ft.Container(
        key=f"continue:{entry.key}", width=width,
        on_click=lambda _e: shell.open(routes.route(routes.DETAIL, "video", entry.key)),
        tooltip=entry.title or None,
        content=ft.Column(spacing=Space.XS, controls=[
            ft.Container(border_radius=Radius.CARD, clip_behavior=ft.ClipBehavior.ANTI_ALIAS, content=ft.Stack(
                width=width, height=height, controls=[
                    Cover("video", entry.key, entry.cover, width, radius=Radius.CARD,
                          icon=AppIcon.AUDIO if entry.part_count else AppIcon.VIDEO),
                    ft.Container(left=0, right=0, bottom=0, content=ft.ProgressBar(
                        value=max(0.02, entry.share), bar_height=3, color=palette.primary,
                        bgcolor=ft.Colors.with_opacity(0.35, palette.scrim))),
                    ft.Container(
                        right=Space.XS, top=Space.XS, width=24, height=24, border_radius=Radius.FULL,
                        alignment=ft.Alignment.CENTER, bgcolor=ft.Colors.with_opacity(0.4, palette.scrim),
                        tooltip=tr("Remove from history", "从历史中删除", "履歴から削除"),
                        on_click=lambda _e: shell.page.run_task(store.delete, [entry.key]),
                        content=ft.Icon(AppIcon.CLOSE, size=14, color=palette.on_cover_scrim)),
                ])),
            ft.Text(entry.title or entry.key, style=text_style(TYPE.card_title), max_lines=2,
                    overflow=ft.TextOverflow.ELLIPSIS),
            ft.Text(words.where_text(entry), style=text_style(TYPE.meta, color=palette.on_surface_variant),
                    max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
        ]),
    )


def use_continue(shell, provider: str) -> tuple[Entry, ...]:
    """The row's items (a hook: HomeFeed calls it on every render, whatever the site)."""
    store = shell.play_history
    subscribe(store.state)
    entries, set_entries = ft.use_state(())
    shown = (bool(app_config.play_history_enabled) and bool(app_config.play_history_continue_row)
             and provider not in providers.MEDIA_SERVERS and shell.state.rating != "general")

    async def load() -> None:
        set_entries(tuple(await store.resumable(site=provider, limit=LIMIT)) if shown else ())

    ft.use_effect(lambda: shell.page.run_task(load), [provider, shown, store.state.revision])
    return entries if shown else ()


def continue_row(shell, provider: str, entries: tuple[Entry, ...]) -> ft.Control:
    view = shell.state.layout
    compact = view.width_class == layout.WIDTH_COMPACT
    width = CARD_COMPACT if compact else CARD
    header = ft.Row(spacing=Space.SM, vertical_alignment=ft.CrossAxisAlignment.CENTER, controls=[
        ft.Text(_title(provider), style=text_style(TYPE.section_title_compact if compact else TYPE.section_title),
                expand=True, max_lines=1),
        ft.TextButton(content=tr("Play history", "播放历史", "再生履歴"), icon=AppIcon.HISTORY,
                      on_click=lambda _e: shell.open(routes.route(routes.LIBRARY, "played"))),
    ])
    shelf = ft.ListView(horizontal=True, spacing=Space.MD, height=width * 9 / 16 + 64,
                        controls=[_card(shell, entry, width) for entry in entries])
    return ft.Column(spacing=Space.SM, key="continue", controls=[header, shelf])
