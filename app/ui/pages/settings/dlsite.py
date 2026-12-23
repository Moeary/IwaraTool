"""DLsite Play: enable it, its account, and what the terms may mean for it."""
from __future__ import annotations

import flet as ft

from ....core import dlsite
from ....core.source_error import SourceError
from ....i18n import tr
from ....presentation.settings.texts import stext
from ...components import dlsite_account
from ...icons import AppIcon
from ...services.notify import notice
from ...stores.app_state import subscribe, use_shell
from ...theme import text_style
from ...tokens import TYPE
from .common import use_kept_sign_in
from .rows import buttons, card, hint
from .sites import site_switch


@ft.component
def DlsiteCard():
    shell = use_shell()
    page = shell.page
    available = dlsite.available()
    return card(page, dlsite.LABEL, [
        site_switch(shell, dlsite.SOURCE, tr("Enable DLsite Play", "启用 DLsite Play", "DLsite Play を有効にする"),
                    disabled=not available, help=dlsite_account.sign_in_help()),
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
    use_kept_sign_in(shell, session)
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
