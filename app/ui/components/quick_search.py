"""A single site-scoped picker for saved searches, recents and new video queries."""
from __future__ import annotations

import flet as ft

from ...core import providers
from ...i18n import tr
from ...presentation import shortcuts
from ...presentation.clipboard_links import browse_link
from ...presentation.search.history_entries import query_key, search_history_label
from ...presentation.search.options import source_label
from ...presentation.search.presets import SearchPreset, matches, savable_entry
from .. import routes
from ..icons import AppIcon
from ..services.dialogs import dialog_open
from ..theme import palette_for, text_style
from ..tokens import TYPE, Size, Space
from .field_clear import clear_suffix
from .search_history import entry_title, management_label, open_history, search_row, show_results
from .search_presets import edit_preset, remove_preset, rename_label, save_label, update_label


def quick_label() -> str:
    return tr("Quick search", "快捷搜索", "クイック検索")


def quick_search_button(shell) -> ft.Control:
    view = shell.state.layout
    tip = tr("Quick search and history", "快捷搜索与搜索记录", "クイック検索と履歴")
    if view.is_desktop and (key := shortcuts.key_for("focus_search")):
        tip = f"{tip} · {shortcuts.native_text(key)}"
    props = dict(key="quick-search", icon=AppIcon.QUICK_SEARCH, tooltip=tip,
                 on_click=lambda _e: open_quick_search(shell))
    if view.body_width() >= 1020:
        return ft.TextButton(content=quick_label(), **props)
    return ft.IconButton(**props)


def open_quick_search(shell) -> None:
    if not dialog_open(shell.page) and shell.search.site_key == shell.state.browse_site.key:
        _QuickSearch(shell).show()


