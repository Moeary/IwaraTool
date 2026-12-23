"""Rail and bottom bar of the shell.

Plain builders called while the shell renders; they read the ``Shell`` and
call back into it.  Destinations missing from a bar (secondary ones on
phones, everything but the primary five in the collapsed rail) are reached
from the account panel.
"""
from __future__ import annotations

from functools import lru_cache
from importlib.resources import files

import flet as ft

from ...core import hanime1, providers
from ...i18n import tr
from ...presentation.downloads.task_statuses import badge_text
from .. import layout, routes
from ..icons import IconPair, NavIcon, SettingsIcon, StateIcon
from ..theme import palette_for, text_style
from ..tokens import TYPE, Radius, Size, Space
from .site_switcher import site_button

DESTINATION_ICONS: dict[str, IconPair] = {
    routes.HOME: NavIcon.HOME,
    routes.SUBSCRIPTIONS: NavIcon.SUBSCRIPTIONS,
    routes.SEARCH: NavIcon.SEARCH,
    routes.DOWNLOADS: NavIcon.DOWNLOADS,
    routes.LIBRARY: NavIcon.LIBRARY,
    routes.RULES: NavIcon.RULES,
    routes.REPAIR: NavIcon.REPAIR,
    routes.TOOLS: NavIcon.TOOLS,
    routes.SETTINGS: NavIcon.SETTINGS,
}

SETTINGS_GROUP_ICONS: dict[str, IconPair] = {
    "appearance": SettingsIcon.APPEARANCE,
    "browsing": SettingsIcon.BROWSING,
    "network": SettingsIcon.NETWORK,
    "privacy": SettingsIcon.PRIVACY,
    "iwara": SettingsIcon.SITE_VIDEO,
    "hanime1": SettingsIcon.SITE_ANIME,
    "asmr": SettingsIcon.SITE_AUDIO,
    "dlsite": SettingsIcon.SITE_AUDIO,
    "jellyfin": SettingsIcon.SITE_SERVER,
    "emby": SettingsIcon.SITE_SERVER,
    "downloads": NavIcon.DOWNLOADS,
    "search": NavIcon.SEARCH,
    "subscriptions": NavIcon.SUBSCRIPTIONS,
    "storage": SettingsIcon.STORAGE,
    "system": SettingsIcon.SYSTEM,
    "shortcuts": SettingsIcon.KEYBOARD,
    "about": SettingsIcon.ABOUT,
}


def nav_items(shell) -> tuple[str, ...]:
    """Destinations the bar or the rail's upper group shows."""

    return routes.shown(routes.PRIMARY)


def foot_items(shell) -> tuple[str, ...]:
    """Entries pinned to the rail's foot (Tools, Settings) when the window is tall enough."""

    state = shell.state.layout
    if state.nav_mode in (layout.NAV_BAR, layout.NAV_RAIL_COLLAPSED) or not state.is_desktop:
        return ()
    entries = routes.entries(desktop=True)
    # Too short for them (841×673 with labels): they move to the account panel.
    return routes.shown(routes.FOOT) if state.rail_fits(len(entries)) else ()


def overflow_items(shell) -> tuple[str, ...]:
    """Entries only the account panel offers."""

    shown = set(nav_items(shell)) | set(foot_items(shell))
    entries = routes.entries(desktop=shell.state.layout.is_desktop)
    return tuple(d for d in entries if d not in shown)


def current_entry(shell) -> str:
    return routes.entry_for(shell.state.destination, desktop=shell.state.layout.is_desktop)


def nav_icon(shell, destination: str, *, active: bool) -> ft.Control:
    """A destination's icon with the downloads badge (rail, bar and the phone drawer)."""
    pair = DESTINATION_ICONS[destination]
    badge = None
    if destination == routes.DOWNLOADS:
        if shell.state.active_downloads:
            badge = ft.Badge(label=badge_text(shell.state.active_downloads))
        elif shell.state.staged_downloads:
            badge = ft.Badge(small_size=Space.SM)
    return ft.Icon(pair.pick(active), size=Size.ICON_NAV, badge=badge)


def _select_handler(shell, items: tuple[str, ...]):
    def on_change(event: ft.Event) -> None:
        index = event.control.selected_index
        if index is None or not 0 <= index < len(items):
            return
        if items[index] == routes.SEARCH and shell.state.path == routes.route(routes.SEARCH):
            # Still within reach on a phone when scrolling has hidden the search bar.
            from .quick_search import open_quick_search

            open_quick_search(shell)
            return
        shell.select_entry(items[index])

    return on_change


def _search_hint(shell, destination):
    if destination == routes.SEARCH and shell.state.path == routes.route(routes.SEARCH):
        return tr("Open quick search", "打开快捷搜索", "クイック検索を開く")
    return None


