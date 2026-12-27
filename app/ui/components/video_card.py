"""``VideoCard``: cover with duration and state, two-line title, author, one meta line.

The same card for videos, image posts, authors (round avatar) and playlists.
A tick appears top-right while selecting, or on hover with a mouse; a long
press (touch) or the tick starts selecting.  With a ``menu`` (``VideoActions``)
a right click opens the unified action menu; on touch a long press opens the
action sheet, whose "Select" entry starts selecting.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

import flet as ft

import asyncio
import sys
import time

from ...core import works
from ...presentation import click_actions
from ...presentation.media.cards import KIND_AUTHOR, KIND_IMAGE, KIND_PLAYLIST, KIND_VIDEO, CardView
from .. import layout
from ..icons import AppIcon, StateIcon
from ..theme import palette_for, text_style
from ..tokens import TYPE, Radius, Size, Space
from .cover import Cover
from .status_badge import BadgeKind, status_badge

if TYPE_CHECKING:
    from .video_actions import VideoMenu

# Settings → "Clicking results" applies to these pages (the settings text names them); elsewhere a click opens.
CLICK_SETTING_SCOPES = frozenset({"search", "subscription"})
DOUBLE_CLICK_SECONDS = 0.35

CARD_PADDING = Space.SM


def text_height() -> float:
    """The card's text area, for ``grid_metrics``: two title lines, author and meta."""
    return layout.caption_height(
        title_line=TYPE.card_title.size * TYPE.card_title.line_height,
        meta_line=TYPE.meta.size * TYPE.meta.line_height,
        padding=CARD_PADDING,
    ) + TYPE.meta.size * TYPE.meta.line_height


def cover_icon(card: CardView):
    """What stands in for a cover that is missing."""
    if works.is_work_key(card.history_id):
        return AppIcon.AUDIO
    return {KIND_AUTHOR: AppIcon.AUTHOR, KIND_PLAYLIST: AppIcon.PLAYLIST, KIND_IMAGE: AppIcon.IMAGE}.get(card.kind, AppIcon.VIDEO)


