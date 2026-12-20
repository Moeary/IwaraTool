"""Jellyfin and Emby: the server's address, its account, and whether the site menu offers it."""
from __future__ import annotations

import asyncio

import flet as ft

from ....config import app_config
from ....core import mediaserver
from ....i18n import tr
from ...components import media_server_account
from ...icons import AppIcon
from ...services.notify import notice
from ...stores.app_state import subscribe, use_shell
from ...theme import text_style
from ...tokens import TYPE, Space
from .common import is_compact
from .rows import buttons, card, hint, row, switch_row, text_field, use_refresh


def title() -> str:
    return tr("Media servers", "媒体服务器", "メディアサーバー")


@ft.component
def MediaServerCard(kind: str):
    shell = use_shell()
    page = shell.page
    session = shell.media_accounts[kind]
    subscribe(session.state)
    tick, refresh = use_refresh()
    busy, set_busy = ft.use_state(False)
    compact = is_compact(shell)
    name = mediaserver.label(kind)

    def leave_site() -> None:
        if shell.state.provider == kind:
            from ....core import providers
            from ....presentation import preferences

            shell.set_site(providers.for_provider(providers.IWARA, preferences.current_site()).key)

    def enable(value: bool) -> None:
        setattr(app_config, f"{kind}_enabled", bool(value))
        if not value:
            leave_site()
        refresh()
        if value:
            page.run_task(session.restore)

    def set_server(text: str) -> None:
        address = mediaserver.server_address(text)
        if text.strip() and not address:
            notice(page, "warning", tr("Not a server address", "服务器地址无效", "サーバーのアドレスではありません"),
                   tr("Enter it as http://host:port or https://host.", "请填写 http://主机:端口 或 https://主机 形式的地址。",
                      "http://ホスト:ポート または https://ホスト の形で入力してください。"))
            refresh()
            return
        if address == mediaserver.server(kind):
            return
        setattr(app_config, f"{kind}_server", address)
        if not address:
            leave_site()
        session.server_changed()
        refresh()
        if address and mediaserver.enabled(kind):
            page.run_task(session.restore)

    async def test_server() -> None:
        from ....core.mediaserver import client

        set_busy(True)
        try:
            info, took = await asyncio.to_thread(client.ping, kind, mediaserver.server(kind))
            notice(page, "success", tr("The server answers", "服务器可以连接", "サーバーに接続できます"),
                   f"{info.name} · {info.product} {info.version} · {took * 1000:.0f} ms")
        except mediaserver.MediaServerError as exc:
            notice(page, "error", tr("Cannot reach the server", "无法连接服务器", "サーバーに接続できません"), str(exc))
        finally:
            set_busy(False)

    available = mediaserver.available()
    enabled = mediaserver.enabled(kind)
    address = mediaserver.server(kind)
    rows: list[ft.Control | None] = []
    if not available:
        rows.append(hint(page, tr("Not available in the offline demo, the web interface or the static WebAssembly page.",
                                  "离线演示、网页界面和静态网页演示页不可用。",
                                  "オフラインデモ、Web インターフェース、静的な WebAssembly ページでは使えません。")))
        return card(page, name, rows)
    rows += [
        row(page, tr("Server address", "服务器地址", "サーバーのアドレス"),
            text_field(str(getattr(app_config, f"{kind}_server", "") or ""), set_server, width=240,
                       hint_text="https://media.example.com", key=f"{kind}-server:{tick}"),
            help=tr("The address you open its web client at; a link to one of its pages works too.",
                    "即在浏览器中打开其网页端的地址；粘贴它任一页面的链接也可以。",
                    "Web クライアントを開くアドレスです。どのページのリンクでも構いません。"),
            compact=compact),
        switch_row(page, tr(f"Browse {name} in this app", f"在本应用中浏览 {name}", f"このアプリで {name} を閲覧"),
                   enabled, enable, disabled=not address,
                   help=tr("Adds it to the site menu: its libraries, folders, series and search. Choosing it there "
                           "also turns this on.",
                           "加入站点菜单：浏览其媒体库、文件夹、剧集并搜索。在站点菜单中选择它也会打开此项。",
                           "サイトメニューに追加します（ライブラリ・フォルダー・シリーズ・検索）。メニューで選んでも有効になります。")),
    ]
    if address:
        rows.append(buttons(ft.OutlinedButton(content=tr("Test the server", "测试连接", "接続をテスト"),
                                              icon=AppIcon.SPEED, disabled=busy,
                                              on_click=lambda _e: page.run_task(test_server))))
    if enabled and address:
        state = session.state
        if session.signed_in:
            who = state.name + (f" · {state.server_name}" if state.server_name else "")
            rows += [
                ft.Text(who, style=text_style(TYPE.body), max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
                hint(page, tr("Stays signed in on this device", "已在此设备保持登录", "この端末でログインを保持")
                     if state.remembered else tr("This session only", "仅本次登录", "今回のみログイン")),
                buttons(ft.TextButton(content=tr("Sign out", "退出登录", "ログアウト"), icon=AppIcon.LOGOUT,
                                      on_click=lambda _e: page.run_task(media_server_account.sign_out, shell, kind))),
            ]
        elif state.busy:
            rows.append(ft.ProgressBar())
        else:
            rows += [
                hint(page, state.error, danger=True) if state.error else None,
                hint(page, tr(f"{name} lists nothing without an account.", f"{name} 需要登录账号才能浏览。",
                              f"{name} はアカウントがないと閲覧できません。")),
                buttons(ft.FilledButton(content=media_server_account.sign_in_label(kind), icon=AppIcon.LOGIN,
                                        on_click=lambda _e: media_server_account.open_login(shell, kind))),
            ]
    return card(page, name, rows)


@ft.component
def MediaServersCard():
    return ft.Column(spacing=Space.LG, controls=[MediaServerCard(kind, key=kind) for kind in mediaserver.KINDS])
