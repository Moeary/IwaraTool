"""Provider sign-in and common proxy settings."""
from __future__ import annotations

import asyncio

import flet as ft

from ....config import app_config
from ....core import account, asmr
from ....i18n import tr
from ....presentation.settings import values as sv
from ....presentation.settings.texts import stext
from ...components import asmr_account, hanime_account
from ...icons import AppIcon
from ...services.notify import notice
from ...stores.app_state import subscribe, use_shell
from ...theme import text_style
from ...tokens import TYPE, Space
from .common import is_compact, kept_text, use_kept_sign_in
from .rows import buttons, card, hint, number_field, row, switch_row, text_field, use_refresh


@ft.component
def AsmrAccountCard():
    shell = use_shell()
    page, session = shell.page, shell.asmr_account
    subscribe(session.state)
    use_kept_sign_in(shell, session)
    auto_mark, set_auto_mark = ft.use_state(bool(app_config.asmr_auto_mark))

    def toggle_auto_mark(value: bool) -> None:
        app_config.asmr_auto_mark = value
        set_auto_mark(value)

    rows = []
    if session.signed_in:
        rows += [
            ft.Text(shell.state.asmr_name, style=text_style(TYPE.body), max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
            hint(page, tr("Stays signed in on this device", "已在此设备保持登录", "この端末でログインを保持")
                 if session.state.remembered else tr("This session only", "仅本次登录", "今回のみログイン")),
            switch_row(page, tr("Mark works as Listening when played", "播放时标记为「在听」", "再生したら「聴いている」にする"),
                       auto_mark, toggle_auto_mark,
                       help=tr("Only works with no mark yet.", "仅限还没有标记的作品。", "まだマークしていない作品のみ。")),
            buttons(ft.TextButton(content=stext("logout"), icon=AppIcon.LOGOUT,
                                  on_click=lambda _e: page.run_task(asmr_account.sign_out, shell))),
        ]
    elif session.state.busy:
        rows.append(ft.ProgressBar())
    elif asmr.enabled() and not session.allowed:
        rows.append(hint(page, hanime_account.transport_help()))
    else:
        rows += [hint(page, session.state.error, danger=True) if session.state.error else None,
                 hint(page, asmr_account.sign_in_help()),
                 buttons(ft.FilledButton(content=asmr_account.sign_in_label(), icon=AppIcon.LOGIN,
                                         disabled=not session.allowed,
                                         on_click=lambda _e: asmr_account.open_login(shell)),
                         ft.OutlinedButton(content=tr("Try again", "重试", "再試行"), icon=AppIcon.REFRESH,
                                           on_click=lambda _e: page.run_task(session.retry))
                         if session.state.error and session.saved_login else None)]
    return card(page, asmr_account.account_title(), rows)


@ft.component
def HanimeAccountCard():
    shell = use_shell()
    page, session = shell.page, shell.hanime_account
    subscribe(session.state)
    rows = []
    if session.signed_in:
        rows += [
            ft.Text(shell.state.hanime_name, style=text_style(TYPE.body), max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
            hint(page, tr("Session saved on this device", "登录会话已保存在此设备", "この端末にセッションを保存済み")
                 if session.state.remembered else tr("This session only", "仅本次登录", "今回のみログイン")),
        ]
    elif session.state.busy:
        rows.append(ft.ProgressBar())
    elif session.saved_login and not session.state.error:
        rows.append(hint(page, kept_text("Hanime1")))  # taken up while the site is on screen only
    elif shell.state.rating == "general":
        rows.append(hint(page, tr("The content rating is SFW: open Hanime1 from the site menu, then sign in.",
                                  "当前分级为 SFW：请先从站点菜单打开 Hanime1，再登录。",
                                  "コンテンツ区分が SFW です。サイトメニューから Hanime1 を開いてからログインしてください。")))
    elif not session.allowed:
        rows.append(hint(page, hanime_account.transport_help()))
    else:
        rows += [hint(page, session.state.error, danger=True) if session.state.error else None,
                 hint(page, hanime_account.sign_in_help()), buttons(*hanime_account.sign_in_actions(shell))]
    if not session.state.busy and (session.signed_in or session.saved_login or session.state.cleanup_pending):
        text = stext("logout") if session.signed_in else tr(
            "Forget saved login", "移除已保存的登录", "保存したログイン情報を削除")
        rows.append(buttons(ft.TextButton(content=text, icon=AppIcon.LOGOUT,
                                          on_click=lambda _e: page.run_task(hanime_account.sign_out, shell))))
    return card(page, tr("Hanime1 account", "Hanime1 账号", "Hanime1 アカウント"), rows)


def _token_fields(page, token: str, set_token, busy: bool, login) -> list[ft.Control]:
    """In place of the name and password, when only a browser gets through the site's sign-in."""
    return [
        hint(page, tr("When signing in does not get through here but does in your browser: sign in at www.iwara.tv there, "
                      "open the developer tools (F12) → Application (Storage in Firefox) → Local storage, and copy the "
                      "value of token. It is as good as your password: share it with nobody. Once it expires, paste a "
                      "new one. A password saved here is removed.",
                      "适合这里登录不上、浏览器里却能登录的情况：在浏览器登录 www.iwara.tv，打开开发者工具（F12）→"
                      "「应用」（Firefox 为「存储」）→「本地存储」，复制 token 的值。它等同于密码，请勿分享。过期后需重新粘贴。"
                      "此前保存在这里的密码会被移除。",
                      "ここではログインできず、ブラウザーではできる場合に使います。ブラウザーで www.iwara.tv にログインし、"
                      "開発者ツール（F12）→「アプリケーション」（Firefox は「ストレージ」）→「ローカルストレージ」で token の値を"
                      "コピーします。パスワードと同じなので他人と共有しないでください。期限が切れたら貼り付け直します。"
                      "ここに保存済みのパスワードは削除されます。")),
        ft.TextField(label="Token", value=token, dense=True, password=True, autocorrect=False, enable_suggestions=False,
                     disabled=busy, on_change=lambda e: set_token(e.control.value or ""),
                     on_submit=lambda _e: page.run_task(login)),
    ]


@ft.component
def IwaraAccountCard():
    shell = use_shell()
    page = shell.page
    _tick, refresh = use_refresh()
    credential, set_credential = ft.use_state(str(app_config.username or ""))
    password, set_password = ft.use_state(str(app_config.password or ""))
    busy, set_busy = ft.use_state(False)
    status, set_status = ft.use_state("")
    by_token, set_by_token = ft.use_state(False)
    token, set_token = ft.use_state("")  # never saved from here: it goes to the login alone
    logged_in = shell.state.logged_in

    def toggle(value: bool) -> None:
        sv.set_auth_enabled(value, shell.manager)
        if not value:
            set_status("")
        refresh()

    def switch(value: bool) -> None:
        set_by_token(value)
        set_token("")
        set_status("")

    async def login() -> None:
        name, secret = credential.strip(), password
        if by_token:
            missing = "" if token.strip() else tr("Paste the token first.", "请先粘贴 Token。", "先に Token を貼り付けてください。")
        else:
            missing = "" if name and secret else stext("please_enter_username_email_and_password")
        if missing:
            notice(page, "warning", stext("notice"), missing)
            return
        if not app_config.api_proxy_enabled:
            notice(page, "warning", stext("api_proxy_is_off"), stext("if_tun_system_proxy_is_not"))
        set_busy(True)
        set_status(stext("signing_in"))
        try:
            ok, message = await (asyncio.to_thread(account.login_with_token, shell.manager, token) if by_token
                                 else asyncio.to_thread(account.login, shell.manager, name, secret))
        except Exception as exc:  # the network can fail in many ways
            ok, message = False, str(exc)
        set_busy(False)
        if ok:
            if by_token:  # the password that was saved is gone
                set_credential(str(app_config.username or ""))
                set_password("")
            switch(False)
            notice(page, "success", stext("login_successful"), stext("signed_in_2"))
        else:
            set_status(sv.login_failed_text(message))
            notice(page, "error", stext("login_failed"), message or stext("please_check_username_and_password"))

    async def logout() -> None:
        await asyncio.to_thread(account.logout, shell.manager)
        notice(page, "info", stext("logged_out"))

    rows: list[ft.Control | None] = [
        switch_row(page, stext("account_login"), app_config.auth_enabled, toggle, help=stext("private_videos_require_login")),
    ]
    if app_config.auth_enabled:
        if logged_in:
            rows.append(ft.Row(spacing=Space.MD, vertical_alignment=ft.CrossAxisAlignment.CENTER, controls=[
                ft.Text(" · ".join(filter(None, (stext("signed_in"), app_config.username))), style=text_style(TYPE.body), expand=True),
                ft.OutlinedButton(content=stext("logout"), icon=AppIcon.LOGOUT, on_click=lambda _e: page.run_task(logout)),
            ]))
        else:
            rows += _token_fields(page, token, set_token, busy, login) if by_token else [
                ft.TextField(label=stext("username"), value=credential, dense=True, disabled=busy,
                             on_change=lambda e: set_credential(e.control.value or "")),
                ft.TextField(label=stext("password"), value=password, dense=True, password=True, can_reveal_password=True,
                             disabled=busy, on_change=lambda e: set_password(e.control.value or ""),
                             on_submit=lambda _e: page.run_task(login)),
            ]
            rows += [
                hint(page, status, danger=status.startswith("✗")) if status else None,
                buttons(ft.FilledButton(content=stext("login"), icon=AppIcon.LOGIN, disabled=busy,
                                        on_click=lambda _e: page.run_task(login)),
                        ft.TextButton(content=tr("Use a password", "用密码登录", "パスワードでログイン") if by_token else
                                      tr("Use a token", "用 Token 登录", "Token でログイン"), icon=AppIcon.KEY,
                                      disabled=busy, on_click=lambda _e: switch(not by_token))),
            ]
    return card(page, tr("Iwara account", "Iwara 账号", "Iwara アカウント"), rows)


@ft.component
def ProxyCard():
    shell = use_shell()
    page = shell.page
    api_on, set_api_on = ft.use_state(bool(app_config.api_proxy_enabled))
    api_url, set_api_url = ft.use_state(str(app_config.api_proxy_url or ""))
    dl_on, set_dl_on = ft.use_state(bool(app_config.download_proxy_enabled))
    dl_url, set_dl_url = ft.use_state(str(app_config.download_proxy_url or ""))
    saved = (bool(app_config.api_proxy_enabled), str(app_config.api_proxy_url or ""),
             bool(app_config.download_proxy_enabled), str(app_config.download_proxy_url or ""))
    dirty = (api_on, api_url, dl_on, dl_url) != saved

    def apply(_e=None) -> None:
        done, title, content = sv.apply_proxies(shell.manager, api_enabled=api_on, api_url=api_url,
                                                download_enabled=dl_on, download_url=dl_url)
        if not done:
            notice(page, "warning", title, content)
            return
        set_api_url(app_config.api_proxy_url)
        set_dl_url(app_config.download_proxy_url)
        notice(page, "success", title, content)

    def url(value: str, setter, enabled: bool) -> ft.Control:
        return ft.TextField(value=value, dense=True, hint_text="http://127.0.0.1:7890", disabled=not enabled,
                            on_change=lambda e: setter(e.control.value or ""), on_submit=apply)

    return card(page, stext("proxy"), [
        switch_row(page, stext("login_parsing_proxy"), api_on, set_api_on, help=stext("api_proxy_is_used_for_login")),
        url(api_url, set_api_url, api_on),
        switch_row(page, stext("video_download_proxy"), dl_on, set_dl_on, help=stext("only_affects_large_file_downloads_and")),
        url(dl_url, set_dl_url, dl_on),
        buttons(ft.FilledButton(content=stext("apply"), icon=AppIcon.CHECK, disabled=not dirty, on_click=apply)),
    ])


@ft.component
def RequestPolicyCard():
    shell = use_shell()
    page = shell.page
    tick, refresh = use_refresh()

    def put(name: str, value) -> None:
        setattr(app_config, name, value)
        refresh()

    interval, retries = max(0, app_config.request_min_interval_ms), max(0, app_config.request_max_retries)
    return card(page, stext("request_pacing"), [
        row(page, stext("minimum_interval_between_requests"), number_field(
            interval, lambda t: put("request_min_interval_ms", sv.parse_int(t, current=interval, low=0, high=5000)),
            suffix="ms", key=f"interval:{tick}"), compact=is_compact(shell)),
        row(page, stext("retries_on_429_5xx_network_errors"), number_field(
            retries, lambda t: put("request_max_retries", sv.parse_int(t, current=retries, low=0, high=5)), key=f"retries:{tick}"),
            compact=is_compact(shell)),
    ], description=stext("spacing_and_retries_for_iwara_api"))


@ft.component
def IwaraApiCard():
    """A way out when Iwara changes the key its video links are signed with."""
    shell = use_shell()
    tick, refresh = use_refresh()

    def put(text: str) -> None:
        app_config.x_version_salts = text.strip()
        refresh()

    return card(shell.page, tr("If Iwara downloads start failing", "Iwara 下载突然失败时", "Iwara のダウンロードが失敗し始めたら"), [
        text_field(app_config.x_version_salts, put, hint_text="X-Version", key=f"salts:{tick}"),
    ], description=stext("extra_x_version_salts_comma_separated"))
