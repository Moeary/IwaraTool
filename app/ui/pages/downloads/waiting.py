"""``/downloads/waiting/<batch>``: the videos of one waiting batch, ticked as they would download.

What the rule stops, and what was downloaded before, can be ticked all the same: it then downloads without the
rule's filters.  Confirming downloads what is ticked, and the rest of the batch leaves the list.
"""
from __future__ import annotations

import flet as ft

from ....core import asmr
from ....core.download.staging import STAGE_HERE, STAGE_SKIP
from ....core.models import DownloadTask
from ....core.rules import PAGE_RULE_FOLLOW_DEFAULT
from ....i18n import tr
from ....presentation.downloads.staging import group_label, picked_notice
from ....presentation.downloads.task_text import task_cover_url
from ....presentation.formatting import short_date
from ... import layout, routes
from ...components.cover import Cover
from ...components.page_frame import PageFrame
from ...icons import AppIcon
from ...services.notify import notice
from ...stores.app_state import subscribe, use_shell
from ...stores.waiting import WaitingStore, can_pick, ready
from ...theme import palette_for, text_style
from ...tokens import TYPE, Radius, Size, Space
from ..collection import centered

MARK_W = 40  # the check box, or what stands in its place


@ft.component
def _VideoRow(store: WaitingStore, task: DownloadTask, picked: bool, busy: bool, compact: bool, palette, language):
    choosable = can_pick(task)
    muted = palette.on_surface_variant
    path = task.stage_path if ready(task) and not task.stage_reason else ""
    if ready(task):
        said, color = task.stage_reason or path, muted  # what is checked later, or where it goes
    else:
        said = task.stage_reason
        color = palette.warning.fg if task.stage_verdict == STAGE_SKIP else muted if task.stage_verdict == STAGE_HERE \
            else palette.danger.fg
    mark = ft.Checkbox(value=picked, disabled=busy, on_change=lambda _e: store.toggle(task.task_id)) if choosable else \
        ft.Icon(AppIcon.CHECK if task.stage_verdict == STAGE_HERE else AppIcon.CLOSE, size=Size.ICON, color=muted)
    meta = " · ".join(part for part in (task.author or task.username, short_date(task.published_at)) if part)
    return ft.Container(
        padding=ft.Padding.symmetric(vertical=Space.XS), border_radius=Radius.CONTROL,
        on_click=(lambda _e: store.toggle(task.task_id)) if choosable else None,
        content=ft.Row(spacing=Space.SM, vertical_alignment=ft.CrossAxisAlignment.CENTER, controls=[
            ft.Container(width=MARK_W, alignment=ft.Alignment.CENTER, content=mark),
            Cover("video", task.video_id, task_cover_url(task), 72 if compact else 112, task.thumbnail_path,
                  icon=AppIcon.AUDIO if asmr.native_id(task.video_id) else AppIcon.VIDEO),
            ft.Column(spacing=2, expand=True, controls=[
                ft.Text(task.title or task.video_id, style=text_style(TYPE.card_title), max_lines=2,
                        overflow=ft.TextOverflow.ELLIPSIS),
                *([ft.Text(meta, style=text_style(TYPE.meta, color=muted), max_lines=1,
                           overflow=ft.TextOverflow.ELLIPSIS)] if meta else []),
                *([ft.Text(said, style=text_style(TYPE.meta, color=color), max_lines=1 if path else 2,
                           overflow=ft.TextOverflow.ELLIPSIS, tooltip=said)] if said else []),
            ]),
        ]))


VideoRow = ft.memo(_VideoRow)  # ticking one does not build the others again


def _rule_picker(shell, store: WaitingStore, compact: bool) -> ft.Control | None:
    """The rule of the batch: another one checks it again at once."""
    choices = [(key, label) for key, label in shell.downloads.rule_choices() if key != PAGE_RULE_FOLLOW_DEFAULT]
    if len(choices) < 2:
        return None
    current = store.rule_id if store.rule_id in dict(choices) else shell.downloads.resolve_rule("")
    picker = ft.Dropdown(
        label=tr("Download rule", "下载规则", "ダウンロードルール"), value=current, dense=True, disabled=store.state.busy,
        expand=compact, width=None if compact else 360,
        options=[ft.DropdownOption(key=key, text=label) for key, label in choices],
        on_select=lambda e: shell.page.run_task(store.set_rule, str(e.control.value or current)))
    return ft.Row(controls=[picker])


