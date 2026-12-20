"""Subscriptions on a Jellyfin or Emby server: the account's favorites, its playlists and what it
played last, each in the shared cover grid."""
from __future__ import annotations

import flet as ft

from ....core.mediaserver import browse
from ....i18n import tr
from ... import layout, routes
from ...components.cover_size import CoverSizeSlider
from ...components.media_items import ItemGrid, SignInPrompt
from ...components.page_frame import PageFrame
from ...stores.app_state import subscribe, use_shell
from ...stores.media_browse import ItemList
from ...tokens import Space
from .choices import choice_field, list_tabs

FAVORITES, PLAYLISTS, HISTORY = "favorites", "playlists", "history"
TABS = (FAVORITES, PLAYLISTS, HISTORY)


def tab_labels() -> dict[str, str]:
    return {
        FAVORITES: tr("Favorites", "收藏", "お気に入り"),
        PLAYLISTS: tr("Playlists", "播放列表", "プレイリスト"),
        HISTORY: tr("Recently played", "最近播放", "最近の再生"),
    }


def _empty(tab: str) -> str:
    return {
        FAVORITES: tr("Items marked as favorites on the server show here.", "在服务器上收藏的条目会显示在这里。",
                      "サーバーでお気に入りにした項目がここに表示されます。"),
        PLAYLISTS: tr("This playlist is empty.", "这个播放列表是空的。", "このプレイリストは空です。"),
        HISTORY: tr("Nothing played yet.", "还没有播放记录。", "再生履歴はまだありません。"),
    }.get(tab, "")


@ft.component
def MediaLists(tab: str):
    shell = use_shell()
    kind = shell.state.media_server
    session = shell.media_accounts[kind]
    subscribe(session.state)
    tab = tab if tab in TABS else FAVORITES
    items, _ = ft.use_state(lambda: ItemList(shell, kind))
    playlists, set_playlists = ft.use_state(None)  # ((key, name), …) once read
    selection, select = ft.use_state("")
    epoch = session.state.epoch

    async def load_playlists() -> None:
        try:
            found = await session.call(browse.items, kind, browse.Query(recursive=True, types=("Playlist",)), 0, 200)
        except Exception:
            set_playlists(())
            return
        set_playlists(tuple((item.id, item.name) for item in found.items))

    def start() -> None:
        if not session.signed_in:
            shell.page.run_task(session.restore)
            return
        if tab == PLAYLISTS:
            if playlists is None:
                shell.page.run_task(load_playlists)
                return
            target = selection if selection in dict(playlists) else (playlists[0][0] if playlists else "")
            if not target:
                return
            query = browse.Query(parent_id=target, sort="")
            shell.page.run_task(items.load, lambda start, limit: browse.items(kind, query, start, limit))
        elif tab == HISTORY:
            shell.page.run_task(items.load, lambda start, limit: browse.recently_played(kind, start, limit))
        else:
            shell.page.run_task(items.load, lambda start, limit: browse.favorites(kind, start, limit))

    ft.use_effect(start, [tab, epoch, selection, playlists is None])
    title = routes.label(routes.SUBSCRIPTIONS)
    if shell.state.layout.content_width < 460:
        title = routes.short_label(routes.SUBSCRIPTIONS)
    tabs = list_tabs(shell, tab, tab_labels())
    if not session.signed_in:
        return PageFrame(title=title, below=tabs, body=SignInPrompt(kind))
    controls: list[ft.Control] = []
    if tab == PLAYLISTS:
        if playlists is None:
            controls.append(ft.Container(expand=True, alignment=ft.Alignment.CENTER, content=ft.ProgressRing()))
        elif not playlists:
            controls.append(ft.Container(expand=True, alignment=ft.Alignment.CENTER, content=ft.Text(
                tr("No playlists on this account.", "此账号没有播放列表。", "このアカウントにはプレイリストがありません。"))))
        else:
            target = selection if selection in dict(playlists) else playlists[0][0]
            controls.append(choice_field(playlists, target, select, tr("Playlist", "播放列表", "プレイリスト")))
    if tab != PLAYLISTS or playlists:
        controls.append(ft.Container(expand=True, content=ItemGrid(items, empty=_empty(tab),
                                                                   scroll_key=f"{kind}:subs:{tab}:{selection}")))
    return PageFrame(title=title, actions=[CoverSizeSlider()], below=tabs,
                     body=ft.Column(expand=True, spacing=Space.MD, controls=controls), max_width=layout.MAX_WIDTH_GRID)
