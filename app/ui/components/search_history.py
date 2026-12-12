"""A short recent-search menu and the active site's full, editable list."""
from __future__ import annotations

import flet as ft

from ...i18n import tr
from ...presentation.search.history_entries import search_history_label
from ..icons import AppIcon
from ..services.dialogs import confirm
from ..services.notify import notice
from ..theme import palette_for, text_style
from ..tokens import TYPE, Radius, Size, Space
from .field_clear import clear_suffix


def management_label() -> str:
    return tr("Manage search history", "管理搜索记录", "検索履歴の管理")


def history_menu(shell) -> ft.Control:
    store = shell.search
    key = store.site_key
    history = store.recent()
    short = shell.state.layout.usable_height < 620 or shell.state.layout.content_width < 500

    def choose(entry):
        if key == store.site_key and entry in store.recent():
            store.apply_history(entry)

    items = [ft.PopupMenuItem(
        content=ft.Text(search_history_label(entry), max_lines=2, overflow=ft.TextOverflow.ELLIPSIS),
        icon=AppIcon.HISTORY, on_click=lambda _e, entry=entry: choose(entry),
    ) for entry in history[:5 if short else 10]]
    if history:
        items.extend([ft.PopupMenuItem(), ft.PopupMenuItem(
            icon=AppIcon.TUNE, content=management_label(), on_click=lambda _e: open_history(shell))])
    else:
        items.append(ft.PopupMenuItem(content=tr("No recent searches", "还没有搜索记录", "検索履歴はありません"), disabled=True))
    return ft.PopupMenuButton(key="recent-searches", icon=AppIcon.HISTORY, tooltip=tr(
        "Recent searches", "搜索记录", "検索履歴"), items=items)


def open_history(shell) -> None:
    from .. import routes

    store, page = shell.search, shell.page
    site = shell.state.browse_site
    palette = palette_for(page)
    view = shell.state.layout
    count = len(store.recent())
    if not count:
        return
    rows = ft.ListView(expand=True, spacing=Space.XS)
    field = ft.TextField(
        key="history-filter", dense=True, prefix_icon=AppIcon.SEARCH, visible=count > 8,
        hint_text=tr("Filter searches", "筛选搜索记录", "履歴を絞り込む"), on_change=lambda _e: refresh())
    busy = False

    def close(_e=None):
        dialog.open = False
        dialog.update()

    def choose(entry):
        if busy or store.site_key != site.key or entry not in store.recent():
            return
        close()
        store.apply_history(entry)
        if shell.state.destination != routes.SEARCH:
            shell.open(routes.route(routes.SEARCH))

    async def remove(entry):
        nonlocal busy
        if busy or store.site_key != site.key:
            return
        busy = True
        try:
            if entry is None and not await confirm(
                page, tr("Clear this site's searches?", "清空本站搜索记录？", "このサイトの検索履歴を消去しますか？"),
                tr(f"Delete all searches for {site.label}, including hidden matches.",
                   f"将删除 {site.label} 的全部记录，包括被筛选隐藏的记录。",
                   f"{site.label} の履歴を、絞り込みで非表示のものも含めて削除します。"),
                confirm_label=tr("Clear", "清空", "消去"), danger=True,
            ):
                return
            if dialog.open and site.key == store.site_key:
                await store.history.remove(site.key, entry)
        except Exception:
            notice(page, "warning", tr("Could not update search history.", "未能更新搜索记录。", "検索履歴を更新できませんでした。"))
        finally:
            busy = False
            if dialog.open:
                if site.key != store.site_key or not store.recent():
                    close()
                else:
                    refresh()

    def row(entry, label):
        title = entry.get("keyword") or label.partition(" · ")[0]
        detail = label.removeprefix(title).removeprefix(" · ").removesuffix(f" · {site.label}")
        return ft.Row(spacing=Space.XS, controls=[
            ft.Container(expand=True, ink=True, padding=Space.SM, border_radius=Radius.CONTROL, tooltip=label,
                         on_click=lambda _e: choose(entry),
                         content=ft.Column(spacing=Space.XXS, controls=[
                             ft.Text(title, style=text_style(TYPE.label), max_lines=2, overflow=ft.TextOverflow.ELLIPSIS),
                             ft.Text(detail, style=text_style(TYPE.meta, color=palette.on_surface_variant),
                                     max_lines=2, overflow=ft.TextOverflow.ELLIPSIS),
                         ])),
            ft.IconButton(icon=AppIcon.DELETE, tooltip=tr("Delete this search", "删除这条记录", "この検索を削除"),
                          on_click=lambda _e: page.run_task(remove, entry)),
        ])

    def clear_filter(_e):
        field.value = ""
        refresh()

    def refresh():
        if site.key != store.site_key:
            close()
            return
        term = (field.value or "").strip().casefold()
        field.suffix = clear_suffix(clear_filter) if field.value else None
        labels = ((entry, search_history_label(entry)) for entry in store.recent())
        rows.controls = [row(entry, label) for entry, label in labels if term in label.casefold()]
        if not rows.controls:
            rows.controls = [ft.Text(tr("No matching searches.", "没有匹配的记录。", "一致する履歴がありません。"))]
        if dialog.open:
            dialog.update()

    title = tr("Search history", "搜索记录", "検索履歴")
    dialog = ft.AlertDialog(
        title=ft.Text(f"{title} · {site.label}", style=text_style(TYPE.section_title_compact)),
        inset_padding=Space.MD, content_padding=ft.Padding.symmetric(horizontal=Space.MD, vertical=Space.SM),
        content=ft.Container(
            width=Size.DIALOG_MAX_WIDTH, height=max(72, min(480, view.usable_height - 208, count * 66 + 12)),
            content=ft.Column(spacing=Space.SM, controls=[field, rows])),
        actions=[
            ft.TextButton(content=tr("Clear this site", "清空本站记录", "このサイトの履歴を消去"),
                          on_click=lambda _e: page.run_task(remove, None)),
            ft.FilledButton(content=tr("Close", "关闭", "閉じる"), on_click=close),
        ])
    refresh()
    page.show_dialog(dialog)
