"""Signing in to a Jellyfin or Emby server: a user name and password, sent only to that server."""
from __future__ import annotations

import flet as ft

from ...core import mediaserver
from ...i18n import tr
from ..icons import AppIcon
from ..services.dialogs import confirm
from ..services.notify import notice
from ..theme import palette_for, text_style
from ..tokens import TYPE, Size, Space


def sign_in_label(kind: str) -> str:
    name = mediaserver.label(kind)
    return tr(f"Sign in to {name}", f"登录 {name}", f"{name} にログイン")


def setup_text(kind: str) -> str:
    name = mediaserver.label(kind)
    return tr(f"Enter your {name} server's address in Settings → Manage sites → {name}, then sign in.",
              f"请先在「设置 → 管理站点 → {name}」中填写服务器地址并登录。",
              f"設定の「サイトの管理 → {name}」でサーバーのアドレスを入力してログインしてください。")


def open_login(shell, kind: str) -> None:
    shell.close_account()
    session, page = shell.media_accounts[kind], shell.page
    if session.state.busy:
        return
    if not session.allowed:
        notice(page, "warning", setup_text(kind))
        return
    name_label = mediaserver.label(kind)
    palette = palette_for(page)
    name = ft.TextField(label=tr("User name", "用户名", "ユーザー名"), autofocus=True, enable_suggestions=False,
                        autocorrect=False, value=session.state.name)
    password = ft.TextField(label=tr("Password", "密码", "パスワード"), password=True, can_reveal_password=True,
                            enable_suggestions=False, autocorrect=False)
    keep = ft.Checkbox(value=True, visible=session.can_remember, label=tr(
        "Stay signed in on this device", "在此设备保持登录", "この端末でログインを保持"))
    status = ft.Text("", visible=False, style=text_style(TYPE.meta, color=palette.danger.fg))
    progress = ft.ProgressBar(visible=False)
    submit = ft.FilledButton(content=tr("Sign in", "登录", "ログイン"), icon=AppIcon.LOGIN)
    cancel = ft.TextButton(content=tr("Cancel", "取消", "キャンセル"))

    def close(_e=None):
        password.value = ""
        dialog.open = False
        dialog.update()

    def busy(value: bool):
        submit.disabled = name.disabled = password.disabled = keep.disabled = progress.visible = value
        dialog.update()

    async def login(_e):
        if submit.disabled or not dialog.open:
            return
        secret, password.value = password.value or "", ""
        status.visible = False
        busy(True)
        try:
            if await session.sign_in(name.value or "", secret, bool(keep.value)):
                close()
                notice(page, "success", tr(f"Signed in to {name_label}", f"已登录 {name_label}",
                                           f"{name_label} にログインしました"), session.state.name)
                return
            status.value = session.state.error
            status.visible = bool(status.value)
        finally:
            if dialog.open:
                busy(False)

    cancel.on_click = close
    submit.on_click = password.on_submit = login
    server = mediaserver.server(kind)
    dialog = ft.AlertDialog(
        modal=True, scrollable=True,
        title=ft.Text(sign_in_label(kind), style=text_style(TYPE.section_title_compact)),
        content=ft.Container(width=Size.DIALOG_MAX_WIDTH, content=ft.Column(tight=True, spacing=Space.SM, controls=[
            ft.Text(server, style=text_style(TYPE.meta, color=palette.on_surface_variant), selectable=True),
            ft.Text(tr(f"Your password is sent only to this {name_label} server and never stored; the app keeps "
                       "the sign-in it returns.",
                       f"密码只发送给这台 {name_label} 服务器，不会保存；应用只保留它返回的登录凭据。",
                       f"パスワードはこの {name_label} サーバーにだけ送られ、保存されません。"
                       "アプリは返されるログイン情報だけを保持します。"),
                    style=text_style(TYPE.meta, color=palette.on_surface_variant)),
            *([ft.Text(tr("Over plain http the password crosses the network unencrypted; use https outside your "
                          "home network.",
                          "使用 http 时密码以明文经过网络；在家庭网络之外请使用 https。",
                          "http では暗号化されずに送られます。家庭内ネットワークの外では https を使ってください。"),
                       style=text_style(TYPE.meta, color=palette.warning.fg))] if server.startswith("http://") else []),
            name, password, keep, status, progress,
        ])),
        actions=[cancel, submit], on_dismiss=lambda _e: setattr(password, "value", ""))
    page.show_dialog(dialog)


async def sign_out(shell, kind: str) -> None:
    name = mediaserver.label(kind)
    if await confirm(shell.page, tr(f"Sign out of {name}?", f"退出 {name}？", f"{name} からログアウトしますか？"),
                     tr("The session ends on the server too. Your other sign-ins stay.",
                        "服务器上的这次会话也会结束。其他站点的登录不受影响。",
                        "サーバー側のセッションも終了します。他のサイトのログインはそのままです。"),
                     confirm_label=tr("Sign out", "退出登录", "ログアウト")):
        await shell.media_accounts[kind].sign_out()
