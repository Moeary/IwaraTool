"""Manage all recent searches for the active site, independently of named searches."""
from __future__ import annotations

import flet as ft

from ...i18n import tr
from ...presentation.clipboard_links import search_target
from ...presentation.search.history_entries import query_key, search_history_label
from ...presentation.search.presets import matches, savable_entry
from .. import layout
from ..icons import AppIcon
from ..services.dialogs import confirm
from ..services.notify import notice
from ..theme import palette_for, text_style
from ..tokens import TYPE, Size, Space
from .field_clear import clear_suffix
from .search_presets import edit_preset, save_label
from .search_rows import entry_title, search_dialog, search_row


def management_label() -> str:
    return tr("Manage search history", "管理搜索记录", "検索履歴の管理")


def show_results(shell, entry) -> None:
    from .. import routes

    link = search_target(entry.get("keyword", ""), shell.search.site_key, entry["source"], entry.get("scope", "videos"))
    if link:
        shell.open_link(link)
        return
    shell.search.apply_history(entry)
    shell.search.set_options_open(True)
    shell.open(routes.route(routes.SEARCH))


def open_history(shell, *, term: str = "") -> None:
    store, page = shell.search, shell.page
    site = shell.state.browse_site
    palette = palette_for(page)
    view = shell.state.layout
    count = len(store.recent())
    if not count:
        return
    short = view.height_class == layout.HEIGHT_COMPACT
    rows = ft.ListView(expand=True, spacing=Space.XS)
    field = ft.TextField(
        key="history-filter", value=term, dense=True, prefix_icon=AppIcon.SEARCH,
        label=site.label if short else None, visible=short or bool(term) or count > 8,
        hint_text=tr("Filter searches", "筛选搜索记录", "履歴を絞り込む"), on_change=lambda _e: refresh())
    busy = False

    def close(_e=None):
        dialog.open = False
        dialog.update()

    def choose(entry):
        if busy or not dialog.open or store.site_key != site.key or entry not in store.recent():
            return
        close()
        show_results(shell, entry)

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

    def row(entry, label, saved):
        actions = []
        clean = savable_entry(site.key, entry)
        if clean and query_key(clean) not in saved:
            actions.append(ft.IconButton(icon=AppIcon.SAVE_SEARCH, tooltip=save_label(),
                                         on_click=lambda _e: save(clean)))
        actions.append(ft.IconButton(icon=AppIcon.DELETE,
                                     tooltip=tr("Delete this search", "删除这条记录", "この検索を削除"),
                                     on_click=lambda _e: page.run_task(remove, entry)))
        return search_row(palette, entry_title(entry, label), label, lambda _e: choose(entry), trailing=actions)

    def save(entry):
        if dialog.open and not busy and store.site_key == site.key:
            edit_preset(shell, entry, refresh)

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
        saved = {query_key(item.entry) for item in store.saved_queries()}
        rows.controls = [row(entry, label, saved) for entry, label in labels if matches(entry, label, term)]
        if not rows.controls:
            rows.controls = [ft.Text(tr("No matching searches.", "没有匹配的记录。", "一致する履歴がありません。"))]
        if dialog.open:
            dialog.update()

    title = tr("Search history", "搜索记录", "検索履歴")
    caption = ft.Text(f"{title} · {site.label}", style=text_style(TYPE.section_title_compact),
                      max_lines=1, overflow=ft.TextOverflow.ELLIPSIS)
    clear_text = tr("Clear this site", "清空本站记录", "このサイトの履歴を消去")
    clear_props = dict(icon=AppIcon.CLEAN, on_click=lambda _e: page.run_task(remove, None))
    clear = (ft.IconButton(tooltip=clear_text, **clear_props) if short or view.width < Size.DIALOG_MAX_WIDTH else
             ft.TextButton(content=clear_text, **clear_props))
    dialog = search_dialog(view, "search-history-dialog", caption, field, rows, close, action=clear,
                           height=min(480, count * 70 + (132 if field.visible else 82)))
    refresh()
    page.show_dialog(dialog)
