"""Signing in to DLsite Play: on DLsite's own page in a window of the app's, or with the session cookie of a browser.

The app never sees the password. What the terms may mean for the account is said before signing in.
"""
from __future__ import annotations

import asyncio

import flet as ft

from ...core import dlsite
from ...core.dlsite import client
from ...i18n import tr
from .. import routes
from ..icons import AppIcon, NavIcon
from ..platform import site_login
from ..services.dialogs import confirm
from ..services.notify import notice
from ..stores.app_state import subscribe, use_shell
from ..theme import palette_for, text_style
from ..tokens import TYPE, Size, Space


def sign_in_label() -> str:
    return tr("Sign in to DLsite Play", "登录 DLsite Play", "DLsite Play にログイン")


def account_title() -> str:
    return tr("DLsite Play account", "DLsite Play 账号", "DLsite Play アカウント")


def sign_in_help() -> str:
    return tr("Browse, search and listen to the audio works you bought on DLsite. Online listening only: nothing is "
              "downloaded and nothing in your account is changed.",
              "浏览、搜索并在线收听你在 DLsite 买过的音声。只在线收听，不下载文件，也不改动账号里的任何内容。",
              "DLsite で購入した音声作品を閲覧・検索・オンライン再生できます。ダウンロードはせず、アカウントの内容も変更しません。")


def terms_text() -> str:
    return tr("This is not an official DLsite app. DLsite's terms allow using works only in the ways it provides and let "
              "it suspend accounts that break them; they do not say how they treat other players. Decide for yourself.",
              "本应用不是 DLsite 官方应用。DLsite 的规约只允许以其提供的方式使用作品，并可停用违约账号；"
              "规约没有写明如何看待第三方播放器，请自行判断。",
              "本アプリは DLsite の公式アプリではありません。DLsite の規約は、同社が想定する方法での利用のみを認め、"
              "違反したアカウントを停止できるとしています。他社製プレーヤーの扱いは明記されていません。ご自身で判断してください。")


def purchases_text(state) -> str:
    """``41 audio works of 88 purchases`` once they were read."""
    if state.works < 0:
        return ""
    return tr(f"{state.works} audio works of {state.total} purchases", f"已购 {state.total} 件，其中音声 {state.works} 部",
              f"購入 {state.total} 件のうち音声作品 {state.works} 件")


def open_login(shell) -> None:
    shell.close_account()
    session, page = shell.dlsite_account, shell.page
    if session.signed_in or session.state.busy:
        return
    if not session.allowed:
        notice(page, "warning", dlsite.disabled_message())
        return
    native = site_login.supported(shell)
    manual = not native
    palette = palette_for(page)
    quiet = text_style(TYPE.meta, color=palette.on_surface_variant)
    task = None
    epoch = session.state.epoch
    helper = ft.Text(tr(
        "Sign in on DLsite's page with your e-mail or ID and password, then press Done. For Google and other services, "
        "sign in using your browser and choose Import session.",
        "在 DLsite 的页面用邮箱或 ID 和密码登录，然后点「完成登录」。使用 Google 等第三方账号时，请在浏览器登录后选择「导入会话」。",
        "DLsite のページでメールアドレスまたは ID とパスワードを入力し、「完了」を押してください。Google などの場合は"
        "ブラウザーでログインして「セッション取り込み」を選びます。"), style=text_style(TYPE.body), visible=native)
    field = ft.TextField(label=f"{client.COOKIE} / Cookie", password=True, enable_suggestions=False, autocorrect=False)
    keep = ft.Checkbox(value=True, visible=session.can_remember, label=tr(
        "Stay signed in on this device", "在此设备保持登录", "この端末でログインを保持"))
    advanced = ft.Column(visible=manual, tight=True, spacing=Space.SM, controls=[
        ft.Text(tr(f"Sign in to DLsite Play in your browser, then copy the value of the {client.COOKIE} cookie (domain "
                   ".dlsite.com) from its developer tools. Keep it private, just like a password.",
                   f"在浏览器登录 DLsite Play，再从开发者工具复制 {client.COOKIE}（域名 .dlsite.com）的值并粘贴到下方。"
                   "它等同于密码，请勿分享。",
                   f"ブラウザーで DLsite Play にログインし、開発者ツールで {client.COOKIE}（ドメイン .dlsite.com）の値を"
                   "コピーして貼り付けます。パスワードと同様に他人と共有しないでください。"), style=text_style(TYPE.body)),
        ft.Text(tr("A whole Cookie header also works. Only this one cookie is kept.",
                   "也可粘贴整段 Cookie 请求头，仅保留这一项。", "Cookie ヘッダー全体でも構いません。保持するのはこの 1 つだけです。"),
                style=quiet),
        ft.TextButton(content=tr("Open DLsite Play", "打开 DLsite Play", "DLsite Play を開く"), icon=AppIcon.OPEN_IN_NEW,
                      on_click=lambda _e: page.run_task(ft.UrlLauncher().launch_url, dlsite.PLAY + "/login/")),
        field,
    ])
    status = ft.Text(session.state.error, visible=bool(session.state.error),
                     style=text_style(TYPE.meta, color=palette.danger.fg))
    progress = ft.ProgressBar(visible=False)
    submit = ft.FilledButton(icon=AppIcon.LOGIN)
    switch = ft.SegmentedButton(
        selected=["window" if native else "import"], show_selected_icon=False, expand=True,
        style=ft.ButtonStyle(padding=ft.Padding.symmetric(horizontal=Space.XS)),
        segments=[
            ft.Segment(value="window", label=tr("Site login", "原站登录", "サイトでログイン")),
            ft.Segment(value="import", label=tr("Import session", "导入会话", "セッション取り込み")),
        ])
    cancel = ft.TextButton(content=tr("Cancel", "取消", "キャンセル"))

    def labels():
        submit.content = (tr("Verify and sign in", "验证并登录", "確認してログイン") if manual else
                          tr("Open sign-in window", "打开登录窗口", "ログイン画面を開く"))

    def toggle(e):
        nonlocal manual
        target = next(iter(e.control.selected or ()), "")
        if task or target not in ("window", "import") or not native or manual == (target == "import"):
            return
        manual = target == "import"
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
                value = await site_login.open_window("dlsite")
                if not value:
                    return
            if epoch != session.state.epoch or not dialog.open:
                return
            if await session.sign_in(value, bool(keep.value)):
                close()
                notice(page, "success", tr("Signed in to DLsite Play", "已登录 DLsite Play", "DLsite Play にログインしました"))
                return
            status.value = session.state.error
            status.visible = True
        except Exception:
            status.value = tr("Could not open sign-in. Try importing a session.", "无法打开登录窗口，可改用「导入会话」。",
                              "ログイン画面を開けません。手動入力をお試しください。")
            status.visible = True
        finally:
            task = None
            if dialog.open:
                busy(False)

    labels()
    switch.on_change = toggle
    cancel.on_click = close
    submit.on_click = field.on_submit = login
    dialog = ft.AlertDialog(
        modal=True, scrollable=True, title=ft.Text(sign_in_label(), style=text_style(TYPE.section_title_compact)),
        content=ft.Container(width=Size.DIALOG_MAX_WIDTH, content=ft.Column(
            tight=True, spacing=Space.SM, controls=[
                ft.Row(visible=native, controls=[switch]), helper, advanced,
                ft.Text(terms_text(), key="terms", style=quiet), keep, status, progress,
            ])),
        actions=[cancel, submit], on_dismiss=dismiss)
    page.show_dialog(dialog)


