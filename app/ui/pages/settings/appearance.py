"""Fonts, theme, language, window layout and cover rendering."""
from __future__ import annotations

import asyncio

import flet as ft

from ....config import app_config
from ....core import login_items, providers
from ....i18n import tr
from ....presentation import preferences
from ....presentation.fonts import build_font_stack, current_platform
from ....presentation.settings import values as sv
from ....presentation.settings.texts import stext
from ...platform import tray
from ...services.notify import notice
from ...stores.app_state import use_shell
from ...tokens import Space
from .common import is_compact, shared_title
from .rows import card, dropdown, hint, row, switch_row, text_field, use_refresh


@ft.component
def AppearanceCard():
    shell = use_shell()
    page = shell.page
    options = [("auto", stext("follow_system")), ("light", stext("light")), ("dark", stext("dark"))]
    return card(page, stext("appearance"), [
        row(page, stext("theme"), dropdown(shell.state.theme_mode, options, shell.set_theme_mode, width=200),
            help=stext("light_and_dark_modes_share_one"), compact=is_compact(shell)),
    ])


@ft.component
def FontCard():
    shell = use_shell()
    page = shell.page
    tick, refresh = use_refresh()
    chosen = str(app_config.ui_font_family or "").strip()
    stack = build_font_stack(current_platform(), shell.state.language, user_family=chosen)

    def set_family(value: str) -> None:
        sv.set_font_family(value)
        refresh()

    return card(page, stext("font"), [
        row(page, stext("interface_font"), ft.Row(tight=True, spacing=Space.SM, controls=[
            text_field(chosen, set_family, width=220, hint_text=stext("automatic_2"), key=f"font:{tick}"),
            ft.TextButton(content=stext("automatic"), disabled=not chosen, on_click=lambda _e: set_family("")),
        ]), compact=True),  # the field and its button under the label: beside it they squeeze the label to a sliver
        hint(page, stext("automatic_picks_the_system_ui_fonts")),
        hint(page, stext("in_use_in_order") + " → ".join(stack)),
    ])


@ft.component
def LanguageCard():
    shell = use_shell()
    page = shell.page
    options = [(code, preferences.language_label(code)) for code in preferences.LANGUAGES]
    return card(page, stext("interface_language"), [
        row(page, stext("interface_language"), dropdown(shell.state.language, options, shell.set_language, width=200),
            help=stext("default_is_chinese_language_switch_is"), compact=is_compact(shell)),
    ])


@ft.component
def LookCard():
    """Theme, language and font in one card (the group is already called Appearance)."""
    shell = use_shell()
    page = shell.page
    tick, refresh = use_refresh()
    compact = is_compact(shell)
    chosen = str(app_config.ui_font_family or "").strip()
    stack = build_font_stack(current_platform(), shell.state.language, user_family=chosen)
    themes = [("auto", stext("follow_system")), ("light", stext("light")), ("dark", stext("dark"))]
    languages = [(code, preferences.language_label(code)) for code in preferences.LANGUAGES]

    def set_family(value: str) -> None:
        sv.set_font_family(value)
        refresh()

    return card(page, shared_title(stext("appearance")) if providers.multiple_providers() else "", [
        row(page, stext("theme"), dropdown(shell.state.theme_mode, themes, shell.set_theme_mode, width=200),
            help=stext("light_and_dark_modes_share_one"), compact=compact),
        ft.Divider(height=1),
        row(page, stext("interface_language"), dropdown(shell.state.language, languages, shell.set_language, width=200),
            help=stext("default_is_chinese_language_switch_is"), compact=compact),
        ft.Divider(height=1),
        row(page, stext("interface_font"), ft.Row(tight=True, spacing=Space.SM, controls=[
            text_field(chosen, set_family, width=200, hint_text=stext("automatic_2"), key=f"font:{tick}"),
            ft.TextButton(content=stext("automatic"), disabled=not chosen, on_click=lambda _e: set_family("")),
        ]), help=stext("automatic_picks_the_system_ui_fonts"), compact=True),  # stacked: see FontCard
        hint(page, stext("in_use_in_order") + " → ".join(stack)),
    ])


@ft.component
def WindowCard():
    shell = use_shell()
    page = shell.page
    tick, refresh = use_refresh()
    login_on, set_login_on = ft.use_state(False)

    async def read_login() -> None:
        set_login_on(await asyncio.to_thread(login_items.is_enabled))

    def refresh_login() -> None:
        if shell.caps.window and login_items.is_supported():
            page.run_task(read_login)  # reading the registry / LaunchAgents folder stays off the loop

    ft.use_effect(refresh_login, [tick])

    def put(value: str) -> None:
        app_config.startup_page = value or "home"
        refresh()

    def keep_running(value: bool) -> None:
        app_config.minimize_to_tray = bool(value)
        tray.sync(page)
        refresh()

    async def set_login(value: bool) -> None:
        try:
            await asyncio.to_thread(login_items.set_enabled, bool(value))
        except OSError as exc:
            notice(page, "error", stext("failed"), str(exc), duration_ms=6000)
        refresh()

    startup = str(app_config.startup_page or "home")
    rows: list[ft.Control | None] = [
        row(page, stext("page_shown_at_launch"), dropdown(startup, sv.startup_pages(), put, width=200), compact=is_compact(shell)),
    ]
    if shell.caps.window:
        rows += [
            switch_row(page, tray.keep_running_label(), bool(app_config.minimize_to_tray), keep_running)
            if tray.available() else None,
            switch_row(page, tr("Launch at login", "开机自动启动", "ログイン時に起動"), login_on,
                       lambda v: page.run_task(set_login, v)) if login_items.is_supported() else None,
            hint(page, tr(
                "With \"keep running\" off, closing the window asks first while downloads run.",
                "关闭“继续运行”时，若仍有下载，关闭窗口前会先询问。",
                "「動作を続ける」がオフのとき、ダウンロード中にウィンドウを閉じると確認します。",
            )),
        ]
    return card(page, stext("window_startup") if shell.caps.window else tr("Start-up", "启动", "起動"), rows)


@ft.component
def CoverPerformanceCard():
    shell = use_shell()
    page = shell.page
    _tick, refresh = use_refresh()

    def numbers(low: int, high: int) -> list[tuple[str, str]]:
        return [(str(n), str(n)) for n in range(low, high + 1)]

    return card(page, stext("refresh_and_cover_performance"), [
        row(page, stext("cover_download_concurrency"), dropdown(str(sv.cover_workers()), numbers(*sv.COVER_WORKERS_RANGE),
                                                                lambda v: (sv.set_cover_workers(v), refresh()), width=120),
            compact=is_compact(shell)),
        row(page, stext("subscription_refresh_concurrency"), dropdown(
            str(sv.refresh_workers()), numbers(*sv.REFRESH_WORKERS_RANGE), lambda v: (sv.set_refresh_workers(v), refresh()),
            width=120), compact=is_compact(shell)) if not shell.state.hanime else None,
        switch_row(page, stext("incremental_account_subscription_refresh"), sv.incremental_refresh(),
                   lambda v: (sv.set_incremental_refresh(v), refresh())) if not shell.state.hanime else None,
    ])