@ft.component
def VideoCard(
    card: CardView,
    width: float,
    page: ft.Page,
    *,
    selected: bool = False,
    selecting: bool = False,
    touch: bool = False,
    badge: tuple[BadgeKind, str | None] | None = None,
    unavailable: bool = False,  # the site does not give it: said next to ``badge``, never instead of it (#56)
    on_open: Callable[[CardView], None] | None = None,
    on_toggle: Callable[[CardView], None] | None = None,
    menu: "VideoMenu | None" = None,
    look: object = None,  # unused here: VideoGrid passes (palette, language) so memoized cards rebuild on a change
):
    hovered, set_hovered = ft.use_state(False)
    menu_ref = ft.use_ref(None)
    request, set_request = ft.use_state(None)  # (actions, position, serial): open the menu after the render

    async def open_menu_when_ready() -> None:
        if request is not None and menu_ref.current is not None:
            await menu_ref.current.open(global_position=request[1])

    ft.use_effect(open_menu_when_ready, [request[2] if request else 0])
    palette = palette_for(page)
    cover_url, cover_fallback = card.display_cover
    overlays: list[ft.Control] = [
        Cover(card.cover_kind, card.cover_key, cover_url, width, card.cover_local, fallback_url=cover_fallback,
              progress_id=card.history_id if card.kind == KIND_VIDEO else "",
              round=card.round_cover, icon=cover_icon(card), radius=Radius.CARD),
    ]
    if card.duration:
        overlays.append(ft.Container(
            right=Space.SM,
            bottom=Space.SM,
            padding=ft.Padding.symmetric(horizontal=Space.XS + 2, vertical=Space.XXS),
            border_radius=Radius.BADGE,
            bgcolor=palette.cover_scrim,
            content=ft.Text(card.duration, style=text_style(TYPE.meta, color=palette.on_cover_scrim)),
        ))
    badges = [status_badge(badge[0], palette, text=badge[1])] if badge is not None else []
    if unavailable:
        badges.append(status_badge(BadgeKind.UNAVAILABLE, palette))
    if badges:
        overlays.append(ft.Container(
            left=Space.SM, top=Space.SM,
            # Two of them: side by side, or one under the other where they would reach under the tick.
            width=width - Space.SM - Space.XS - Size.TOUCH_TARGET if len(badges) > 1 else None,
            content=ft.Row(wrap=True, spacing=Space.XS, run_spacing=Space.XS, controls=badges) if len(badges) > 1 else badges[0],
        ))
    show_tick = card.selectable and (selecting or selected or (hovered and not touch))
    if show_tick:
        icon = StateIcon.SELECT.active if selected else StateIcon.SELECT.rest
        overlays.append(ft.Container(
            right=Space.XS,
            top=Space.XS,
            border_radius=Radius.FULL,
            bgcolor=palette.cover_scrim,
            content=ft.IconButton(
                icon=icon,
                icon_color=palette.primary if selected else palette.on_cover_scrim,
                icon_size=Size.ICON_LG,
                on_click=lambda _e: on_toggle and on_toggle(card),
            ),
        ))

    latest = ft.use_ref(None)
    latest.current = (card, on_open, on_toggle, menu)
    clicks = ft.use_ref(None)  # (ClickDecider, [last click time, timer serial]) across renders

    def perform(action: str, _target) -> None:
        now_card, now_open, now_toggle, now_menu = latest.current
        if action == click_actions.ACTION_SELECT:
            if now_card.selectable and now_toggle:
                now_toggle(now_card)
        elif action == click_actions.ACTION_DETAIL:
            now_open and now_open(now_card)
        elif action == click_actions.ACTION_PLAY and now_menu is not None:
            page.run_task(now_menu.play, now_card)

    if clicks.current is None:
        timing = [0.0, 0]

        def start_timer() -> None:
            timing[1] += 1
            serial = timing[1]

            async def fire() -> None:
                await asyncio.sleep(DOUBLE_CLICK_SECONDS)
                if timing[1] == serial:
                    clicks.current[0].timer_fired()

            page.run_task(fire)

        def stop_timer() -> None:
            timing[1] += 1

        def single() -> str:
            now_card = latest.current[0]
            return click_actions.click_action(now_card.history_id or now_card.cover_key)

        def double() -> str:
            from ...core import works

            now_card = latest.current[0]
            if works.is_work_key(now_card.history_id or now_card.cover_key):
                return click_actions.ACTION_NONE  # a work opens at once, without waiting for a second click
            return click_actions.double_click_action(now_card.history_id or now_card.cover_key)

        clicks.current = (click_actions.ClickDecider(perform, start_timer=start_timer, stop_timer=stop_timer,
                                                     single=single, double=double), timing)

    uses_setting = (not touch and menu is not None and menu.scope in CLICK_SETTING_SCOPES
                    and card.kind not in (KIND_AUTHOR, KIND_PLAYLIST))

    def click(_e) -> None:
        if selecting and card.selectable:
            on_toggle and on_toggle(card)
        elif uses_setting:
            decider, timing = clicks.current
            target = sys.intern(card.key)  # the same object for both clicks of a double click
            now = time.monotonic()
            if now - timing[0] <= DOUBLE_CLICK_SECONDS:
                timing[0] = 0.0
                decider.double_click(target)
            else:
                timing[0] = now
                decider.click(target)
        elif on_open:
            on_open(card)

    def pick(action) -> None:
        page.run_task(menu.run, card, action)

    async def context_menu(event) -> None:
        actions = await menu.actions(card)
        if actions:
            set_request((actions, event.global_position, (request[2] + 1) if request else 1))

    async def action_sheet() -> None:
        from .video_actions import open_action_sheet

        actions = await menu.actions(card, touch=True)
        if actions:
            open_action_sheet(page, card.title, actions, pick)

    async def press_menu() -> None:
        if await menu.choose_player(card):  # a downloaded file: in the app or in an external player
            return
        if touch:
            await action_sheet()
        elif card.selectable and on_toggle:
            on_toggle(card)

    def long_press(_e) -> None:
        if menu is not None and not selecting:
            page.run_task(press_menu)
        elif card.selectable and on_toggle:
            on_toggle(card)

    text = ft.Column(
        spacing=0,
        controls=[
            ft.Text(card.title, style=text_style(TYPE.card_title), max_lines=2, overflow=ft.TextOverflow.ELLIPSIS),
            ft.Text(card.subtitle, style=text_style(TYPE.meta, color=palette.on_surface_variant), max_lines=1,
                    overflow=ft.TextOverflow.ELLIPSIS),
            ft.Text(card.meta, style=text_style(TYPE.meta, color=palette.on_surface_variant), max_lines=1,
                    overflow=ft.TextOverflow.ELLIPSIS),
        ],
    )
    body = ft.Container(
        width=width,
        border_radius=Radius.CARD,
        bgcolor=palette.primary_container if selected else None,
        on_click=click,
        on_long_press=long_press,
        on_hover=None if touch else (lambda e: set_hovered(str(e.data).lower() == "true")),
        tooltip=card.tooltip or None,
        content=ft.Column(
            spacing=0,
            controls=[
                ft.Stack(controls=overlays),
                ft.Container(padding=ft.Padding.symmetric(horizontal=Space.XS, vertical=CARD_PADDING), content=text),
            ],
        ),
    )
    if menu is None or touch:
        return body
    from .video_actions import menu_items

    return ft.ContextMenu(
        ref=menu_ref,
        items=menu_items(request[0], pick) if request else [],
        secondary_trigger=None,
        tertiary_trigger=None,
        content=ft.GestureDetector(on_secondary_tap_down=lambda e: page.run_task(context_menu, e), content=body),
    )
