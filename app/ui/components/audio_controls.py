"""The audio player's buttons, menus and seek bar, used by the bar and the full view."""
from __future__ import annotations

import asyncio

import flet as ft

from ...core.asmr.lyrics import begun_at
from ...i18n import tr
from ...presentation.formatting import _format_duration
from .. import routes
from ..icons import AppIcon, volume_icon
from ..stores.app_state import subscribe, use_shell
from ..stores.audio_modes import PLAYBACK_RATES
from ..theme import palette_for, text_style
from ..tokens import TYPE, Size, Space
from .ab_loop import loop_label, loop_text
from .sleep_timer import SLEEP_AUDIO_MINUTES, SLEEP_END_OF_VIDEO, set_sleep_timer, sleep_choice, sleep_minutes_left
from .time_marks import use_marks


def clock(ms: int) -> str:
    return _format_duration(max(0, ms) / 1000)


def spoken_line(shell) -> str:
    state = shell.audio.state
    if 0 <= state.lyric < len(state.lyrics):
        return state.lyrics[state.lyric].text
    track = shell.audio.track
    return track.name if track else ""


def open_work(shell) -> None:
    key = shell.audio.state.work_key
    if key:
        shell.audio.set_expanded(False)
        shell.open(routes.route(routes.DETAIL, "video", key))


def transport_buttons(shell, *, large: bool = False) -> list[ft.Control]:
    session = shell.audio
    state = session.state
    page = shell.page
    palette = palette_for(page)
    round_play = {"icon_size": 32, "width": 56, "height": 56, "margin": ft.Margin.symmetric(horizontal=Space.SM),
                  "style": ft.ButtonStyle(shape=ft.CircleBorder(), bgcolor=palette.primary,
                                          icon_color=palette.on_primary)} if large else {}
    play = ft.IconButton(
        icon=AppIcon.PAUSE if state.playing else AppIcon.PLAY, **round_play,
        tooltip=tr("Pause", "暂停", "一時停止") if state.playing else tr("Play", "播放", "再生"),
        disabled=state.loading, on_click=lambda _e: page.run_task(session.toggle))
    previous = ft.IconButton(icon=AppIcon.SKIP_PREVIOUS, tooltip=tr("Previous", "上一首", "前のトラック"),
                             disabled=state.loading, on_click=lambda _e: page.run_task(session.step, -1))
    following = ft.IconButton(icon=AppIcon.SKIP_NEXT, tooltip=tr("Next", "下一首", "次のトラック"),
                              disabled=state.loading or session.neighbour(1) < 0,
                              on_click=lambda _e: page.run_task(session.step, 1))
    if not large:
        return [previous, play, following]
    back = ft.IconButton(icon=AppIcon.REPLAY_TEN, tooltip=tr("Back 10 seconds", "后退 10 秒", "10 秒戻る"),
                         on_click=lambda _e: page.run_task(session.seek_by, -10_000))
    ahead = ft.IconButton(icon=AppIcon.FORWARD_TEN, tooltip=tr("Forward 10 seconds", "前进 10 秒", "10 秒進む"),
                          on_click=lambda _e: page.run_task(session.seek_by, 10_000))
    return [back, previous, play, following, ahead]


PLAY_ROOM = 72  # the round button and its margins
BUTTONS_WIDEST = 440


def transport_row(shell, width: float) -> ft.Control:
    """The full view's buttons: the order first and the sleep timer last, with playing in the middle."""
    width = min(width, BUTTONS_WIDEST)
    buttons = [order_menu(shell), *transport_buttons(shell, large=True), sleep_menu(shell)]
    for index, button in enumerate(buttons):
        if index != len(buttons) // 2:
            button.width = min(48.0, (width - PLAY_ROOM) / (len(buttons) - 1))
    return ft.Container(width=width, content=ft.Row(alignment=ft.MainAxisAlignment.SPACE_BETWEEN, spacing=0,
                                                    controls=buttons))


def volume_controls(shell, slider: float) -> list[ft.Control]:
    """Mute and the volume, shared with the video players."""
    session = shell.audio
    level = session.state.volume
    palette = palette_for(shell.page)
    muted = level <= 0
    return [
        ft.IconButton(icon=volume_icon(level), icon_color=palette.on_surface_variant, width=Size.TOUCH_TARGET,
                      tooltip=tr("Unmute", "取消静音", "ミュート解除") if muted else tr("Mute", "静音", "ミュート"),
                      on_click=lambda _e: session.toggle_mute()),
        # As tall as the buttons, for a finger: with a padding of its own a slider is only as tall as its thumb.
        ft.Container(width=slider, height=40, content=ft.Slider(
            min=0, max=100, value=level, padding=ft.Padding.symmetric(horizontal=Space.SM + 2),
            inactive_color=ft.Colors.with_opacity(0.2, palette.on_surface),
            tooltip=tr(f"Volume {level:.0f}%", f"音量 {level:.0f}%", f"音量 {level:.0f}%"),
            on_change=lambda e: session.set_volume(float(e.control.value or 0), keep=False),
            on_change_end=lambda e: session.set_volume(float(e.control.value or 0)))),
    ]


