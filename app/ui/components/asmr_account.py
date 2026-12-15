"""Signing in to ASMR.one: a user name and password, sent only to the site's sign-in."""
from __future__ import annotations

import flet as ft

from ...i18n import tr
from ..icons import AppIcon
from ..services.dialogs import confirm
from ..services.notify import notice
from ..theme import palette_for, text_style
from ..tokens import TYPE, Size, Space


def sign_in_label() -> str:
    return tr("Sign in to ASMR.one", "登录 ASMR.one", "ASMR.one にログイン")


def sign_in_help() -> str:
    return tr("Guests can browse, listen and download. Sign in to see your listening marks, playlists and "
              "recommendations from ASMR.one.",
              "游客即可浏览、收听和下载。登录后可在「订阅」里查看原站的收听标记、歌单和为你推荐。",
              "ゲストでも閲覧、再生、ダウンロードができます。ログインすると ASMR.one の視聴マーク、"
              "プレイリスト、おすすめを見られます。")


def open_login(shell) -> None:
    shell.close_account()
    session, page = shell.asmr_account, shell.page
    if session.signed_in or session.state.busy:
        return
    palette = palette_for(page)
    name = ft.TextField(label=tr("User name", "用户名", "ユーザー名"), autofocus=True, enable_suggestions=False,
                        autocorrect=False)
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
                notice(page, "success", tr("Signed in to ASMR.one", "已登录 ASMR.one", "ASMR.one にログインしました"),
                       shell.state.asmr_name)
                return
            status.value = session.state.error
            status.visible = bool(status.value)
        finally:
            if dialog.open:
                busy(False)

    cancel.on_click = close
    submit.on_click = password.on_submit = login
    dialog = ft.AlertDialog(
        modal=True, scrollable=True, title=ft.Text(sign_in_label(), style=text_style(TYPE.section_title_compact)),
        content=ft.Container(width=Size.DIALOG_MAX_WIDTH, content=ft.Column(tight=True, spacing=Space.SM, controls=[
            ft.Text(tr("Your password is sent only to ASMR.one and never stored; the app keeps the sign-in it returns.",
                       "密码只发送给 ASMR.one，不会保存；应用只保留原站返回的登录凭据。",
                       "パスワードは ASMR.one にだけ送られ、保存されません。アプリはサイトが返すログイン情報だけを保持します。"),
                    style=text_style(TYPE.meta, color=palette.on_surface_variant)),
            name, password, keep, status, progress,
        ])),
        actions=[cancel, submit], on_dismiss=lambda _e: setattr(password, "value", ""))
    page.show_dialog(dialog)


async def sign_out(shell) -> None:
    if await confirm(shell.page, tr("Sign out of ASMR.one?", "退出 ASMR.one？", "ASMR.one からログアウトしますか？"),
                     tr("The app browses ASMR.one as a guest again. Local lists, downloads and your other sign-ins stay.",
                        "应用将重新以游客身份浏览 ASMR.one。本机列表、已有下载和其他站点的登录都会保留。",
                        "ASMR.one はゲストとして閲覧に戻ります。端末のリスト、ダウンロード、他のサイトのログインは保持されます。"),
                     confirm_label=tr("Sign out", "退出登录", "ログアウト")):
        await shell.asmr_account.sign_out()
