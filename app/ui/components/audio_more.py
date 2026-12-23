"""The audio player's "More" sheet in portrait: volume, sleep timer, floating lyrics, subtitles, the work, stop."""
from __future__ import annotations

import flet as ft

from ...i18n import tr
from ..icons import AppIcon
from ..services.dialogs import component_content
from ..stores.app_state import subscribe, use_shell
from ..theme import palette_for, text_style
from ..tokens import TYPE, Space
from .audio_controls import (choose_sleep, floating_name, floating_options, open_work, sleep_choices, sleep_name,
                             volume_controls)
from .audio_subtitle_sheet import open_subtitles
from .player import sleep_choice


@ft.component
def MoreSheet():
    """Portrait: what is needed now and then, one tap away from the player."""
    shell = use_shell()
    session = shell.audio
    lyrics = shell.lyrics
    subscribe(session.state)
    subscribe(lyrics.state)
    palette = palette_for(shell.page)

    def leave(action) -> None:
        shell.page.pop_dialog()
        action()

    def heading(text: str) -> ft.Control:
        return ft.Text(text, style=text_style(TYPE.label, color=palette.on_surface_variant))

    def row(icon, label: str, action) -> ft.Control:
        return ft.ListTile(leading=ft.Icon(icon), title=ft.Text(label, style=text_style(TYPE.body)),
                           content_padding=ft.Padding.all(0), on_click=lambda _e: leave(action))

    chosen = sleep_choice(shell.page)
    mute, slider = volume_controls(shell, 200)
    slider.width, slider.expand = None, True
    sections: list[ft.Control] = [
        ft.Row(spacing=0, controls=[mute, slider]),
        heading(sleep_name()),
        ft.Row(wrap=True, spacing=Space.SM, run_spacing=Space.SM, controls=[
            ft.Chip(label=label, selected=chosen == minutes, show_checkmark=False,
                    on_select=lambda _e, minutes=minutes: choose_sleep(shell, minutes))
            for minutes, label in sleep_choices()]),
    ]
    if lyrics.available:
        on = lyrics.state.on
        sections.append(ft.Row(alignment=ft.MainAxisAlignment.SPACE_BETWEEN, controls=[
            heading(floating_name(shell)),
            ft.Switch(value=on, on_change=lambda _e: lyrics.run(lyrics.turn_off if on else lyrics.turn_on))]))
        if on:
            sections.append(ft.Row(wrap=True, spacing=Space.SM, run_spacing=Space.SM, controls=[
                ft.Chip(label=label, selected=bool(checked), show_checkmark=False,
                        on_select=lambda _e, run=run: lyrics.run(run)) if checked is not None else
                ft.Chip(label=label, on_click=lambda _e, run=run: lyrics.run(run))
                for label, run, checked in floating_options(shell)]))
    sections += [
        ft.Column(spacing=0, tight=True, controls=[
            row(AppIcon.SUBTITLES, tr("Subtitle file and timing", "更换字幕与调整时间", "字幕ファイルとタイミング"),
                lambda: open_subtitles(shell)),
            row(AppIcon.OPEN_IN_NEW, tr("Work page", "作品页", "作品ページ"), lambda: open_work(shell)),
            row(AppIcon.STOP, tr("Stop playing", "停止播放", "再生を停止"), session.stop)]),
    ]
    return ft.Column(tight=True, spacing=Space.MD, horizontal_alignment=ft.CrossAxisAlignment.STRETCH, controls=sections)


def open_more(shell) -> None:
    shell.page.show_dialog(ft.BottomSheet(
        show_drag_handle=True, scrollable=True,
        content=ft.Container(padding=ft.Padding.only(left=Space.LG, right=Space.LG, bottom=Space.LG),
                             content=component_content(MoreSheet))))
