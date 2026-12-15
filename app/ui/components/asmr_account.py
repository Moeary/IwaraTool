"""Signing in to ASMR.one (or the self-hosted Kikoeru server in use): a user name and password,
sent only to that server's sign-in."""
from __future__ import annotations

import flet as ft

from ...core.asmr import is_custom, site_name
from ...i18n import tr
from ..icons import AppIcon
from ..services.dialogs import confirm
from ..services.notify import notice
from ..theme import palette_for, text_style
from ..tokens import TYPE, Size, Space


def sign_in_label() -> str:
    name = site_name()
    return tr(f"Sign in to {name}", f"登录 {name}", f"{name} にログイン")


def account_title() -> str:
    name = site_name()
    return tr(f"{name} account", f"{name} 账号", f"{name} アカウント")


def sign_in_help() -> str:
    if site_name() != "ASMR.one":
        return tr("Only needed when your server asks for it. Signed in, your listening marks show under Subscriptions.",
                  "仅在服务器要求登录时需要。登录后可在「订阅」里查看收听标记。",
                  "サーバーがログインを求める場合のみ必要です。ログインすると「購読」で視聴マークを見られます。")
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
    if not session.allowed:
        from .hanime_account import transport_help

        notice(page, "warning", transport_help())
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
                server = site_name()
                notice(page, "success", tr(f"Signed in to {server}", f"已登录 {server}", f"{server} にログインしました"),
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
            ft.Text(tr(f"Your password is sent only to {site_name()} and never stored; the app keeps the sign-in it returns.",
                       f"密码只发送给 {site_name()}，不会保存；应用只保留它返回的登录凭据。",
                       f"パスワードは {site_name()} にだけ送られ、保存されません。アプリは返されるログイン情報だけを保持します。"),
                    style=text_style(TYPE.meta, color=palette.on_surface_variant)),
            name, password, keep, status, progress,
        ])),
        actions=[cancel, submit], on_dismiss=lambda _e: setattr(password, "value", ""))
    page.show_dialog(dialog)


async def sign_out(shell) -> None:
    name = site_name()
    if is_custom():  # the server's sign-in is per window; another window's goes on serving its lists
        detail = tr("This window signs out of the Kikoeru server. If another window is still signed in to it, "
                    "the server's lists and files go on with that sign-in. Local lists, downloads and your other "
                    "sign-ins stay.",
                    "此窗口将退出 Kikoeru 服务器的登录。如果另一个窗口仍登录着这台服务器，服务器的列表和文件会继续使用那个登录。"
                    "本机列表、已有下载和其他站点的登录都会保留。",
                    "このウィンドウは Kikoeru サーバーからログアウトします。別のウィンドウがまだログインしている場合、"
                    "サーバーのリストとファイルはそのログインで続きます。端末のリスト、ダウンロード、他のサイトのログインは保持されます。")
    else:
        detail = tr(f"The app browses {name} as a guest again. Local lists, downloads and your other sign-ins stay.",
                    f"应用将重新以游客身份浏览 {name}。本机列表、已有下载和其他站点的登录都会保留。",
                    f"{name} はゲストとして閲覧に戻ります。端末のリスト、ダウンロード、他のサイトのログインは保持されます。")
    if await confirm(shell.page, tr(f"Sign out of {name}?", f"退出 {name}？", f"{name} からログアウトしますか？"),
                     detail,
                     confirm_label=tr("Sign out", "退出登录", "ログアウト")):
        await shell.asmr_account.sign_out()
