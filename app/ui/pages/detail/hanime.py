"""Hanime1 uses one follow for both the creator and their subscription feed."""
from __future__ import annotations

from dataclasses import dataclass

import flet as ft

from ....core.hanime1 import HanimeError
from ....core.hanime1.account import Account
from ....core.hanime1.social import SAVE, Actions, SaveOption, SignInRequired
from ....i18n import tr
from ...components.hanime_account import feed_link, open_login
from ...icons import AppIcon, StateIcon
from ...services.dialogs import confirm, prompt_text
from ...services.notify import notice
from ...stores.app_state import subscribe, use_shell
from ...theme import palette_for, text_style
from ...tokens import TYPE, Radius, Size, Space


@ft.observable
@dataclass
class _Status:
    actions: Actions | None = None
    busy: bool = False
    error: str = ""


def _name(option: SaveOption) -> str:
    return tr("Watch later", "稍后观看", "後で見る") if option.key == SAVE else option.title


def _save_menu(actions: Actions, choose, create, *, icon_only: bool = False) -> ft.Control:
    saved = any(o.selected for o in actions.options)
    title = tr("Saved", "已收藏", "保存済み") if saved else tr("Save", "收藏", "保存")
    items = []
    for option in actions.options:
        name = _name(option)
        if option.private:
            name += tr(" · Private", " · 私人", " · 非公開")
        items.append(ft.PopupMenuItem(
            content=ft.Text(name, max_lines=2, overflow=ft.TextOverflow.ELLIPSIS), checked=option.selected,
            on_click=lambda _e, o=option: choose(o),
        ))
    items.append(ft.PopupMenuItem(icon=AppIcon.ADD, content=tr("New playlist", "新建播放清单", "新しい再生リスト"),
                                  on_click=create))
    if icon_only:
        return ft.PopupMenuButton(icon=StateIcon.SAVED.pick(saved), tooltip=title, items=items)
    return ft.PopupMenuButton(
        tooltip=tr("Save to a playlist or remove", "收藏到清单或移除", "再生リストに保存または削除"),
        items=items, padding=0, content=ft.Container(
            padding=ft.Padding.symmetric(vertical=Space.SM, horizontal=Space.SM),
            content=ft.Row(tight=True, spacing=Space.XS, controls=[
                ft.Icon(StateIcon.SAVED.pick(saved), size=Size.ICON), ft.Text(title, style=text_style(TYPE.label)),
                ft.Icon(StateIcon.EXPAND.rest, size=Size.ICON_SM),
            ])))


