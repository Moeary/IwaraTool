"""Shared device-list actions for the video card, detail page and creator list."""
from __future__ import annotations

import flet as ft

from ...core.search.models import SearchVideo
from ...i18n import tr
from ...presentation.media import video_actions as va
from .. import routes
from ..icons import StateIcon
from ..services.notify import notice

CREATORS = "creators"
SAVED = "bookmarks"


def list_title(local, tab: str) -> str:
    if tab == CREATORS:
        return (tr("Local follows", "本机关注", "端末のフォロー") if local.persistent else
                tr("Session follows", "本次关注", "今回のフォロー"))
    return (tr("Local saves", "本机收藏", "端末の保存") if local.persistent else
            tr("Session saves", "本次收藏", "今回の保存"))


def save_label(local, saved: bool) -> str:
    if saved:
        return (tr("Remove from device list", "从本机收藏移除", "端末の保存から削除") if local.persistent else
                tr("Remove from session", "从本次收藏移除", "今回の保存から削除"))
    return (tr("Save locally", "收藏到本机", "端末に保存") if local.persistent else
            tr("Save for this session", "本次会话中收藏", "このセッションに保存"))


async def change(local, item: SearchVideo | str, wanted: bool, *, undo: bool = False) -> None:
    page = local.shell.page
    if not await local.change(item, wanted):
        if local.active and local.state.error:
            notice(page, "warning", local.state.error)
        return
    if undo:
        return
    video = isinstance(item, SearchVideo)
    tab = SAVED if video else CREATORS
    title = list_title(local, tab)
    if not wanted:
        async def restore():
            await change(local, item, True, undo=True)

        notice(page, "success", tr(f"Removed from {title}", f"已从「{title}」移除", f"「{title}」から削除しました"),
               action=tr("Undo", "撤销", "元に戻す"), duration_ms=5500,
               on_action=lambda: page.run_task(restore))
        return

    message = (tr(f"Added to {title}", f"已加入「{title}」", f"「{title}」に追加しました") if local.persistent else
               tr("Kept only for this session", "仅在本次会话中保留", "このセッション中のみ保存されます"))
    offer_view(local, message, creator="" if video else item)


def offer_view(local, message: str, *, creator: str = "") -> None:
    shell, page = local.shell, local.shell.page
    path = routes.route(routes.SUBSCRIPTIONS, CREATORS if creator else SAVED)

    def show():
        if not local.active or shell.state.path == path:
            return
        if creator:
            local.state.selected = creator
        else:
            local.saved.filter("")
        shell.open(path)

    if shell.state.path == path:
        return
    notice(page, "success", message, action=tr("View", "查看", "表示"), on_action=show, duration_ms=4500)


async def menu_action(local, video: SearchVideo, history_id: str) -> va.VideoAction | None:
    if history_id != video.video_id or not local.records.accepts(video) or not await local.prepare():
        return None
    saved = history_id in local.state.index.videos
    return va.VideoAction(va.UNBOOKMARK if saved else va.BOOKMARK, save_label(local, saved),
                          va.GROUP_DOWNLOAD, f"{local.records.site.key}:{history_id}")


async def run_menu_action(local, video: SearchVideo, history_id: str, action: va.VideoAction) -> None:
    # The same Iwara id may have been opened on a different host since the menu was built.
    if (history_id == video.video_id and action.value == f"{local.records.site.key}:{history_id}"
            and local.records.accepts(video)):
        await change(local, video, action.id == va.BOOKMARK)


def playlist_option(local, video: SearchVideo) -> ft.PopupMenuItem | None:
    state = local.state
    if not local.active or not local.records.accepts(video) or state.index is None or state.error:
        return None
    saved = video.video_id in state.index.videos
    return ft.PopupMenuItem(
        content=list_title(local, SAVED), checked=saved, disabled=state.writing,
        on_click=lambda _e: local.shell.page.run_task(change, local, video, not saved))


def detail_buttons(shell, video: SearchVideo, author: str, icon_only: bool):
    local = shell.bookmarks.current
    if not local.active or not local.records.accepts(video):
        return None, None
    state = local.state
    index = state.index
    if state.error:
        return ft.TextButton(key="local-retry", content=tr("Retry", "重试", "再試行"), tooltip=state.error,
                             on_click=lambda _e: shell.page.run_task(local.prepare, True)), None
    if index is None:
        return None, None
    saved = video.video_id in index.videos
    label = tr("Saved", "已收藏", "保存済み") if saved else list_title(local, SAVED)
    props = dict(key="local-save", icon=StateIcon.SAVED.pick(saved), disabled=state.writing, tooltip=save_label(local, saved),
                 on_click=lambda _e: shell.page.run_task(change, local, video, not saved))
    save = ft.IconButton(**props) if icon_only else ft.OutlinedButton(content=label, **props)
    if not author:
        return save, None
    following = author in index.creators
    follow = ft.OutlinedButton(
        content=tr("Following", "已关注", "フォロー中") if following else list_title(local, CREATORS),
        icon=StateIcon.SUBSCRIBE.pick(following), disabled=state.writing,
        tooltip=tr("Unfollow", "取消关注", "フォロー解除") if following else tr(
            "Follow by creator name", "按作者名查看公开作品", "作者名で公開作品を表示"),
        on_click=lambda _e: shell.page.run_task(change, local, author, not following))
    return save, follow