async def sign_out(shell) -> None:
    if await confirm(shell.page, tr("Sign out of DLsite Play?", "退出 DLsite Play？", "DLsite Play からログアウトしますか？"),
                     tr("The app forgets this sign-in and tells DLsite nothing: the session itself lasts there until it "
                        "expires (about 60 days). Your listening history on this device stays.",
                        "应用会忘记这次登录，但不会通知 DLsite：那边的会话会保留到过期（约 60 天）。本机的播放历史会保留。",
                        "アプリからログイン情報を削除しますが、DLsite には通知しません。DLsite 側のセッションは期限（約 60 日）まで"
                        "残ります。この端末の再生履歴はそのままです。"),
                     confirm_label=tr("Sign out", "退出登录", "ログアウト")):
        await shell.dlsite_account.sign_out()


@ft.component
def SignInPrompt():
    """The whole page, while no account is signed in: DLsite Play shows nothing to guests."""
    shell = use_shell()
    session = shell.dlsite_account
    subscribe(session.state)
    palette = palette_for(shell.page)
    state = session.state
    controls: list[ft.Control] = [ft.Icon(AppIcon.AUDIO, size=Size.ICON_LG * 1.5, color=palette.primary)]
    if not session.allowed:
        controls += [
            ft.Text(dlsite.disabled_message(), style=text_style(TYPE.body), text_align=ft.TextAlign.CENTER),
            ft.OutlinedButton(content=tr("Open Settings", "打开设置", "設定を開く"), icon=NavIcon.SETTINGS.rest,
                              on_click=lambda _e: shell.open(routes.route(routes.SETTINGS, "dlsite"))),
        ]
    elif state.busy:
        controls += [ft.ProgressRing(),
                     ft.Text(tr("Signing in…", "正在登录…", "ログイン中…"), style=text_style(TYPE.body))]
    else:
        controls.append(ft.Container(width=420, content=ft.Text(sign_in_help(), style=text_style(TYPE.body),
                                                               text_align=ft.TextAlign.CENTER)))
        if state.error:
            controls.append(ft.Text(state.error, style=text_style(TYPE.meta, color=palette.danger.fg),
                                    text_align=ft.TextAlign.CENTER))
        buttons = [ft.FilledButton(content=sign_in_label(), icon=AppIcon.LOGIN, on_click=lambda _e: open_login(shell))]
        if session.saved_login:
            buttons.append(ft.OutlinedButton(content=tr("Try again", "重试", "再試行"), icon=AppIcon.REFRESH,
                                             on_click=lambda _e: shell.page.run_task(session.retry)))
        controls.append(ft.Row(tight=True, wrap=True, spacing=Space.SM, alignment=ft.MainAxisAlignment.CENTER,
                               controls=buttons))
    return ft.Container(expand=True, alignment=ft.Alignment.CENTER, padding=Space.XL, content=ft.Column(
        tight=True, spacing=Space.MD, horizontal_alignment=ft.CrossAxisAlignment.CENTER, controls=controls))