def _head(shell, store: WaitingStore, compact: bool) -> ft.Control:
    state = store.state
    groups, shown = store.groups(), [task.task_id for task in store.shown() if can_pick(task)]
    every = bool(shown) and state.picked.issuperset(shown)
    muted = palette_for(shell.page).on_surface_variant
    rows: list[ft.Control | None] = [
        ft.Text(tr("Tick what to download. Videos the rule stops, or that were downloaded before, can be ticked too.",
                   "勾选要下载的作品。被规则拦下、或以前下载过的也可以勾选，勾上后照常下载。",
                   "保存する作品を選んでください。ルールで止まった作品や以前保存した作品も選べます。"),
                style=text_style(TYPE.body, color=muted)),
        _rule_picker(shell, store, compact)]
    if len(groups) > 1:
        choices = [("", tr("All", "全部", "すべて"), len(state.tasks)),
                   *((group, group_label(group), count) for group, count in groups.items())]
        rows.append(ft.Row(spacing=Space.SM, scroll=ft.ScrollMode.AUTO, controls=[
            ft.Chip(label=f"{label} {count}", selected=state.group == group, show_checkmark=False,
                    on_select=lambda _e, group=group: store.set_group(group)) for group, label, count in choices]))
    rows.append(ft.Row(controls=[
        ft.Text(tr(f"{len(state.picked)} of {len(state.tasks)} ticked", f"已选 {len(state.picked)} / {len(state.tasks)}",
                   f"{len(state.tasks)} 件中 {len(state.picked)} 件を選択"), style=text_style(TYPE.label), expand=True),
        *([ft.TextButton(content=tr("Select none", "全不选", "選択を解除") if every else tr("Select all", "全选", "すべて選択"),
                         disabled=state.busy, on_click=lambda _e: store.tick_shown(not every))] if shown else [])]))
    if state.error:
        rows.append(ft.Text(state.error, style=text_style(TYPE.body, color=palette_for(shell.page).danger.fg)))
    return ft.Container(padding=ft.Padding.only(bottom=Space.SM), content=ft.Column(
        spacing=Space.MD, controls=[row for row in rows if row is not None]))


@ft.component
def WaitingPage(batch_id: str):
    shell = use_shell()
    store, _ = ft.use_state(lambda: WaitingStore(shell, batch_id))
    state = store.state
    subscribe(state)
    page, palette = shell.page, palette_for(shell.page)
    compact = shell.state.layout.width_class == layout.WIDTH_COMPACT
    ft.use_effect(store.load, [shell.state.staged_downloads])  # confirmed or added to somewhere else

    async def leave() -> None:
        shell.navigator.go_root(routes.DOWNLOADS)
        await shell.refresh_badges()

    async def confirm() -> None:
        wanted = len(state.picked)
        result = await store.confirm()
        if result is not None:
            notice(page, *picked_notice(result, wanted))
            await leave()

    async def discard() -> None:
        if await store.discard() is not None:
            await leave()

    title = next((task.batch_label for task in state.tasks if task.batch_label), "") or tr("Waiting list", "待确认", "確認待ち")
    if not state.loaded:
        body: ft.Control = ft.Container(expand=True, alignment=ft.Alignment.CENTER, content=ft.ProgressRing())
    elif not state.tasks:
        body = centered(AppIcon.WARNING if state.error else AppIcon.EMPTY, state.error or tr(
            "Nothing of this batch waits any more.", "这一批已经处理完了。", "この一括分はもう確認待ちにありません。"))
    else:
        picked = len(state.picked)
        body = ft.Column(expand=True, spacing=Space.SM, controls=[
            ft.ListView(expand=True, build_controls_on_demand=True, padding=ft.Padding.only(bottom=Space.LG), controls=[
                _head(shell, store, compact),
                *[VideoRow(store, task, task.task_id in state.picked, state.busy, compact, palette, shell.state.language,
                           key=task.task_id) for task in store.shown()]]),
            ft.Row(alignment=ft.MainAxisAlignment.END, spacing=Space.SM, controls=[
                ft.TextButton(content=tr("Discard the batch", "放弃这一批", "この一括分を破棄"), icon=AppIcon.DELETE,
                              disabled=state.busy, on_click=lambda _e: page.run_task(discard)),
                ft.FilledButton(content=tr(f"Confirm {picked}", f"确认 {picked} 个", f"{picked} 件を確定"),
                                icon=AppIcon.DOWNLOAD, disabled=state.busy or not picked,
                                on_click=lambda _e: page.run_task(confirm))]),
            *([ft.Container(height=72)] if shell.audio.now.work_key else []),  # the audio bar lies over the page
        ])
    return PageFrame(title=title, body=body, max_width=layout.MAX_WIDTH_LIST_DETAIL)
