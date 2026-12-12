"""Common sign-in sheet for the account panel, detail actions, private feeds and settings."""
from __future__ import annotations

import asyncio

import flet as ft

from ...core.hanime1 import ROOT, HanimeError
from ...core.hanime1.account import Account
from ...core.hanime1.social import SAVE
from ...i18n import tr
from .. import routes
from ..icons import AppIcon, StateIcon
from ..platform import hanime_login
from ..services.dialogs import confirm
from ..services.notify import notice
from ..theme import palette_for, text_style
from ..tokens import TYPE, Size, Space


def sign_in_label() -> str:
    return tr("Sign in to Hanime1", "登录 Hanime1", "Hanime1 にログイン")


def sign_in_help() -> str:
    return tr("Sign in to save videos, manage playlists and follow creators.",
              "登录后可收藏视频、管理播放清单，查看关注作者的更新。",
              "ログインすると動画の保存、再生リストの管理、フォロー中の作者の新着確認ができます。")


def transport_help() -> str:
    return tr("To sign in, use the native app, HTTPS or localhost.",
              "请使用客户端、HTTPS 或本机地址登录。", "アプリ、HTTPS または localhost からログインしてください。")


def mine_buttons(shell, *, compact: bool = False) -> list[ft.Control]:
    def go(tab):
        shell.close_account()
        shell.open(routes.route(routes.HOME, "mine", tab))

    if compact:
        return [ft.TextButton(content=tr("Mine", "我的", "マイ"), icon=AppIcon.PLAYLIST,
                              tooltip=tr("Saved & subscriptions", "我的收藏与订阅", "保存と購読"),
                              on_click=lambda _e: go("saves"))]
    return [
        ft.OutlinedButton(content=tr("Saved", "我的收藏", "保存済み"), icon=AppIcon.PLAYLIST,
                          on_click=lambda _e: go("saves")),
        ft.OutlinedButton(content=tr("Following", "订阅动态", "購読の新着"), icon=StateIcon.SUBSCRIBE.rest,
                          on_click=lambda _e: go("updates")),
    ]


def sign_in_actions(shell) -> list[ft.Control]:
    session = shell.hanime_account
    if session.state.error and session.saved_login and session.allowed:
        async def retry(_e):
            await session.restore(retry=True)

        return [
            ft.FilledButton(content=tr("Retry saved login", "重试已保存的登录", "保存済みのログインを再試行"),
                            icon=AppIcon.REFRESH, disabled=session.state.busy, on_click=retry),
            ft.TextButton(content=sign_in_label(), icon=AppIcon.LOGIN, on_click=lambda _e: open_login(shell)),
        ]
    return [ft.FilledButton(content=sign_in_label(), icon=AppIcon.LOGIN,
                            disabled=session.state.busy or not session.allowed, on_click=lambda _e: open_login(shell))]


def feed_link(shell, epoch: int, tab: str) -> dict:
    """A confirmation may outlive the account or the site that triggered it."""
    path = routes.route(routes.HOME, "mine", tab)
    if not shell.state.hanime or shell.state.path == path:
        return {}

    def open_feed():
        session = shell.hanime_account
        if (not shell.state.hanime or epoch != session.state.epoch or not session.signed_in
                or not session.allowed or shell.state.path == path):
            return
        store = shell.hanime_collection
        # A filter from an earlier visit can hide the new video or creator.
        if store.key[:2] == (epoch, tab) and (store.key[2] or store.state.query):
            store.clear()
        shell.open(path)

    label = (tr("View feed", "查看动态", "新着を見る") if tab == "updates"
             else tr("View", "查看", "表示"))
    return {"action": label, "on_action": open_feed}


async def watch_later(shell, epoch: int, video_id: str, wanted: bool) -> None:
    """A quick save or removal from a card. Retain the login that opened the menu, including on Undo."""
    session, page, store = shell.hanime_account, shell.page, shell.hanime_collection
    if not shell.state.hanime or epoch != session.state.epoch or not session.signed_in or not session.allowed:
        return
    try:
        await session.call(epoch, Account.save, video_id, SAVE, wanted)
    except Exception as exc:
        if epoch == session.state.epoch:
            store.stale = True
            notice(page, "warning", str(exc) if isinstance(exc, HanimeError) else tr(
                "Refresh to check your saved videos.", "请刷新核对收藏状态。", "保存状態を更新して確認してください。"))
        elif session.state.error:
            notice(page, "warning", session.state.error)
        return
    path = routes.route(routes.HOME, "mine", "saves")
    if store.key[:2] == (epoch, "saves"):
        store.changed(video_id, removed=not wanted)
        if wanted and shell.state.path == path:
            await store.load()
    if epoch != session.state.epoch or not shell.state.hanime:
        return
    if wanted:
        notice(page, "success", tr("Saved to Watch later", "已收藏到稍后观看", "後で見るに保存しました"),
               **feed_link(shell, epoch, "saves"))
    else:
        notice(page, "success", tr("Removed from Watch later", "已从稍后观看移除", "後で見るから削除しました"),
               action=tr("Undo", "撤销", "元に戻す"), duration_ms=5500,
               on_action=lambda: page.run_task(watch_later, shell, epoch, video_id, True))