def moment_buttons(shell) -> list[ft.Control]:
    """Repeat a part (A, B, off) and mark this moment."""
    session = shell.audio
    loop = session.loop.state
    palette = palette_for(shell.page)
    text = "A-B" if loop.on else "A-" if loop.start >= 0 else "A-B"
    return [
        ft.TextButton(content=text, tooltip=loop_label(loop), on_click=lambda _e: shell.page.run_task(session.loop.step),
                      style=ft.ButtonStyle(padding=ft.Padding.symmetric(horizontal=Space.SM),
                                           color=palette.primary if loop.start >= 0 else palette.on_surface_variant,
                                           bgcolor=palette.primary_container if loop.on else None)),
        ft.IconButton(icon=AppIcon.ADD_MARK, icon_color=palette.on_surface_variant,
                      tooltip=tr("Bookmark this moment", "在此处加书签", "この場面をブックマーク"),
                      on_click=lambda _e: shell.page.run_task(session.add_mark)),
    ]


def speed_name() -> str:
    return tr("Speed", "播放速度", "再生速度")


def speed_button(shell) -> ft.Control:
    """How fast it plays, as the button's own text."""
    session = shell.audio
    rate = session.state.rate
    palette = palette_for(shell.page)
    return ft.PopupMenuButton(
        tooltip=speed_name(), content=ft.Container(
            height=40, padding=ft.Padding.symmetric(horizontal=Space.SM), alignment=ft.Alignment.CENTER,
            content=ft.Text(f"{rate:g}×", style=text_style(
                TYPE.label, color=palette.on_surface_variant if rate == 1 else palette.primary))),
        items=[ft.PopupMenuItem(content=f"{value:g}×", checked=value == rate,
                                on_click=lambda _e, value=value: session.set_rate(value)) for value in PLAYBACK_RATES])


def floating_name(shell) -> str:
    return tr("Desktop lyrics", "桌面歌词", "デスクトップ歌詞") if shell.caps.desktop else \
        tr("Floating lyrics", "悬浮歌词", "フローティング歌詞")


def floating_options(shell) -> list[tuple[str, object, bool | None]]:
    """What the floating lyrics' own window cannot do while clicks go through it: label, action, on or off."""
    lyrics = shell.lyrics
    state = lyrics.state
    return [
        (tr("Lock (clicks go through)", "锁定（鼠标穿透）", "ロック（クリックを通す）") if shell.caps.desktop else
         tr("Lock (touches go through)", "锁定（触摸穿透）", "ロック（タッチを通す）"),
         lyrics.unlock if state.locked else lyrics.lock, state.locked),
        (tr("Show the next line", "显示下一句", "次の行も表示"), lyrics.toggle_next, state.following),
        (tr("Larger", "放大", "大きく"), lyrics.larger, None),
        (tr("Smaller", "缩小", "小さく"), lyrics.smaller, None),
        (tr("Change color", "换一种颜色", "色を変える"), lyrics.next_color, None),
        (tr("Reset its place", "重置位置", "位置をリセット"), lyrics.reset_place, None),
    ]


def floating_menu(shell) -> list[ft.Control]:
    """The floating lyrics: on or off, and their options."""
    lyrics = shell.lyrics
    if not lyrics.available:
        return []
    state = lyrics.state
    name = floating_name(shell)

    def item(label: str, run, checked=None) -> ft.PopupMenuItem:
        return ft.PopupMenuItem(content=label, checked=checked, on_click=lambda _e: lyrics.run(run))

    items = [item(name, lyrics.turn_off if state.on else lyrics.turn_on, state.on)]
    if state.on:
        items += [item(*option) for option in floating_options(shell)]
    return [ft.PopupMenuButton(icon=AppIcon.LYRICS, tooltip=name, items=items,
                               icon_color=palette_for(shell.page).primary if state.on else None)]


def sleep_choices() -> list[tuple[int, str]]:
    return [*((minutes, tr(f"{minutes} min", f"{minutes} 分钟", f"{minutes} 分")) for minutes in SLEEP_AUDIO_MINUTES),
            (SLEEP_END_OF_VIDEO, tr("End of this track", "播完本曲", "このトラックの終わり"))]


def choose_sleep(shell, minutes: int) -> None:
    """Start this timer; the one running again turns it off."""
    set_sleep_timer(shell.page, 0 if minutes == sleep_choice(shell.page) else minutes)
    shell.audio.state.revision += 1  # the checks


def sleep_name() -> str:
    return tr("Sleep timer", "定时停止", "スリープタイマー")


