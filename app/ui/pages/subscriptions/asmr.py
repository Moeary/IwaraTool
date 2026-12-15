"""ASMR.one's signed-in lists beside the device lists: listening marks, playlists, recommendations."""
from __future__ import annotations

from functools import partial

import flet as ft

from ....core import asmr
from ....core.asmr.account import PROGRESS, Account, progress_label
from ....core.rating import api_rating
from ....i18n import tr
from ... import layout, routes
from ...components import bookmarks
from ...components.page_frame import PageFrame
from ...stores.app_state import subscribe, use_shell
from ...stores.asmr_account import TABS
from ...tokens import Space
from ..collection import CollectionVideos, page_actions
from .choices import choice_field, list_tabs


def tab_labels(shell, local) -> dict[str, str]:
    """The device lists, then the account's while one is signed in."""
    labels = {key: bookmarks.list_title(local, key) for key in (bookmarks.CREATORS, bookmarks.SAVED)}
    if shell.asmr_account.signed_in:
        labels["progress"] = tr("Marks", "收听标记", "マーク")
        if not asmr.is_custom():  # a self-hosted Kikoeru has no playlists or recommender
            labels.update({
                "playlists": tr("Playlists", "歌单", "プレイリスト"),
                "recommended": tr("For you", "为你推荐", "おすすめ"),
            })
    return labels


def _empty(tab: str) -> str:
    if tab == "progress":
        return tr("Mark works (want to listen, listening, listened…) to see them here.",
                  "标记过的作品（想听、在听、听过等）会显示在这里。",
                  "マークした作品（聴きたい、聴いている、聴いた…）がここに表示されます。")
    if tab == "playlists":
        return tr("This playlist is empty.", "这个歌单还没有作品。", "このプレイリストは空です。")
    return tr("No recommendations yet. Listen to and rate a few works first.", "暂时没有推荐，多听几部作品、打打分后再来看看。",
              "まだおすすめはありません。いくつか作品を聴いて評価してみてください。")


@ft.component
def AsmrAccountLists(tab: str, epoch: int):
    shell = use_shell()
    session, local = shell.asmr_account, shell.bookmarks.current
    subscribe(session.state)
    subscribe(local.state)
    tab = tab if tab in TABS and (tab == "progress" or not asmr.is_custom()) else "progress"
    store = session.feeds[tab]
    subscribe(store.state)
    prefix = (epoch, tab)
    selection, select = ft.use_state(store.key[2] if store.key[:2] == prefix else "")
    rating = shell.state.rating
    key = (*prefix, selection, rating)

    def load():
        if session.signed_in and session.state.epoch == epoch:
            shell.page.run_task(store.visit, key, partial(session.call, epoch, _feed, tab, selection, api_rating(rating)))

    ft.use_effect(load, [epoch, tab, selection, rating])
    controls: list[ft.Control] = []
    if tab == "progress":
        choices = [("", progress_label(""))] + [(value, progress_label(value)) for value in PROGRESS]
        controls.append(ft.Row(scroll=ft.ScrollMode.AUTO, spacing=Space.SM, controls=[
            ft.Chip(label=label, selected=value == selection, show_checkmark=False,
                    on_select=lambda _e, value=value: select(value)) for value, label in choices]))
    if tab == "playlists" and store.playlists:
        target = selection if selection in dict(store.playlists) else store.playlists[0][0]
        controls.append(choice_field(store.playlists, target, select, tr("Playlist", "歌单", "プレイリスト")))
    controls.append(CollectionVideos(store, "subscription", _empty(tab)) if store.key == key else
                    ft.Container(expand=True, alignment=ft.Alignment.CENTER, content=ft.ProgressRing()))
    title = routes.label(routes.SUBSCRIPTIONS)
    if shell.state.layout.content_width < 460:
        title = routes.short_label(routes.SUBSCRIPTIONS)
    return PageFrame(title=title, actions=page_actions(shell, store), below=list_tabs(shell, tab, tab_labels(shell, local)),
                     body=ft.Column(expand=True, spacing=Space.MD, controls=controls), max_width=layout.MAX_WIDTH_GRID)


def _feed(account: Account, tab: str, selection: str, rating: str, page: int):
    return account.feed(tab, selection, page, rating)
