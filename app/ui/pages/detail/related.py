"""Related posts, creator recommendations and Hanime1 playlist navigation."""
from __future__ import annotations

import flet as ft

from ....i18n import tr
from ....presentation.media.cards import CardView
from ... import layout, routes
from ...components.cover import Cover
from ...components.video_actions import VideoMenu
from ...components.video_card import VideoCard, text_height
from ...components.video_grid import cover_size_for
from ...icons import AppIcon
from ...stores.app_state import use_shell
from ...stores.detail import DetailModel
from ...theme import palette_for, text_style
from ...tokens import TYPE, Radius, Space


def open_related(shell, model: DetailModel, card: CardView) -> None:
    shell.details.remember(model.recent.get(card.key) or model.related.get(card.key))
    kind = "image" if card.kind == "image" else "video"
    shell.open(routes.route(routes.DETAIL, kind, card.cover_key))


def related_grid(shell, model: DetailModel, width: float) -> ft.Control | None:
    cards = model.state.related
    if not cards:
        return None
    view = shell.state.layout
    menu = VideoMenu(shell, scope="detail", item_for=lambda c: model.related.get(c.key))

    def card(item: CardView, card_width: float) -> ft.Control:
        return VideoCard(item, card_width, shell.page, touch=view.is_touch,
                         on_open=lambda c: open_related(shell, model, c), menu=menu, key=item.key)

    title = ft.Text(tr("Related", "相关作品", "関連作品"), style=text_style(TYPE.section_title_compact))
    metrics = layout.grid_metrics(width, view.width_class, text_height=text_height(), cover_size=cover_size_for(shell))
    rows = [
        ft.Row(spacing=metrics.gap, vertical_alignment=ft.CrossAxisAlignment.START,
               controls=[card(item, metrics.tile_width) for item in cards[start:start + metrics.columns]])
        for start in range(0, len(cards), metrics.columns)
    ]
    return ft.Column(spacing=metrics.gap, controls=[title, *rows])


def playlist_section(shell, model: DetailModel, width: float) -> list[ft.Control]:
    if not model.is_hanime or not model.state.recent:
        return []
    title = tr("Also in this playlist", "同一播放列表", "同じプレイリスト")
    controls = [ft.Text(title, style=text_style(TYPE.label), expand=True)]
    if shell.caps.downloads:
        async def queue() -> None:
            await shell.downloads.stage_videos(list(model.recent.values()), rule_id=shell.downloads.page_rule("detail"),
                                               label=title)

        controls.append(ft.IconButton(icon=AppIcon.DOWNLOAD,
                                      tooltip=tr("Queue the other videos", "加入列表中的其他视频", "他の動画をキューに追加"),
                                      on_click=lambda _e: shell.page.run_task(queue)))
    return [ft.Row(controls=controls), *[RelatedRow(c, model, min(128, width * 0.36), key=f"recent:{c.key}")
                                       for c in model.state.recent]]


def related_sidebar(shell, model: DetailModel, width: float) -> ft.Control:
    state = model.state
    cover_width = min(128, width * 0.36)
    controls: list[ft.Control] = []
    if model.is_hanime:
        controls.extend(playlist_section(shell, model, width))
    elif state.author is not None and model.kind == "video":
        username = state.author.username
        controls.append(ft.Row(spacing=Space.XS, controls=[
            ft.Text(tr("From this author", "作者最近视频", "作者の新着動画"), style=text_style(TYPE.label), expand=True),
            ft.IconButton(icon=AppIcon.CHEVRON_RIGHT, tooltip=tr("Author page", "作者主页", "作者ページ"),
                          on_click=lambda _e: shell.open(routes.route(routes.AUTHOR, username))),
        ]))
        controls.extend(RelatedRow(card, model, cover_width, key=f"recent:{card.key}") for card in state.recent)

    related = [card for card in state.related if card.key not in model.recent]
    if related:
        controls.append(ft.Text(tr("Related", "类似视频", "関連動画") if model.kind == "video" else
                                tr("Related", "相关作品", "関連作品"), style=text_style(TYPE.label)))
        controls.extend(RelatedRow(card, model, cover_width, key=card.key) for card in related)
    if not controls and state.loading:
        controls.append(ft.Container(alignment=ft.Alignment.TOP_CENTER, padding=Space.XL, content=ft.ProgressRing()))
    return ft.ListView(width=width, spacing=Space.SM, padding=ft.Padding.only(bottom=Space.XL), controls=controls)


@ft.component
def RelatedRow(card: CardView, model: DetailModel, cover_width: float):
    """The side column's compact entry: a small cover beside the title."""

    shell = use_shell()
    palette = palette_for(shell.page)
    hovered, set_hovered = ft.use_state(False)
    recent = model.recent.get(card.key)
    post = model.related.get(card.key)
    subtitle = recent.published_at[:10] if recent else (post.author_name if post else "") or card.subtitle
    cover_url, cover_fallback = card.display_cover
    cover = ft.Stack(width=cover_width, height=cover_width * 9 / 16, controls=[
        Cover(card.cover_kind, card.cover_key, cover_url, cover_width, card.cover_local, radius=Radius.CHIP,
              fallback_url=cover_fallback, progress_id=card.history_id if card.kind == "video" else ""),
    ])
    if card.duration:
        cover.controls.append(ft.Container(
            right=Space.XS, bottom=Space.XS, padding=ft.Padding.symmetric(horizontal=Space.XS, vertical=1),
            border_radius=Radius.BADGE, bgcolor=palette.cover_scrim,
            content=ft.Text(card.duration, style=text_style(TYPE.badge, color=palette.on_cover_scrim)),
        ))
    return ft.Container(
        padding=Space.XS,
        border_radius=Radius.CONTROL,
        bgcolor=palette.card if hovered else None,
        on_hover=lambda e: set_hovered(bool(e.data)),
        on_click=lambda _e: open_related(shell, model, card),
        tooltip=card.tooltip or None,
        content=ft.Row(spacing=Space.MD, vertical_alignment=ft.CrossAxisAlignment.START, controls=[
            cover,
            ft.Column(spacing=2, expand=True, controls=[
                ft.Text(card.title, style=text_style(TYPE.card_title), max_lines=2, overflow=ft.TextOverflow.ELLIPSIS),
                *([ft.Text(subtitle, style=text_style(TYPE.meta, color=palette.on_surface_variant), max_lines=1,
                           overflow=ft.TextOverflow.ELLIPSIS)] if subtitle else []),
            ]),
        ]),
    )
