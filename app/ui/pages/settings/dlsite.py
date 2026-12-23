"""DLsite Play: enable it, its account, and what the terms may mean for it."""
from __future__ import annotations

import flet as ft

from ....config import app_config
from ....core import dlsite, providers
from ....core.source_error import SourceError
from ....i18n import tr
from ....presentation import preferences
from ....presentation.settings.texts import stext
from ...components import dlsite_account
from ...icons import AppIcon
from ...services.dialogs import confirm
from ...services.notify import notice
from ...stores.app_state import subscribe, use_shell
from ...theme import text_style
from ...tokens import TYPE
from .rows import buttons, card, hint, switch_row, use_refresh


@ft.component
def DlsiteCard():
    shell = use_shell()
    page = shell.page
    _tick, refresh = use_refresh()

    async def enable(value: bool) -> None:
        session = shell.dlsite_account
        if value:
            app_config.dlsite_enabled = True
            page.run_task(session.restore)  # a kept sign-in comes back with the site
        else:
            if session.signed_in and not session.state.remembered and not await confirm(
                page, tr("Disable DLsite Play?", "关闭 DLsite Play？", "DLsite Play を無効にしますか？"),
                tr("This sign-in is not kept on this device: you will have to sign in again.",
                   "本次登录未保存在此设备，重新启用后需要再次登录。",
                   "このログインは端末に保存されていないため、再度有効にしたときはログインが必要です。"),
                confirm_label=tr("Disable", "关闭", "無効にする")):
                refresh()
                return
            app_config.dlsite_enabled = False
            if shell.state.provider == dlsite.SOURCE:
                shell.set_site(providers.for_provider(providers.IWARA, preferences.current_site()).key)
            session.turned_off()
        refresh()

    available = dlsite.available()
    return card(page, dlsite.LABEL, [
        switch_row(page, tr("Enable DLsite Play", "启用 DLsite Play", "DLsite Play を有効にする"), dlsite.enabled(),
                   lambda value: page.run_task(enable, value), disabled=not available,
                   help=dlsite_account.sign_in_help()),
        hint(page, dlsite_account.terms_text()) if available else
        hint(page, tr("Not available in the offline demo, the web interface or the static WebAssembly page.",
                      "离线演示、网页界面和静态网页演示页不可用。",
                      "オフラインデモ、Web インターフェース、静的な WebAssembly ページでは使えません。")),
    ])


@ft.component
def DlsiteAccountCard():
    shell = use_shell()
    page, session = shell.page, shell.dlsite_account
    state = session.state
    subscribe(state)
    reading, set_reading = ft.use_state(False)

    async def read(refresh: bool) -> None:
        set_reading(True)
        try:
            await session.read_purchases(refresh=refresh)
            if refresh:
                shell.dlsite_home.account_changed()  # its rows show what was bought since
        except SourceError as exc:
            if refresh:
                notice(page, "warning", tr("Could not read the purchases", "未能读取已购作品", "購入した作品を読み込めません"), str(exc))
        finally:
            set_reading(False)

    ft.use_effect(lambda: page.run_task(read, False) if session.signed_in and state.works < 0 else None,
                  [session.signed_in, state.epoch])
    if not dlsite.enabled():
        return ft.Container(visible=False)
    rows: list[ft.Control | None] = []
    if session.signed_in:
        rows += [
            ft.Text(tr("Signed in", "已登录", "ログイン済み"), style=text_style(TYPE.body)),
            hint(page, tr("Stays signed in on this device", "已在此设备保持登录", "この端末でログインを保持")
                 if state.remembered else tr("This session only", "仅本次登录", "今回のみログイン")),
            hint(page, tr("Reading your purchases…", "正在读取已购作品…", "購入した作品を読み込み中…") if reading else
                 dlsite_account.purchases_text(state)) if reading or state.works >= 0 else None,
            buttons(ft.OutlinedButton(content=tr("Read the purchases again", "重新读取已购作品", "購入した作品を再読み込み"),
                                      icon=AppIcon.REFRESH, disabled=reading,
                                      on_click=lambda _e: page.run_task(read, True)),
                    ft.TextButton(content=stext("logout"), icon=AppIcon.LOGOUT,
                                  on_click=lambda _e: page.run_task(dlsite_account.sign_out, shell))),
        ]
    elif state.busy:
        rows.append(ft.ProgressBar())
    else:
        rows += [
            hint(page, state.error, danger=True) if state.error else None,
            hint(page, tr("DLsite Play lists nothing without an account.", "DLsite Play 需要登录账号才能浏览。",
                          "DLsite Play はアカウントがないと閲覧できません。")),
            buttons(ft.FilledButton(content=dlsite_account.sign_in_label(), icon=AppIcon.LOGIN,
                                    on_click=lambda _e: dlsite_account.open_login(shell)),
                    ft.OutlinedButton(content=tr("Try again", "重试", "再試行"), icon=AppIcon.REFRESH,
                                      on_click=lambda _e: page.run_task(session.retry)) if session.saved_login else None,
                    ft.TextButton(content=tr("Forget saved login", "移除已保存的登录", "保存したログイン情報を削除"),
                                  icon=AppIcon.LOGOUT, on_click=lambda _e: page.run_task(dlsite_account.sign_out, shell))
                    if session.saved_login else None),
        ]
    return card(page, dlsite_account.account_title(), rows)