def open_login(shell) -> None:
    shell.close_account()
    session, page = shell.hanime_account, shell.page
    if session.signed_in or session.state.busy:
        return
    if not session.allowed:
        notice(page, "warning", transport_help())
        return
    native = hanime_login.supported(shell)
    manual = not native
    palette = palette_for(page)
    task = None
    epoch = session.state.epoch
    helper = ft.Text(tr(
        "Sign in on hanime1.me. Finish verification there, then choose Done. IwaraTool never needs your password.",
        "在 hanime1.me 登录并完成验证，再点「完成登录」。密码只在原站输入。",
        "hanime1.me でログインと認証を済ませて「完了」を押してください。パスワードはサイトだけで入力します。"),
        style=text_style(TYPE.body), visible=native)
    field = ft.TextField(label="hanime1_session", password=True, enable_suggestions=False, autocorrect=False)
    keep = ft.Checkbox(value=False, visible=session.can_remember, label=tr(
        "Stay signed in on this device", "在此设备保持登录", "この端末でログイン状態を保持"))
    advanced = ft.Column(visible=manual, tight=True, spacing=Space.SM, controls=[
        ft.Text(tr("Sign in on hanime1.me in your browser. In your browser’s site storage, copy only the "
                   "hanime1_session cookie value. Treat it as a password.",
                   "先在浏览器登录 hanime1.me，在开发者工具的「存储 → Cookie」中仅复制 hanime1_session 的值。它等同登录凭据，请勿分享。",
                   "ブラウザーで hanime1.me にログインし、開発者ツールのストレージから hanime1_session の値だけを貼り付けてください。共有しないでください。"),
                style=text_style(TYPE.body)),
        ft.TextButton(content=tr("Open Hanime1", "打开原站登录页", "サイトでログイン"), icon=AppIcon.OPEN_IN_NEW,
                      on_click=lambda _e: page.run_task(ft.UrlLauncher().launch_url, ROOT + "/login")),
        field,
    ])
    status = ft.Text(session.state.error, visible=bool(session.state.error), style=text_style(TYPE.meta, color=palette.danger.fg))
    progress = ft.ProgressBar(visible=False)
    submit = ft.FilledButton(icon=AppIcon.LOGIN)
    switch = ft.TextButton(visible=native)
    cancel = ft.TextButton(content=tr("Cancel", "取消", "キャンセル"))

    def labels():
        submit.content = (tr("Sign in", "登录", "ログイン") if manual else
                          tr("Open sign-in window", "打开登录窗口", "ログイン画面を開く"))
        switch.content = (tr("Use sign-in window", "使用登录窗口", "ログイン画面を使う") if manual else
                          tr("Enter session manually", "手动填写会话", "セッションを手動入力"))

    def toggle(_e):
        nonlocal manual
        manual = not manual
        advanced.visible, helper.visible = manual, not manual
        status.visible = False
        field.value = ""
        labels()
        dialog.update()

    def dismiss(_e):
        field.value = ""
        if task and not task.done():
            task.cancel()

    def close(_e=None):
        field.value = ""
        dialog.open = False
        dialog.update()

    def busy(value: bool):
        submit.disabled = field.disabled = switch.disabled = keep.disabled = progress.visible = value
        dialog.update()

    async def login(_e):
        nonlocal task
        if task or not dialog.open or epoch != session.state.epoch:
            return
        task = asyncio.current_task()
        status.visible = False
        value = field.value or ""
        field.value = ""
        busy(True)
        try:
            if not manual:
                value = await hanime_login.open_window()
                if not value:
                    return
            if epoch != session.state.epoch or not dialog.open:
                return
            if await session.sign_in(value, bool(keep.value)):
                close()
                notice(page, "success", tr("Signed in to Hanime1", "已登录 Hanime1", "Hanime1 にログインしました"),
                       shell.state.hanime_name)
                return
            status.value = session.state.error
            status.visible = True
        except Exception:
            status.value = tr("Could not open sign-in. Try manual entry.", "无法打开登录窗口，可改用手动填写会话。",
                              "ログイン画面を開けません。手動入力をお試しください。")
            status.visible = True
        finally:
            task = None
            if dialog.open:
                busy(False)

    labels()
    switch.on_click = toggle
    cancel.on_click = close
    submit.on_click = field.on_submit = login
    dialog = ft.AlertDialog(
        modal=True, scrollable=True, title=ft.Text(sign_in_label(), style=text_style(TYPE.section_title_compact)),
        content=ft.Container(width=Size.DIALOG_MAX_WIDTH, content=ft.Column(
            tight=True, spacing=Space.SM, controls=[
                helper, advanced,
                ft.Text(tr("Your session is sent to this IwaraTool server and held in memory for this tab only.",
                           "会话将发送到当前 IwaraTool 服务器，仅保留在此标签页的服务端内存中。",
                           "セッションはこのサーバーに送られ、このタブのメモリー内だけで保持されます。"),
                        visible=shell.caps.server, style=text_style(TYPE.meta, color=palette.on_surface_variant)),
                keep, switch, status, progress,
            ])),
        actions=[cancel, submit], on_dismiss=dismiss)
    page.show_dialog(dialog)


async def sign_out(shell) -> None:
    if await confirm(shell.page, tr("Sign out of Hanime1?", "退出 Hanime1？", "Hanime1 からログアウトしますか？"),
                     tr("Remove this login from the app. Iwara and your downloads are unaffected.",
                        "将从应用中移除这次登录。Iwara 登录和已有下载会保留。",
                        "アプリからログイン情報を削除します。Iwara とダウンロードには影響しません。"),
                     confirm_label=tr("Sign out", "退出登录", "ログアウト")):
        await shell.hanime_account.sign_out()
