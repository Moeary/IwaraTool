"""One selection bar for search results, account lists and device bookmarks."""
from __future__ import annotations

import flet as ft

from ...core.media_sources import disabled_reason
from ...core.search.models import SearchVideo
from ...i18n import tr
from ...presentation.media.cards import KIND_VIDEO
from ..icons import AppIcon, StateIcon
from ..services.dialogs import confirm
from ..services.notify import notice
from ..stores.app_state import subscribe, use_shell
from ..theme import filled_icon_style, palette_for, text_style
from ..tokens import TYPE, Radius, Space
from . import bookmarks
from .back_step import use_back_step
from .download_sheet import open_download_sheet


def selected_videos(local, store) -> tuple[SearchVideo, ...]:
    """Never save just part of a mixed selection or resolve external links implicitly."""
    result = []
    selected = store.state.selected
    for card in store.cards:
        if card.key not in selected:
            continue
        video = store.items.get(card.key)
        if (card.kind != KIND_VIDEO or not isinstance(video, SearchVideo)
                or card.history_id != video.video_id or not local.records.accepts(video)):
            return ()
        result.append(video)
    return tuple(result) if len(result) == len(selected) else ()


def downloads(store, selected) -> bool:
    """Whether the selection can be downloaded: a list is one site's, and DLsite Play only plays online."""
    first = store.items.get(next(iter(selected), ""))
    return not disabled_reason((getattr(first, "video_id", ""),))


async def edit_saves(local, store, selected, videos: tuple[SearchVideo, ...]) -> None:
    if not videos or not local.active or selected != store.state.selected or local.state.writing:
        return
    shell = local.shell
    title = bookmarks.list_title(local, bookmarks.SAVED)
    remove = store is local.saved
    if remove:
        if len(videos) == 1:
            await bookmarks.change(local, videos[0], False)
            return
        count = len(videos)
        if not await confirm(
            shell.page, tr(f"Remove {count} from {title}?", f"从「{title}」移除 {count} 项？",
                           f"「{title}」から {count} 件を削除しますか？"),
            tr("Downloads and your website account will stay unchanged.", "不会删除下载文件，也不会更改网站账号里的内容。",
               "ダウンロードしたファイルやサイトのアカウントには影響しません。"),
            confirm_label=tr("Remove", "移除", "削除"), danger=True,
        ) or selected != store.state.selected or not local.active:
            return
    changed = await local.change_many(videos, not remove)
    if changed is None:
        if local.active and local.state.error:
            notice(shell.page, "warning", local.state.error)
        return
    if selected == store.state.selected:
        store.clear_selection()
    if remove:
        notice(shell.page, "success", tr(f"Removed {changed} from {title}", f"已从「{title}」移除 {changed} 项",
                                         f"「{title}」から {changed} 件を削除しました"))
    else:
        message = (tr(f"Added {changed} to {title}", f"已将 {changed} 项加入「{title}」", f"「{title}」に {changed} 件追加しました")
                   if changed else tr(f"Already in {title}", f"所选视频都已在「{title}」中", f"すべて「{title}」に保存済みです"))
        bookmarks.offer_view(local, message)


@ft.component
def SelectionBar(store, scope: str, width: float | None = None, *, on_download=None, can_download: bool = True,
                 on_select_all=None):
    shell = use_shell()
    local = shell.bookmarks.current
    state = store.state
    subscribe(state)
    subscribe(local.state)
    selected = state.selected
    count = len(selected)
    use_back_step(shell, bool(count), store.clear_selection)
    if not count:
        return ft.Container(height=0)
    available = width if width is not None else shell.state.layout.body_width()
    videos = selected_videos(local, store)

    def queue(_e) -> None:
        if not local.active or state.selected != selected:
            return
        if on_download is not None:
            on_download()
            return
        values = store.selected_values()

        async def confirmed(rule_id: str) -> None:
            if not local.active or state.selected != selected:
                return
            outcome = await shell.downloads.stage_search_selection(values, rule_id=rule_id)
            if (outcome.get("staged") or outcome.get("direct")) and state.selected == selected:
                store.clear_selection()

        open_download_sheet(
            shell, scope=scope,
            title=tr(f"Download {count} selected", f"下载选中的 {count} 项", f"選択した {count} 件をダウンロード"),
            summary=tr("They are checked first and wait on the Downloads page for your confirmation.",
                       "会先检查一遍，然后在下载页等待确认。",
                       "先に確認し、ダウンロードページで確定を待ちます。"),
            on_confirm=confirmed,
        )

    actions: list[ft.Control] = []
    if videos:
        remove = store is local.saved
        label = bookmarks.save_label(local, remove)
        props = dict(key="selection-saves", tooltip=label, disabled=local.state.writing,
                     icon=AppIcon.REMOVE_SAVED if remove else StateIcon.SAVED.rest,
                     on_click=lambda _e: shell.page.run_task(edit_saves, local, store, selected, videos))
        short = label if local.persistent else bookmarks.list_title(local, bookmarks.SAVED)
        if remove:
            short = tr("Remove", "移除", "削除")
        actions.append(ft.IconButton(**props) if available < 490 else ft.OutlinedButton(content=short, **props))
    if shell.caps.downloads and downloads(store, selected):
        label = tr("Download", "下载", "ダウンロード")
        props = dict(key="selection-download", icon=AppIcon.DOWNLOAD, tooltip=label, on_click=queue, disabled=not can_download)
        actions.append(ft.FilledIconButton(style=filled_icon_style(shell.page), **props) if available < 370 else ft.FilledButton(content=label, **props))

    palette = palette_for(shell.page)
    return ft.Container(
        bgcolor=palette.primary_container, border_radius=Radius.CONTROL,
        padding=ft.Padding.symmetric(horizontal=Space.SM, vertical=Space.XS),
        content=ft.Row(spacing=Space.XS, vertical_alignment=ft.CrossAxisAlignment.CENTER, controls=[
            ft.IconButton(icon=AppIcon.CLOSE, tooltip=tr("Clear selection", "取消选择", "選択を解除"),
                          on_click=lambda _e: store.clear_selection()),
            ft.Text(tr(f"{count} selected", f"已选 {count} 项", f"{count} 件選択"), style=text_style(TYPE.label),
                    expand=True),
            ft.IconButton(icon=AppIcon.SELECT_ALL, tooltip=tr("Select all", "全选", "すべて選択"),
                          on_click=lambda _e: (on_select_all or store.select_all)()),
            *actions,
        ]),
    )