def sleep_menu(shell) -> ft.Control:
    """The sleep timer, with the minutes left while it runs."""
    chosen = sleep_choice(shell.page)
    palette = palette_for(shell.page)
    left = sleep_minutes_left(shell.page, asyncio.get_running_loop().time()) if chosen > 0 else 0
    return ft.PopupMenuButton(
        icon=AppIcon.SLEEP_TIMER, icon_color=palette.primary if chosen else palette.on_surface_variant,
        tooltip=f"{sleep_name()} · " + tr(f"{left} min left", f"还剩 {left} 分钟", f"残り {left} 分") if left else sleep_name(),
        badge=ft.Badge(label=str(left), bgcolor=palette.primary, text_color=palette.on_primary) if left else None,
        items=[ft.PopupMenuItem(content=label, checked=chosen == minutes,
                                on_click=lambda _e, minutes=minutes: choose_sleep(shell, minutes))
               for minutes, label in sleep_choices()])


def order_choices() -> list[tuple[str, str]]:
    return [("off", tr("In order", "顺序播放", "順番に再生")),
            ("all", tr("Repeat the queue", "列表循环", "キューをリピート")),
            ("one", tr("Repeat this track", "单曲循环", "このトラックをリピート")),
            ("shuffle", tr("Shuffle", "随机播放", "シャッフル"))]


def order_menu(shell) -> ft.Control:
    """How the queue goes on: a menu, as stepping through the four would shuffle the queue on the way."""
    session = shell.audio
    chosen = session.order
    palette = palette_for(shell.page)
    return ft.PopupMenuButton(
        icon={"one": AppIcon.REPEAT_ONE, "shuffle": AppIcon.SHUFFLE}.get(chosen, AppIcon.REPEAT),
        icon_color=palette.on_surface_variant if chosen == "off" else palette.primary,
        tooltip=tr("Play order", "播放顺序", "再生順") + " · " + dict(order_choices())[chosen],
        items=[ft.PopupMenuItem(content=label, checked=value == chosen,
                                on_click=lambda _e, value=value: shell.page.run_task(session.set_order, value))
               for value, label in order_choices()])


SLIDER_INSET = 12  # the line begins under the edge of the icon above it
SLIDER_HEIGHT = 40  # the slider answers a finger all over it


@ft.component
def SeekBar(width: float):
    """The slider follows the track unless it is being dragged."""
    shell = use_shell()
    session = shell.audio
    state = session.state
    subscribe(session.loop.state)
    track = session.track
    marks = use_marks(shell, (track.key,) if track else ())
    dragging, set_dragging = ft.use_state(None)
    duration = max(1, state.duration)
    # A drag belongs to its track: kept within this track's length when the queue moves on.
    value = max(0, min(dragging if dragging is not None else state.position, duration))

    async def done(e) -> None:
        target = int(float(e.control.value or 0))
        set_dragging(None)
        await session.seek_to(target)

    palette = palette_for(shell.page)
    middle = ""
    if dragging is not None and state.duration:  # where it would go: how far in, and what is said there
        middle = f"{clock(int(value))} · {round(value * 100 / duration)}%"
        line = begun_at(state.lyrics, int(value))
        if line >= 0:
            middle += "  " + state.lyrics[line].text
    quiet = text_style(TYPE.meta, color=palette.on_surface_variant)
    loop = session.loop.state
    if not middle:
        middle = loop_text(loop)
    room = width - 2 * SLIDER_INSET

    def at(ms: int) -> float:
        return SLIDER_INSET + room * min(1.0, max(0.0, ms / duration))

    signs: list[ft.Control] = []  # the repeated part and the marked moments, along the slider
    if loop.start >= 0 and state.duration:
        end = loop.end if loop.on else min(duration, loop.start + duration // 100)
        signs.append(ft.Container(left=at(loop.start), top=27, width=max(3.0, at(end) - at(loop.start)), height=4,
                                  border_radius=2, bgcolor=palette.warning.fg))
    if state.duration:
        signs += [ft.Container(left=at(mark.position_ms) - 3, top=26, width=6, height=6, border_radius=3,
                               bgcolor=palette.primary) for mark in marks]
    return ft.Column(spacing=0, controls=[
        ft.Stack(height=SLIDER_HEIGHT, controls=[
            ft.Slider(min=0, max=duration, value=value, disabled=not state.duration, left=0, right=0, top=0, bottom=0,
                      padding=ft.Padding.symmetric(horizontal=SLIDER_INSET),
                      inactive_color=ft.Colors.with_opacity(0.2, palette.on_surface),
                      on_change=lambda e: set_dragging(float(e.control.value or 0)), on_change_end=done),
            *signs,
        ]),
        ft.Container(padding=ft.Padding.symmetric(horizontal=SLIDER_INSET), content=ft.Row(spacing=Space.SM, controls=[
            ft.Text(clock(int(value)), style=quiet),
            ft.Text(middle, style=text_style(TYPE.meta, color=palette.primary), expand=True, max_lines=1,
                    text_align=ft.TextAlign.CENTER, overflow=ft.TextOverflow.ELLIPSIS),
            ft.Text(clock(state.duration), style=quiet),
        ])),
    ])
