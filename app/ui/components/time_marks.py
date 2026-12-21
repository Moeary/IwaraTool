"""The marked moments of what plays: a list to go back to one, name it or remove it."""
from __future__ import annotations

from collections.abc import Awaitable, Callable

import flet as ft

from ...i18n import tr
from ...presentation.play_history import clock
from ..icons import AppIcon
from ..services.dialogs import component_content
from ..services.notify import notice
from ..stores.app_state import subscribe, use_shell
from ..theme import palette_for, text_style
from ..tokens import TYPE, Radius, Space


def marks_title() -> str:
    return tr("Time bookmarks", "时间书签", "タイムブックマーク")


def use_marks(shell, keys: tuple[str, ...]):
    """The marks of ``keys``, read again when one changes."""
    marks, set_marks = ft.use_state(())
    subscribe(shell.marks.state)

    async def load() -> None:
        set_marks(tuple(await shell.marks.of(keys)))

    ft.use_effect(lambda: shell.page.run_task(load), [keys, shell.marks.state.revision])
    return marks


async def add_mark(shell, key: str, position_ms: int, note: str = "") -> None:
    when = clock(position_ms)
    if await shell.marks.add(key, position_ms, note):
        notice(shell.page, "success", tr(f"Bookmarked {when}", f"已在 {when} 加书签", f"{when} をブックマークしました"),
               duration_ms=1500)
    else:
        notice(shell.page, "info", tr(f"{when} is bookmarked already", f"{when} 已有书签", f"{when} は登録済みです"),
               duration_ms=1500)


@ft.component
def MarkRow(mark, title: str, on_seek: Callable[[object], Awaitable[None]]):
    shell = use_shell()
    palette = palette_for(shell.page)
    editing, set_editing = ft.use_state(False)
    run = shell.page.run_task

    def typing():
        if not editing:
            return None
        owner = object()
        shell.typing.add(owner)  # Space, M and the arrows are the note's, not the player's
        return lambda: shell.typing.discard(owner)

    ft.use_effect(typing, [editing])

    async def save(e) -> None:
        text = str(e.control.value or "")
        set_editing(False)
        if text.strip() != mark.note:
            await shell.marks.note(mark.id, text)

    name = mark.note or title
    text: ft.Control = ft.TextField(
        value=mark.note, dense=True, expand=True, autofocus=True, border_radius=Radius.CONTROL,
        hint_text=tr("Note", "备注", "メモ"), on_submit=save, on_blur=save,
    ) if editing else ft.Column(expand=True, spacing=0, controls=[
        ft.Text(name or tr("No note", "无备注", "メモなし"), max_lines=2, overflow=ft.TextOverflow.ELLIPSIS,
                style=text_style(TYPE.body, color=None if name else palette.on_surface_variant)),
        *([ft.Text(title, style=text_style(TYPE.meta, color=palette.on_surface_variant), max_lines=1,
                   overflow=ft.TextOverflow.ELLIPSIS)] if title and mark.note else []),
    ])
    return ft.Container(
        border_radius=Radius.CONTROL, padding=ft.Padding.only(left=Space.SM),
        on_click=None if editing else lambda _e: run(on_seek, mark),
        tooltip=None if editing else tr("Play from here", "从这里播放", "ここから再生"),
        content=ft.Row(spacing=Space.XS, controls=[
            ft.Container(width=60, content=ft.Text(clock(mark.position_ms),
                                                   style=text_style(TYPE.label, color=palette.primary))),
            text,
            ft.IconButton(icon=AppIcon.EDIT, tooltip=tr("Edit the note", "编辑备注", "メモを編集"),
                          on_click=lambda _e: set_editing(not editing)),
            ft.IconButton(icon=AppIcon.DELETE, tooltip=tr("Remove", "删除", "削除"),
                          on_click=lambda _e: run(shell.marks.delete, mark.id)),
        ]))


@ft.component
def MarkList(keys: tuple[str, ...], on_seek, on_add=None, titles: tuple[tuple[str, str], ...] = (),
             height: float | None = None):
    """``titles``: (key, name) shown per mark when several tracks are listed; ``on_add``: "here"."""
    shell = use_shell()
    palette = palette_for(shell.page)
    marks = use_marks(shell, keys)
    names = dict(titles)
    rows: list[ft.Control] = [MarkRow(mark, names.get(mark.key, ""), on_seek, key=f"mark:{mark.id}") for mark in marks]
    if not rows:
        rows = [ft.Container(padding=Space.LG, alignment=ft.Alignment.CENTER, content=ft.Text(
            tr("Mark a moment to come back to it later.", "给喜欢的时刻加个书签，之后可以直接跳回来。",
               "気に入った場面に印を付けると、あとで戻れます。"),
            text_align=ft.TextAlign.CENTER, style=text_style(TYPE.meta, color=palette.on_surface_variant)))]
    top = [] if on_add is None else [ft.Row(alignment=ft.MainAxisAlignment.CENTER, controls=[
        ft.OutlinedButton(content=tr("Bookmark this moment", "在此处加书签", "この場面をブックマーク"),
                          icon=AppIcon.ADD, on_click=lambda _e: shell.page.run_task(on_add))])]
    return ft.Container(height=height, content=ft.Column(spacing=Space.XS, tight=height is None, controls=[
        *top, ft.ListView(expand=True, spacing=0, controls=rows) if height is not None else
        ft.Column(spacing=0, tight=True, controls=rows)]))


def open_marks(shell, key: str, on_seek, on_add) -> None:
    """The marks of one video, in a dialog."""
    page = shell.page
    width = min(520, max(280, (page.width or 520) - 2 * Space.XL))

    async def seek(mark) -> None:
        page.pop_dialog()
        await on_seek(mark)

    page.show_dialog(ft.AlertDialog(
        title=ft.Text(marks_title()),
        content=ft.Container(width=width, content=component_content(
            MarkList, (key,), seek, on_add, height=min(360, (page.height or 600) * 0.5))),
        actions=[ft.TextButton(content=tr("Close", "关闭", "閉じる"), on_click=lambda _e: page.pop_dialog())]))
