"""Account and app-wide preferences in one panel (replaces the old avatar menu idea).

Sign-in, site, content rating, theme and "about" sit behind the avatar.  A
popup menu cannot hold radio groups, so this is a panel of segmented buttons:
a dialog on wide windows, a bottom sheet on phones.  Destinations the navigation has no room for are listed here too.
"""
from __future__ import annotations

import flet as ft

from ...i18n import tr
from ...presentation import preferences
from ...version import __version__
from .. import layout, routes
from ..icons import AppIcon, NavIcon
from ..stores.app_state import use_shell
from ..theme import text_style
from ..tokens import TYPE, Size, Space
from .cover import Cover
from . import asmr_account, dlsite_account, media_server_account
from .hanime_account import open_login
from .navigation import DESTINATION_ICONS, account_name, account_signed_in, current_entry, on_iwara, overflow_items
from .site_switcher import site_button


def _section(title: str, control: ft.Control) -> ft.Control:
    return ft.Column(
        spacing=Space.SM,
        controls=[ft.Text(title, style=text_style(TYPE.label)), control],
    )


def _segments(selected: str, options: list[tuple[str, str, ft.IconData | None]], on_select) -> ft.Control:
    def changed(event: ft.Event) -> None:
        values = list(event.control.selected or [])
        if values:
            on_select(values[0])

    # Expanded in a row: the segments share the panel's full width instead of hugging the left.
    return ft.Row(spacing=0, controls=[ft.SegmentedButton(
        selected=[selected],
        show_selected_icon=False,
        on_change=changed,
        expand=True,
        segments=[ft.Segment(value=value, label=label, icon=icon) for value, label, icon in options],
    )])


def panel_content(shell, *, closable: bool = False) -> ft.Control:
    """``closable``: a close button in the header (the phone sheet, which otherwise only closes by a swipe)."""
    state = shell.state
    logged_in = account_signed_in(shell)
    narrow = state.layout.width_class == layout.WIDTH_COMPACT  # icons would wrap the theme labels

    def theme_icon(icon):
        return None if narrow else icon

    profile = ({"name": account_name(shell)} if not on_iwara(shell)  # never Iwara's profile on another site
               else (state.profile if logged_in else {}))
    if logged_in and not profile:
        shell.page.run_task(shell.load_profile)  # fetched once per sign-in; shown when it lands
    avatar: ft.Control = (
        Cover("avatar", profile["id"], profile.get("avatar_url", ""), Size.AVATAR, aspect=1, round=True,
              icon=NavIcon.ACCOUNT.active, key=f"avatar:{profile['id']}")
        if profile.get("id") else ft.Icon(NavIcon.ACCOUNT.pick(logged_in), size=Size.AVATAR)
    )
    name = account_name(shell)
    handle = f"@{profile['username']}" if profile.get("username") else tr("Iwara account", "Iwara 账号", "Iwara アカウント")
    if state.hanime:
        handle = tr("Hanime1 account", "Hanime1 账号", "Hanime1 アカウント")
    if state.asmr:
        handle = asmr_account.account_title()
    elif state.works:
        handle = dlsite_account.account_title()
    if state.media_server:
        server = shell.media_accounts[state.media_server].state.server_name
        handle = state.browse_site.label + (f" · {server}" if server else "")

    def manage(_e):
        shell.close_account()
        if state.hanime and not logged_in:
            open_login(shell)
        elif state.asmr and not logged_in:
            asmr_account.open_login(shell)
        elif state.works and not logged_in:
            dlsite_account.open_login(shell)
        elif state.media_server and not logged_in:
            media_server_account.open_login(shell, state.media_server)
        else:
            shell.open(routes.route(routes.SETTINGS, "account"))

    account = ft.Row(
        spacing=Space.MD,
        controls=[
            avatar,
            ft.Column(
                spacing=0,
                expand=True,
                controls=[
                    ft.Text(name, style=text_style(TYPE.subtitle), max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
                    ft.Text(handle, style=text_style(TYPE.meta), max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
                ],
            ),
            ft.TextButton(
                content=tr("Account settings", "账号设置", "アカウント設定") if logged_in else tr("Sign in", "登录", "ログイン"),
                icon=AppIcon.LOGIN if not logged_in else None,
                on_click=manage,
            ),
            ft.IconButton(icon=AppIcon.CLOSE, tooltip=tr("Close", "关闭", "閉じる"),
                          on_click=lambda _e: shell.close_account()) if closable else None,
        ],
    )
    account.controls = [c for c in account.controls if c is not None]
    controls: list[ft.Control] = [
        account,
        ft.Divider(height=1),
        _section(tr("Site and content filter", "站点与分级", "サイトとコンテンツ区分"), site_button(shell)),
        _section(
            tr("Theme", "主题", "テーマ"),
            _segments(
                state.theme_mode,
                [
                    ("auto", preferences.theme_mode_label("auto"), theme_icon(AppIcon.THEME_SYSTEM)),
                    ("light", preferences.theme_mode_label("light"), theme_icon(AppIcon.THEME_LIGHT)),
                    ("dark", preferences.theme_mode_label("dark"), theme_icon(AppIcon.THEME_DARK)),
                ],
                shell.set_theme_mode,
            ),
        ),
        _section(
            tr("Language", "语言", "言語"),
            _segments(state.language, [(code, preferences.language_label(code), None) for code in preferences.LANGUAGES], shell.set_language),
        ),
    ]
    extra = overflow_items(shell)
    if extra:
        controls.append(ft.Divider(height=1))
        controls.extend(
            ft.ListTile(
                leading=ft.Icon(DESTINATION_ICONS[d].rest),
                title=ft.Text(routes.label(d)),
                selected=d == current_entry(shell),
                on_click=lambda _e, d=d: shell.select_entry(d),
            )
            for d in extra
        )
    controls.append(ft.Divider(height=1))
    controls.append(
        ft.Row(
            spacing=Space.SM,
            controls=[
                ft.Icon(AppIcon.ABOUT, size=Size.ICON_SM),
                ft.Text(f"IwaraTool {__version__}", style=text_style(TYPE.meta)),
            ],
        )
    )
    return ft.Column(tight=True, spacing=Space.LG, scroll=ft.ScrollMode.AUTO, controls=controls)


@ft.component
def AccountPanelHost():
    """Shows the panel while ``state.account_open``; dismissing it closes it."""

    shell = use_shell()
    state = shell.state
    dialog = None
    if state.account_open:
        sheet = state.layout.nav_mode == layout.NAV_BAR
        content = panel_content(shell, closable=sheet)
        dismiss = lambda _e: shell.close_account()  # noqa: E731
        if sheet:
            dialog = ft.BottomSheet(
                show_drag_handle=True,
                scrollable=True,
                on_dismiss=dismiss,
                content=ft.Container(padding=ft.Padding.only(left=Space.XL, right=Space.XL, bottom=Space.XL), content=content),
            )
        else:
            dialog = ft.AlertDialog(
                title=ft.Text(tr("Account and preferences", "账号与偏好", "アカウントと設定")),
                content=ft.Container(width=Size.DIALOG_MAX_WIDTH - 2 * Space.XL, content=content),
                scrollable=True,
                on_dismiss=dismiss,
                actions=[ft.TextButton(content=tr("Close", "关闭", "閉じる"), on_click=dismiss)],
            )
    ft.use_dialog(dialog)
    return ft.Container(width=0, height=0)