def bar_items(shell) -> tuple[str, ...]:
    """The bar's destinations: the five primary ones (overflow ones open as secondary pages, Shell.secondary_page)."""

    return nav_items(shell)


def build_bar(shell) -> ft.NavigationBar:
    items = bar_items(shell)
    current = current_entry(shell)
    return ft.NavigationBar(
        selected_index=items.index(current) if current in items else 0,
        label_behavior=ft.NavigationBarLabelBehavior.ALWAYS_SHOW,
        on_change=_select_handler(shell, items),
        destinations=[
            ft.NavigationBarDestination(
                icon=nav_icon(shell, d, active=False),
                selected_icon=nav_icon(shell, d, active=True),
                label=routes.short_label(d), tooltip=_search_hint(shell, d),
            )
            for d in items
        ],
    )


@lru_cache(maxsize=1)
def _logo() -> bytes:
    bundled = files("app.ui").joinpath("logo.png")
    source = files("app").joinpath("server", "web", "icons", "icon-192.png")
    return (bundled if bundled.is_file() else source).read_bytes()


def app_title() -> ft.Control:
    return ft.Row(tight=True, spacing=Space.SM, controls=[
        ft.Image(src=_logo(), width=30, height=30, fit=ft.BoxFit.CONTAIN, exclude_from_semantics=True),
        ft.Text("IwaraTool", style=text_style(TYPE.subtitle)),
    ])


def account_hint() -> str:
    return tr("Account and preferences", "账号与偏好", "アカウントと設定")


def account_avatar(shell, size: float) -> ft.Control:
    """The signed-in account's avatar (fetched once per sign-in), else the account icon; rail, drawer and header."""
    from .cover import Cover

    state = shell.state
    if not on_iwara(shell):  # each site its own account: never Iwara's avatar here
        return ft.Icon(NavIcon.ACCOUNT.pick(bool(site_account_name(shell))), size=Size.ICON_NAV)
    if state.logged_in and not state.profile:
        shell.page.run_task(shell.load_profile)  # no-op once asked; shown when it lands
    profile = state.profile if state.logged_in else {}
    if profile.get("id"):
        return Cover("avatar", profile["id"], profile.get("avatar_url", ""), size, aspect=1, round=True,
                     icon=NavIcon.ACCOUNT.active, key=f"avatar:{profile['id']}:{size}")
    return ft.Icon(NavIcon.ACCOUNT.pick(state.logged_in), size=Size.ICON_NAV)


def on_iwara(shell) -> bool:
    return shell.state.provider == providers.IWARA


def site_account_name(shell, provider: str = "") -> str:
    """The signed-in name on a site, by default the one being browsed ("" for a guest); Iwara's lives in the profile."""
    state = shell.state
    provider = provider or state.provider
    signed_in = tr("Signed in", "已登录", "ログイン済み")
    if provider == providers.IWARA:
        return (state.profile.get("name") or signed_in) if state.logged_in else ""
    if provider == providers.DLSITE:  # its sign-in names no user
        return signed_in if state.dlsite_signed_in else ""
    if provider in providers.MEDIA_SERVERS:
        return state.server_names.get(provider, "")
    return state.hanime_name if provider == hanime1.SOURCE else state.asmr_name


def account_signed_in(shell) -> bool:
    state = shell.state
    return state.logged_in if on_iwara(shell) else bool(site_account_name(shell))


def account_name(shell) -> str:
    return site_account_name(shell) or tr("Guest", "游客模式", "ゲスト")


def account_button(shell, *, size: float = Size.AVATAR) -> ft.Control:
    return ft.IconButton(
        icon=account_avatar(shell, Size.ICON_LG * 1.4),
        width=size,
        height=size,
        tooltip=account_hint(),
        on_click=lambda _e: shell.open_account(),
    )


def account_entry(shell, width: float | None = None, height: float | None = None) -> ft.Control:
    """The account as the extended rail and the drawer draw an entry: the avatar where the other entries
    have their indicator pill (so it lines up under Settings), the name beside it."""
    palette = palette_for(shell.page)
    # Avatars at about the indicator's height (Cover makes a round picture 0.72 of the side given).
    avatar = account_avatar(shell, Size.NAV_INDICATOR_HEIGHT / 0.72)
    signed_in = account_signed_in(shell)
    color = palette.primary if signed_in else palette.on_surface_variant
    return ft.Container(
        width=width,
        height=height,
        padding=None if height else ft.Padding.symmetric(vertical=Space.SM),
        border_radius=Radius.FULL,
        tooltip=account_hint(),
        on_click=lambda _e: shell.open_account(),
        content=ft.Row(spacing=Space.XS, vertical_alignment=ft.CrossAxisAlignment.CENTER, controls=[
            ft.Container(width=Size.NAV_INDICATOR_WIDTH, height=Size.NAV_INDICATOR_HEIGHT, alignment=ft.Alignment.CENTER,
                         content=avatar),
            ft.Text(account_name(shell), style=text_style(TYPE.label, color=color), expand=True, max_lines=1,
                    overflow=ft.TextOverflow.ELLIPSIS),
        ]),
    )


