"""Name, update and remove searches without leaving the quick-search list."""
from __future__ import annotations

import flet as ft

from ...i18n import tr
from ...presentation.search.history_entries import search_history_label
from ...presentation.search.presets import NAME_LIMIT, SearchPreset, name_issue, suggested_name
from ..icons import AppIcon
from ..services.dialogs import confirm
from ..services.notify import notice
from ..theme import palette_for, text_style
from ..tokens import TYPE, Size, Space


def save_label() -> str:
    return tr("Save search", "保存搜索", "検索を保存")


def rename_label() -> str:
    return tr("Rename", "重命名", "名前を変更")


def update_label() -> str:
    return tr("Replace with current filters", "用当前条件替换", "現在の条件で上書き")


def _failure() -> str:
    return tr("Could not update saved searches. Try again.", "未能更新常用搜索，请重试。", "保存した検索を更新できませんでした。再試行してください。")


def edit_preset(shell, entry: dict[str, str], on_change, *, previous: SearchPreset | None = None) -> None:
    store, page = shell.search, shell.page
    site, items = store.site_key, store.presets.items(store.site_key)
    palette = palette_for(page)
    replacing = previous is not None and entry != previous.entry
    title = update_label() if replacing else rename_label() if previous else save_label()
    initial = previous.name if previous else suggested_name(entry)
    busy = False

    def close(_e=None):
        dialog.open = False
        dialog.update()

    async def save(_e):
        nonlocal busy
        if busy or not dialog.open:
            return
        if store.site_key != site or not store.source_allowed(entry["source"]):
            close()
            return
        name = field.value or ""
        field.error = name_issue(name, store.presets.items(site), previous) or None
        if field.error:
            field.update()
            return
        busy = submit.disabled = field.disabled = True
        dialog.update()
        try:
            await store.presets.save(site, name, entry, previous=previous)
        except Exception:
            busy = submit.disabled = field.disabled = False
            if dialog.open:
                field.error = _failure()
                dialog.update()
            return
        if dialog.open:
            close()
        if store.site_key == site:
            on_change()

    def changed(_e):
        if field.error or field.selection is not None:
            # Only select the suggested name on entry, never after a validation error.
            field.error = field.selection = None
            field.update()

    if not previous and name_issue(initial, items):
        initial = ""
    field = ft.TextField(
        key="preset-name", label=tr("Name", "名称", "名前"), value=initial, max_length=NAME_LIMIT,
        autofocus=True, dense=True, on_change=changed, on_submit=save,
        selection=ft.TextSelection(0, len(initial.encode("utf-16-le")) // 2),
    )
    submit = ft.FilledButton(key="save-preset", content=(
        tr("Replace", "替换", "上書き") if replacing else tr("Save", "保存", "保存")), on_click=save)
    description = (tr("On this device only", "仅保存在此设备", "この端末にのみ保存") if store.presets.persistent else
                   tr("Only for this session", "仅在本次会话中保留", "このセッションでのみ保持"))
    details = [field]
    if replacing:
        details.append(ft.Text(search_history_label(previous.entry), style=text_style(TYPE.meta, color=palette.on_surface_variant),
                               max_lines=2, overflow=ft.TextOverflow.ELLIPSIS))
        details.append(ft.Icon(AppIcon.SORT_DESC, size=Size.ICON_SM))
    details.extend([ft.Text(search_history_label(entry), style=text_style(TYPE.body), selectable=True),
                    ft.Text(description, style=text_style(TYPE.meta, color=palette.on_surface_variant))])
    dialog = ft.AlertDialog(
        title=ft.Text(title, style=text_style(TYPE.section_title_compact)), inset_padding=Space.MD,
        content=ft.Container(width=Size.DIALOG_MAX_WIDTH, content=ft.Column(tight=True, spacing=Space.SM, controls=details)),
        scrollable=True,
        actions=[ft.TextButton(content=tr("Cancel", "取消", "キャンセル"), on_click=close), submit],
    )
    page.show_dialog(dialog)


async def remove_preset(shell, item: SearchPreset, on_change) -> None:
    store, site = shell.search, shell.search.site_key
    if item not in store.saved_queries():
        return
    title = tr("Remove saved search?", "移除常用搜索？", "保存した検索を削除しますか？")
    if not await confirm(shell.page, title, item.name, informative=search_history_label(item.entry),
                         confirm_label=tr("Remove", "移除", "削除"), danger=True):
        return
    if store.site_key == site:
        try:
            await store.presets.remove(site, item)
        except Exception:
            notice(shell.page, "warning", _failure())
        else:
            on_change()
