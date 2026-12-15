"""The signed-in ASMR.one account's marks on a work: its listening mark, stars and playlists.

Shown under the work's buttons only while an ASMR.one account is signed in; every change is
saved on the site at once (``AsmrSession``), one at a time.
"""
from __future__ import annotations

import flet as ft

from ....core.asmr.account import PROGRESS, progress_label
from ....i18n import tr
from ...icons import AppIcon, StateIcon
from ...stores.app_state import subscribe, use_shell
from ...theme import palette_for, text_style
from ...tokens import TYPE, Radius, Size, Space


def mark_choices() -> list[tuple[str, str]]:
    return [("", tr("No mark", "未标记", "マークなし"))] + [(value, progress_label(value)) for value in PROGRESS]


def star_tooltip(stars: int, current: int) -> str:
    if stars == current:
        return tr("Clear the rating", "清除评分", "評価を消す")
    return tr(f"{stars} stars", f"{stars} 星", f"星 {stars}")


def _menu(palette, key: str, icon, label: str, disabled: bool, tooltip: str, items: list) -> ft.Control:
    """A small outlined button that opens a menu of checked items."""
    return ft.PopupMenuButton(key=key, disabled=disabled, items=items, tooltip=tooltip, content=ft.Container(
        padding=ft.Padding.symmetric(horizontal=Space.SM, vertical=Space.XS), border_radius=Radius.CONTROL,
        border=ft.Border.all(1, palette.outline_variant),
        content=ft.Row(tight=True, spacing=Space.XS, controls=[
            ft.Icon(icon, size=Size.ICON_SM), ft.Text(label, style=text_style(TYPE.body)),
            ft.Icon(StateIcon.EXPAND.rest, size=Size.ICON_SM),
        ])))


@ft.component
def AccountMarks(work_id: int, code: str):
    shell = use_shell()
    session = shell.asmr_account
    subscribe(session.state)
    marks = session.marks
    subscribe(marks)
    epoch = session.state.epoch

    async def load() -> None:
        await session.load_marks(work_id)

    ft.use_effect(load, [work_id, epoch])
    if not session.signed_in:
        return ft.Container()
    palette = palette_for(shell.page)
    label = ft.Text(tr("My marks", "我的标记", "マイマーク"), style=text_style(TYPE.meta, color=palette.on_surface_variant))
    mine = marks.mine if marks.work_id == work_id and marks.epoch == epoch else None
    if mine is None:
        if marks.error and marks.work_id == work_id:
            return ft.Row(wrap=True, spacing=Space.SM, vertical_alignment=ft.CrossAxisAlignment.CENTER, controls=[
                label, ft.Text(marks.error, style=text_style(TYPE.meta, color=palette.danger.fg)),
                ft.TextButton(content=tr("Retry", "重试", "再試行"),
                              on_click=lambda _e: shell.page.run_task(session.load_marks, work_id, again=True)),
            ])
        return ft.Row(spacing=Space.SM, controls=[label, ft.ProgressRing(width=16, height=16, stroke_width=2)])
    busy = marks.busy
    choices = mark_choices()
    progress = _menu(
        palette, "asmr-mark", AppIcon.AUDIO, dict(choices)[mine.progress], busy,
        tr("Listening mark on the site", "原站上的收听标记", "サイトの視聴マーク"), [
            ft.PopupMenuItem(content=text, checked=value == mine.progress,
                             on_click=lambda _e, value=value: shell.page.run_task(session.set_progress, work_id, value))
            for value, text in choices if value != mine.progress or value])
    side = Size.ICON_SM + Space.SM
    stars = ft.Row(spacing=0, tight=True, controls=[
        ft.IconButton(
            key=f"asmr-star-{value}", icon=StateIcon.STAR.pick(value <= mine.rating),
            icon_color=palette.primary if value <= mine.rating else None, icon_size=Size.ICON_SM, disabled=busy,
            style=ft.ButtonStyle(padding=0), width=side, height=side, tooltip=star_tooltip(value, mine.rating),
            on_click=lambda _e, value=value: shell.page.run_task(
                session.set_rating, work_id, 0 if value == mine.rating else value))
        for value in range(1, 6)
    ])
    items = [
        ft.PopupMenuItem(
            content=name, checked=held,
            on_click=lambda _e, ident=ident, held=held: shell.page.run_task(
                session.set_in_playlist, work_id, code, ident, not held))
        for ident, name, held in mine.playlists
    ]
    held = sum(1 for _ident, _name, inside in mine.playlists if inside)
    playlists = _menu(palette, "asmr-playlists", AppIcon.PLAYLIST,
                      tr("Playlists", "歌单", "プレイリスト") + (f" · {held}" if held else ""), busy or not items,
                      tr("Add to or remove from a playlist", "加入或移出歌单", "プレイリストに追加・削除"), items)
    controls: list[ft.Control] = [label, progress, stars, *([playlists] if mine.playlists else [])]
    if busy:
        controls.append(ft.ProgressRing(width=16, height=16, stroke_width=2))
    return ft.Row(key="asmr-marks", wrap=True, spacing=Space.SM, run_spacing=Space.XS,
                  vertical_alignment=ft.CrossAxisAlignment.CENTER, controls=controls)