def _foot_item(shell, destination: str, mode: str, *, selected: bool) -> ft.Control:
    """A rail-looking entry for the foot: the indicator pill, icon and label as the rail draws them."""

    palette = palette_for(shell.page)
    icon = nav_icon(shell, destination, active=selected)
    color = palette.on_surface if selected else palette.on_surface_variant
    label = ft.Text(routes.label(destination), style=text_style(TYPE.label, color=color),
                    weight=ft.FontWeight.W_700 if selected else None)
    indicator = palette.primary_container if selected else None
    select = lambda _e: shell.select_entry(destination)  # noqa: E731
    pill = ft.Container(width=Size.NAV_INDICATOR_WIDTH, height=Size.NAV_INDICATOR_HEIGHT, border_radius=Radius.FULL,
                        bgcolor=indicator, alignment=ft.Alignment.CENTER, content=icon)
    if mode == layout.NAV_RAIL_EXTENDED:
        # As the extended rail draws its own items: the pill around the icon only, the label beside it.
        return ft.Container(
            width=shell.state.layout.nav_width - 2 * Space.MD,
            padding=ft.Padding.symmetric(vertical=Space.SM),
            on_click=select,
            content=ft.Row(spacing=Space.XS, controls=[pill, label]),
        )
    return ft.Container(
        width=Size.NAV_RAIL,
        on_click=select,
        padding=ft.Padding.symmetric(vertical=Space.XS),
        content=ft.Column(tight=True, spacing=Space.XS, horizontal_alignment=ft.CrossAxisAlignment.CENTER, controls=[
            pill,
            label,
        ]),
    )


def build_rail(shell) -> ft.NavigationRail:
    state = shell.state.layout
    mode = state.nav_mode
    items = nav_items(shell)
    current = current_entry(shell)
    extended = mode == layout.NAV_RAIL_EXTENDED
    leading = None
    if extended:
        leading = ft.Container(
            width=state.nav_width - 2 * Space.MD,
            padding=ft.Padding.symmetric(vertical=Space.XS),
            content=ft.Column(tight=True, spacing=Space.XS, controls=[
                ft.Row(alignment=ft.MainAxisAlignment.SPACE_BETWEEN, controls=[
                    app_title(),
                    ft.IconButton(
                        icon=StateIcon.RAIL.active,
                        tooltip=tr("Collapse the sidebar", "收起侧栏", "サイドバーを折りたたむ"),
                        on_click=lambda _e: shell.toggle_rail(),
                    ),
                ]),
                site_button(shell, width=state.nav_width - 2 * Space.MD),
            ]),
        )
    else:
        expand = ft.IconButton(
            icon=StateIcon.RAIL.rest,
            tooltip=tr("Expand the sidebar", "展开侧栏", "サイドバーを展開"),
            on_click=lambda _e: shell.toggle_rail(),
        ) if state.width_class in (layout.WIDTH_LARGE, layout.WIDTH_XLARGE) else None
        leading = ft.Column(tight=True, spacing=Space.XS, horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[c for c in (expand, site_button(shell, compact=True)) if c is not None])
    destinations = [
        ft.NavigationRailDestination(
            icon=nav_icon(shell, d, active=False),
            selected_icon=nav_icon(shell, d, active=True),
            label=routes.label(d), tooltip=_search_hint(shell, d),
        )
        for d in items
    ]
    # Flutter's rail cannot split its destinations, so the foot (Tools, Settings) is drawn
    # in the pinned trailing area, above the account entry, looking like rail items.
    foot = [_foot_item(shell, d, mode, selected=d == current) for d in foot_items(shell)]
    return ft.NavigationRail(
        selected_index=items.index(current) if current in items else None,
        extended=extended,
        label_type=None if extended else (
            ft.NavigationRailLabelType.NONE if mode == layout.NAV_RAIL_COLLAPSED else ft.NavigationRailLabelType.ALL
        ),
        min_width=Size.NAV_RAIL,
        min_extended_width=shell.state.layout.nav_width if extended else Size.NAV_RAIL_EXTENDED,
        group_alignment=-1.0,
        scrollable=True,
        leading=leading,
        trailing=ft.Container(
            padding=ft.Padding.only(bottom=Space.MD),
            content=ft.Column(
                tight=True,
                spacing=Space.XS,
                horizontal_alignment=ft.CrossAxisAlignment.START if extended else ft.CrossAxisAlignment.CENTER,
                controls=[*foot, account_entry(shell, shell.state.layout.nav_width - 2 * Space.MD) if extended
                          else account_button(shell)],
            ),
        ),
        pin_trailing_to_bottom=True,
        on_change=_select_handler(shell, items),
        destinations=destinations,
    )