class _QuickSearch:
    def __init__(self, shell):
        self.shell = shell
        self.store, self.page = shell.search, shell.page
        self.site, self.view = shell.state.browse_site, shell.state.layout
        self.palette = palette_for(self.page)
        self.current = self.store.current_query() if shell.state.path == routes.route(routes.SEARCH) else None
        self.field = ft.TextField(
            key="quick-query", dense=True, autofocus=self.view.is_desktop,
            hint_text=tr("Keyword, link or saved name", "关键词、链接或常用搜索名", "キーワード、リンク、保存名"),
            prefix_icon=AppIcon.SEARCH, text_input_action=ft.TextInputAction.SEARCH,
            on_change=lambda _e: self.refresh(), on_submit=self.submit,
        )
        self.rows = ft.Column(expand=True, scroll=ft.ScrollMode.AUTO, spacing=Space.XS)
        self.dialog = ft.AlertDialog(
            key="quick-search-dialog", inset_padding=Space.MD, content_padding=Space.MD,
            content=ft.Container(width=Size.DIALOG_MAX_WIDTH, height=min(510, max(144, self.view.usable_height - 72)),
                                 content=ft.Column(spacing=Space.SM, controls=[
                                     self.header(), ft.KeyboardListener(content=self.field, on_key_down=self.move),
                                     self.rows])),
        )

    def show(self):
        self.refresh()
        self.page.show_dialog(self.dialog)

    def header(self):
        return ft.Row(spacing=Space.XS, controls=[
            ft.Text(f"{quick_label()} · {self.site.label}", style=text_style(TYPE.section_title_compact),
                    expand=True, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
            *([ft.IconButton(key="all-searches", icon=AppIcon.HISTORY, tooltip=management_label(),
                             on_click=self.manage)] if self.store.recent() else []),
            ft.IconButton(icon=AppIcon.CLOSE, tooltip=tr("Close", "关闭", "閉じる"), on_click=self.close),
        ])

    def active(self):
        return self.dialog.open and self.store.site_key == self.site.key == self.shell.state.browse_site.key

    def close(self, _e=None):
        if self.dialog.open:
            self.dialog.open = False
            self.dialog.update()

    def manage(self, _e):
        if self.active():
            self.close()
            open_history(self.shell)

    def edit(self, entry, previous=None):
        if self.active() and (not previous or previous in self.store.saved_queries()):
            edit_preset(self.shell, entry, self.refresh, previous=previous)

    def menu(self, item: SearchPreset):
        def remove(_e):
            if self.active():
                self.page.run_task(remove_preset, self.shell, item, self.refresh)

        actions = [ft.PopupMenuItem(icon=AppIcon.EDIT, content=rename_label(),
                                    on_click=lambda _e: self.edit(item.entry, item))]
        if self.can_save:
            actions.append(ft.PopupMenuItem(icon=AppIcon.SYNC, content=update_label(),
                                            on_click=lambda _e: self.edit(self.current, item)))
        actions.append(ft.PopupMenuItem(icon=AppIcon.DELETE, content=tr("Remove", "移除", "削除"), on_click=remove))
        return ft.PopupMenuButton(icon=AppIcon.MORE, items=actions,
                                  tooltip=tr("Edit saved search", "编辑常用搜索", "保存した検索を編集"))

    def run(self, entry, *, saved=None, recent=False):
        if not self.active() or not self.store.source_allowed(entry["source"]):
            self.close()
            return
        if (saved and saved not in self.store.saved_queries()) or (recent and entry not in self.store.recent()):
            self.refresh()
            return
        self.close()
        show_results(self.shell, entry)

    def clear(self, _e):
        self.field.value = ""
        self.refresh()

    def submit(self, _e):
        if self.active() and self.choices:
            self.choices[self.index].controls[0].on_click(None)

    async def move(self, event):
        if not self.active() or not self.choices or event.key not in ("Arrow Up", "Arrow Down"):
            return
        self.choices[self.index].controls[0].bgcolor = None
        self.index = (self.index + (1 if event.key == "Arrow Down" else -1)) % len(self.choices)
        selected = self.choices[self.index]
        selected.controls[0].bgcolor = self.palette.primary_container
        self.rows.update()
        await self.rows.scroll_to(scroll_key=selected.key)

    def choice(self, title, label, icon, action, trailing=None):
        row = search_row(self.palette, title, label, action, key=ft.ScrollKey(f"choice-{len(self.choices)}"),
                         icon=icon, trailing=trailing, highlighted=not self.choices and self.view.is_desktop)
        self.choices.append(row)
        self.rows.controls.append(row)

    def section(self, text):
        self.rows.controls.append(ft.Container(padding=ft.Padding.only(left=Space.SM, top=Space.SM),
                                               content=ft.Text(text, style=text_style(TYPE.label, color=self.palette.primary))))

    def typed_action(self, text):
        entry = {"keyword": text, "source": self.store.state.source, "scope": "videos", "sort": "date"}
        if link := browse_link(text):
            name = providers.BROWSE_SITES[link.site].label
            title = tr(f"Open on {name}", f"在 {name} 打开", f"{name} で開く")
            self.choice(title, link.url or search_history_label(savable_entry(link.site, {
                **entry, "source": providers.BROWSE_SITES[link.site].provider}) or entry),
                AppIcon.LINK, lambda _e: self.run(entry))
        elif "://" in text:
            self.rows.controls.append(ft.Text(tr(
                "Enter a supported link or a keyword.", "请输入支持的链接或关键词。", "対応するリンクかキーワードを入力してください。")))
        else:
            source = source_label(entry["source"], short=True)
            title = tr(f"Search videos for “{text}”", f"搜索视频「{text}」", f"「{text}」の動画を検索")
            hint = [ft.Icon(AppIcon.ENTER, size=Size.ICON_SM)] if not self.choices and self.view.is_desktop else []
            self.choice(title, source, AppIcon.SEARCH, lambda _e: self.run(entry), hint)

    def refresh(self):
        if self.store.site_key != self.site.key:
            self.close()
            return
        text = (self.field.value or "").strip()
        self.field.suffix = clear_suffix(self.clear) if self.field.value else None
        self.index, self.choices, self.rows.controls = 0, [], []
        saved = self.store.saved_queries()
        keys = {query_key(item.entry) for item in saved}
        self.can_save = self.current and query_key(self.current) not in keys
        exact = next((s for s in saved if s.name.casefold() == text.casefold()), None)
        if text and not exact:
            self.typed_action(text)
        elif not text and self.can_save:
            title = tr("Save current search", "保存当前搜索", "現在の検索を保存")
            self.rows.controls.append(search_row(self.palette, title, search_history_label(self.current),
                                                  lambda _e: self.edit(self.current), key="save-current",
                                                  icon=AppIcon.SAVE_SEARCH))
        first = True
        for item in sorted(saved, key=lambda s: s != exact):
            label = search_history_label(item.entry)
            if matches(item.entry, label, text, item.name):
                if first:
                    self.section(tr("Saved searches", "常用搜索", "保存した検索"))
                    first = False
                self.choice(item.name, label, AppIcon.SAVED_SEARCH,
                            lambda _e, item=item: self.run(item.entry, saved=item), [self.menu(item)])
        if exact:
            self.typed_action(text)
        first = True
        for entry in self.store.recent():
            if query_key(entry) in keys:
                continue
            label = search_history_label(entry)
            if not matches(entry, label, text):
                continue
            if first:
                self.section(tr("Recent searches", "最近搜索", "最近の検索"))
                first = False
            clean = savable_entry(self.site.key, entry)
            save = ft.IconButton(icon=AppIcon.SAVE_SEARCH, tooltip=save_label(),
                                 on_click=lambda _e, clean=clean: self.edit(clean))
            self.choice(entry_title(entry, label), label, AppIcon.HISTORY,
                        lambda _e, entry=entry: self.run(entry, recent=True), [save] if clean else [])
        if not text and not self.choices:
            self.rows.controls.append(ft.Text(tr(
                "Save a search here to reuse its filters.", "在这里保存搜索，下次可直接使用同一组条件。",
                "検索を保存すると次回も同じ条件で検索できます。"),
                style=text_style(TYPE.meta, color=self.palette.on_surface_variant)))
        if self.dialog.open:
            self.dialog.update()