@ft.component
def HanimeActions(video_id: str, author: str, find, primary: list[ft.Control], links: list[ft.Control]):
    shell = use_shell()
    page, session = shell.page, shell.hanime_account
    subscribe(session.state)
    epoch = session.state.epoch
    status, _ = ft.use_state(lambda: _Status())
    palette = palette_for(page)
    collection = shell.hanime_collection

    async def perform(function, *args, message: str = ""):
        if status.busy or epoch != session.state.epoch:
            return
        status.busy = True
        status.error = ""
        try:
            actions = await session.call(epoch, function, video_id, *args)
            status.actions = actions
            if message:
                # Playlist public URLs and save checkbox IDs differ. Only Watch Later
                # can be edited in the grid without fetching its contents again.
                tab = collection.key[1] if len(collection.key) > 1 else ""
                if tab == "saves" and function == Account.save and args[0] == SAVE:
                    collection.changed(video_id, removed=not args[1])
                elif tab == "updates" and function == Account.follow:
                    if not args[1] and collection.key[2:] == (author,):
                        collection.clear()  # return to all creators after unfollowing the selected one
                    else:
                        collection.stale = True
                elif tab == "playlists" and function in (Account.save, Account.create_playlist):
                    collection.stale = True
                link = {}
                if function == Account.follow and args[1]:
                    link = feed_link(shell, epoch, "updates")
                elif function == Account.save and args == (SAVE, True):
                    link = feed_link(shell, epoch, "saves")
                notice(page, "success", message, duration_ms=5000 if link else 2200, **link)
        except SignInRequired:
            if session.state.error:
                notice(page, "warning", session.state.error)
        except Exception as exc:
            if epoch == session.state.epoch:
                status.error = str(exc) if isinstance(exc, HanimeError) else tr(
                    "Check the connection and refresh.", "请检查网络后刷新。", "接続を確認して更新してください。")
                if message:
                    collection.stale = True
        finally:
            status.busy = False

    async def load():
        status.actions = None
        status.error = ""
        if session.signed_in and session.allowed:
            await perform(Account.actions)

    ft.use_effect(load, [video_id, epoch])

    async def follow(_e):
        actions = status.actions
        if not actions or not actions.artist:
            return
        if actions.following and not await confirm(
            page, tr("Unfollow?", "取消关注？", "フォローを解除しますか？"),
            tr(f"Stop seeing updates from {author} on Hanime1?", f"将不再收到 {author} 在 Hanime1 的订阅动态。",
               f"Hanime1 で {author} の新着を購読しなくなります。"),
            confirm_label=tr("Unfollow", "取消关注", "解除"),
        ):
            return
        label = tr("Unfollowed", "已取消关注", "フォローを解除しました") if actions.following else tr(
            "Following this creator", "已关注并订阅", "フォローしました")
        await perform(Account.follow, actions.artist, not actions.following, message=label)

    def choose(option):
        name = _name(option)
        message = tr(f"Removed from {name}", f"已从「{name}」移除", f"{name} から削除しました") if option.selected else tr(
            f"Saved to {name}", f"已收藏到「{name}」", f"{name} に保存しました")
        page.run_task(perform, Account.save, option.key, not option.selected, message=message)

    async def create(_e):
        name = await prompt_text(
            page, tr("New Hanime1 playlist", "新建 Hanime1 播放清单", "新しい Hanime1 再生リスト"),
            tr("Name · the site may make this public", "清单名称 · 原站可能公开此清单", "名前 · サイトで公開される場合があります"),
            confirm_label=tr("Create and save", "新建并收藏", "作成して保存"))
        if name and name.strip():
            await perform(Account.create_playlist, name.strip(), message=tr(
                "Playlist created and video saved", "已新建清单并收藏视频", "リストを作成し動画を保存しました"))

    actions = status.actions
    icon_only = shell.state.layout.content_width < 404 and len(primary) > 1
    follow_label = tr("Follow & subscribe", "关注并订阅", "フォローして購読")
    save = creator_action = None
    if session.state.busy or (status.busy and not actions):
        save = ft.ProgressRing(width=Size.ICON, height=Size.ICON, stroke_width=2)
    elif not session.signed_in:
        label = tr("Save", "收藏", "保存")
        button = dict(icon=StateIcon.SAVED.rest, on_click=lambda _e: open_login(shell))
        save = ft.IconButton(tooltip=label, **button) if icon_only else ft.OutlinedButton(content=label, **button)
        if author:
            creator_action = ft.OutlinedButton(content=follow_label, icon=StateIcon.SUBSCRIBE.rest,
                                               on_click=lambda _e: open_login(shell))
    elif actions and not status.error:
        if actions.options:
            save = _save_menu(actions, choose, create, icon_only=icon_only)
            save.disabled = status.busy
        if actions.artist and author:
            creator_action = ft.OutlinedButton(
                content=tr("Following", "已关注", "フォロー中") if actions.following else follow_label,
                icon=StateIcon.SUBSCRIBE.pick(actions.following), on_click=follow, disabled=status.busy,
                tooltip=tr("Unfollow", "取消关注", "フォロー解除") if actions.following else None)

    toolbar = ft.Row(wrap=True, spacing=Space.SM, run_spacing=Space.SM,
                     controls=[*primary, *([save] if save else []), *links])
    blocks = [toolbar]
    if author:
        creator = ft.Container(
            expand=True, ink=True, on_click=find, border_radius=Radius.CONTROL,
            tooltip=tr("Find more from this creator", "搜索该作者的其他作品", "この作者の他の作品を検索"),
            padding=ft.Padding.symmetric(vertical=Space.SM),
            content=ft.Row(spacing=Space.SM, controls=[
                ft.Icon(AppIcon.AUTHOR, size=Size.ICON, color=palette.primary),
                ft.Text(author, expand=True, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS,
                        style=text_style(TYPE.label, color=palette.primary)),
            ]))
        blocks.append(ft.Container(
            border_radius=Radius.CARD, bgcolor=palette.card,
            padding=ft.Padding.symmetric(horizontal=Space.MD, vertical=Space.SM),
            content=ft.Row(spacing=Space.SM, controls=[creator, *([creator_action] if creator_action else [])])))
    if status.error and session.signed_in:
        blocks.append(ft.Row(controls=[
            ft.Text(status.error, expand=True, style=text_style(TYPE.meta, color=palette.danger.fg)),
            ft.OutlinedButton(content=tr("Refresh", "刷新", "更新"), icon=AppIcon.REFRESH,
                              on_click=lambda _e: page.run_task(load))]))
    return ft.Column(spacing=Space.MD, controls=blocks)
