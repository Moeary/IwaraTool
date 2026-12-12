"""A single site-scoped picker for saved searches, recents and new video queries."""
from __future__ import annotations

import flet as ft

from ...core import providers
from ...i18n import tr
from ...presentation import shortcuts
from ...presentation.clipboard_links import browse_link
from ...presentation.search.history_entries import query_entry, query_key, search_history_label
from ...presentation.search.options import source_label
from ...presentation.search.presets import SearchChoices, SearchPreset, savable_entry
from .. import routes
from ..icons import AppIcon
from ..services.dialogs import dialog_open
from ..theme import palette_for, text_style
from ..tokens import TYPE, Size, Space
from .field_clear import clear_suffix
from .search_history import management_label, open_history, show_results
from .search_rows import QuickResults, entry_title, search_row
from .search_presets import edit_preset, remove_preset, rename_label, save_label, update_label


RECENT_PREVIEW = 6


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
        self.on_search = shell.state.path == routes.route(routes.SEARCH)
        self.current = self.store.current_query() if self.on_search else None
        self.template = None
        self.reload_entries()
        self.results = QuickResults(self.palette, self.view.is_desktop, self.active)
        self.field = ft.TextField(
            key="quick-query", dense=True, autofocus=self.view.is_desktop,
            hint_text=tr("Keyword, link or saved name", "关键词、链接或常用搜索名", "キーワード、リンク、保存名"),
            prefix_icon=AppIcon.SEARCH, text_input_action=ft.TextInputAction.SEARCH,
            on_change=lambda _e: self.render(), on_submit=self.results.submit,
        )
        self.hint = self.field.hint_text
        self.rows = self.results.control
        self.dialog = ft.AlertDialog(
            key="quick-search-dialog", inset_padding=Space.MD, content_padding=Space.MD,
            content=ft.Container(width=Size.DIALOG_MAX_WIDTH, height=min(510, max(144, self.view.usable_height - 72)),
                                 content=ft.Column(spacing=Space.SM, controls=[
                                     self.header(), ft.KeyboardListener(content=self.field, on_key_down=self.results.move),
                                     self.rows])),
        )

    def reload_entries(self):
        self.entries = SearchChoices(self.store.saved_queries(), self.store.recent())
        self.can_save = self.current is not None and query_key(self.current) not in self.entries.keys

    def refresh(self):
        if self.active():
            self.reload_entries()
            self.render()

    def show(self):
        self.render()
        self.page.show_dialog(self.dialog)

    def header(self):
        self.caption = ft.Text(f"{quick_label()} · {self.site.label}", style=text_style(TYPE.section_title_compact),
                               expand=True, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS)
        self.back = ft.IconButton(icon=AppIcon.BACK, visible=False, on_click=self.leave_template,
                                  tooltip=tr("Back to quick search", "返回快捷搜索", "クイック検索に戻る"))
        self.history = ft.IconButton(key="all-searches", icon=AppIcon.HISTORY, tooltip=management_label(),
                                     on_click=self.manage, visible=bool(self.store.recent()))
        return ft.Row(spacing=Space.XS, controls=[
            self.back, self.caption, self.history,
            ft.IconButton(icon=AppIcon.CLOSE, tooltip=tr("Close", "关闭", "閉じる"), on_click=self.close),
        ])

    async def use_template(self, item):
        if not self.active() or item not in self.store.saved_queries():
            return
        self.template = item
        self.previous_text = self.field.value
        self.field.value = item.entry["keyword"]
        self.field.hint_text = tr("New keyword", "输入新关键词", "新しいキーワード")
        self.caption.value = item.name
        self.back.visible, self.history.visible = True, False
        self.field.selection = ft.TextSelection(0, len(self.field.value.encode("utf-16-le")) // 2)
        self.render(selecting=True)
        await self.field.focus()

    def leave_template(self, _e):
        self.template = None
        self.field.value = self.previous_text
        self.field.hint_text = self.hint
        self.caption.value = f"{quick_label()} · {self.site.label}"
        self.back.visible, self.history.visible = False, bool(self.store.recent())
        self.render()

    def active(self):
        return self.dialog.open and self.store.site_key == self.site.key == self.shell.state.browse_site.key

    def close(self, _e=None):
        if self.dialog.open:
            self.dialog.open = False
            self.dialog.update()

    def manage(self, _e):
        if self.active():
            self.close()
            open_history(self.shell, term=(self.field.value or "").strip())

    def edit(self, entry, previous=None):
        if self.active() and (not previous or previous in self.store.saved_queries()):
            edit_preset(self.shell, entry, self.refresh, previous=previous)

    def menu(self, item: SearchPreset):
        def remove(_e):
            if self.active():
                self.page.run_task(remove_preset, self.shell, item, self.refresh)

        async def reuse(_e):
            await self.use_template(item)

        actions = [
            ft.PopupMenuItem(key="reuse-filters", icon=AppIcon.SEARCH, on_click=reuse,
                             content=tr("Change keyword", "换词搜索", "キーワードを変えて検索")),
            ft.PopupMenuItem(icon=AppIcon.EDIT, content=rename_label(), on_click=lambda _e: self.edit(item.entry, item)),
        ]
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
        self.render()

    def typed_action(self, text):
        entry = {"keyword": text, "source": self.store.state.source, "scope": "videos", "sort": "date"}
        if link := browse_link(text):
            target = providers.BROWSE_SITES[link.site]
            name, detail = target.label, link.url
            if filters := link.filters:
                details = query_entry(link.site, filters.keyword, target.provider, "videos",
                                      filters.sort, filters.genre, filters.hanime)
                detail = search_history_label(details)

            def follow(_e):
                if self.active():
                    self.close()
                    self.shell.open_link(link)

            title = tr(f"Open on {name}", f"在 {name} 打开", f"{name} で開く")
            self.results.add(title, detail, AppIcon.LINK, follow)
        elif "://" in text:
            self.rows.controls.append(ft.Text(tr(
                "Enter a supported link or a keyword.", "请输入支持的链接或关键词。", "対応するリンクかキーワードを入力してください。")))
        else:
            source = source_label(entry["source"], short=True)
            title = tr(f"Search videos for “{text}”", f"搜索视频「{text}」", f"「{text}」の動画を検索")
            self.results.add(title, source, AppIcon.SEARCH, lambda _e: self.run(entry))

    def render(self, *, selecting=False):
        if self.store.site_key != self.site.key:
            self.close()
            return
        text = (self.field.value or "").strip()
        self.field.suffix = clear_suffix(self.clear) if self.field.value else None
        if not selecting:
            self.field.selection = None
        self.results.reset()
        if self.template:
            self.template_result(text, self.template)
        else:
            self.matches(text)
        if self.dialog.open:
            self.dialog.update()

    def template_result(self, text, item):
        variant, problem = item.with_keyword(text)
        if problem:
            self.rows.controls.append(ft.Text(problem, style=text_style(TYPE.body)))
        else:
            title = tr("Search with these filters", "按这些条件搜索", "この条件で検索")
            self.results.add(title, search_history_label(variant), AppIcon.SEARCH,
                             lambda _e: self.run(variant, saved=item))
        self.rows.controls.append(ft.Text(tr(
            "This search keeps the original shortcut unchanged.", "仅本次搜索使用新关键词，不改动已保存的条件。",
            "今回の検索にのみ適用され、保存した条件はそのままです。"),
            style=text_style(TYPE.meta, color=self.palette.on_surface_variant)))

    def matches(self, text):
        named = self.entries.named(text)
        exact = named and named[0][0].name.casefold() == text.casefold()
        if text and not exact:
            self.typed_action(text)
        elif not text and self.can_save:
            title = tr("Save current search", "保存当前搜索", "現在の検索を保存")
            self.rows.controls.append(search_row(self.palette, title, search_history_label(self.current),
                                                  lambda _e: self.edit(self.current), key="save-current",
                                                  icon=AppIcon.SAVE_SEARCH))
        if named:
            self.results.section(tr("Saved searches", "常用搜索", "保存した検索"))
        for item, label in named:
            self.results.add(item.name, label, AppIcon.SAVED_SEARCH,
                             lambda _e, item=item: self.run(item.entry, saved=item), [self.menu(item)])
        if exact:
            self.typed_action(text)
        self.recent_rows(text)
        if not text and not self.results.buttons:
            self.rows.controls.append(ft.Text(tr(
                "Save a search here to reuse its filters.", "在这里保存搜索，下次可直接使用同一组条件。",
                "検索を保存すると次回も同じ条件で検索できます。"),
                style=text_style(TYPE.meta, color=self.palette.on_surface_variant)))
            if not self.on_search:
                self.rows.controls.append(ft.TextButton(icon=AppIcon.TUNE, content=tr(
                    "Choose search filters", "去搜索页选条件", "検索ページで条件を選択"), on_click=self.open_filters))

    def open_filters(self, _e):
        if self.active():
            self.close()
            self.store.set_options_open(True)
            self.shell.open(routes.route(routes.SEARCH))

    def recent_rows(self, text):
        recent = self.entries.history(text)
        if not recent:
            return
        self.results.section(tr("Recent searches", "最近搜索", "最近の検索"))
        for entry, label in recent[:RECENT_PREVIEW]:
            clean = savable_entry(self.site.key, entry)
            actions = []
            if clean and (text or clean != self.current):
                actions.append(ft.IconButton(icon=AppIcon.SAVE_SEARCH, tooltip=save_label(),
                                             on_click=lambda _e, clean=clean: self.edit(clean)))
            self.results.add(entry_title(entry, label), label, AppIcon.HISTORY,
                             lambda _e, entry=entry: self.run(entry, recent=True), actions)
        if len(recent) > RECENT_PREVIEW:
            self.rows.controls.append(ft.TextButton(
                icon=AppIcon.HISTORY, content=tr("See all matches", "查看全部记录", "すべての履歴を表示"),
                on_click=self.manage))
