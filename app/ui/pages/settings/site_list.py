"""Settings → Manage sites: which sites are in use, who is signed in on each, and their order in the site menu.

A row leads to the site's own page.  A site that is turned on here joins the menu; what it still needs (a
server's address, a sign-in) is named under it and asked for on its page.
"""
from __future__ import annotations

import flet as ft

from ....core import hanime1, providers
from ....i18n import tr
from ....presentation.settings.groups import site_group
from ... import routes
from ...components.navigation import site_account_name
from ...components.site_switcher import site_icon
from ...icons import AppIcon, StateIcon
from ...services import site_switches
from ...services.notify import notice
from ...stores.app_state import subscribe, use_shell
from ...theme import palette_for, text_style
from ...tokens import TYPE, Radius, Size, Space
from .rows import buttons, card

GOOD, WAITING = "good", "waiting"  # tones of a row's second line


def about_site(site: providers.BrowseSite) -> str:
    """What the site is, for someone who has not turned it on."""
    if site.provider == providers.IWARA:
        return tr("Videos and images; needs no account", "视频与图片，无需登录", "動画と画像。ログイン不要")
    if site.provider == hanime1.SOURCE:
        return tr("Anime videos for adults (18+)", "成人动画（18+）", "成人向けアニメ（18+）")
    if site.provider == providers.ASMR:
        return tr("Doujin audio works, or your own Kikoeru server", "同人音声，也可接自建 Kikoeru", "同人音声。自前の Kikoeru にも対応")
    if site.provider == providers.DLSITE:
        return tr("The audio works you bought on DLsite", "在 DLsite 买过的音声", "DLsite で購入した音声作品")
    return tr("Your own media server", "自己的媒体服务器", "自分のメディアサーバー")


def needs_account(site: providers.BrowseSite) -> bool:
    """Nothing to browse there as a guest."""
    return site.provider == providers.DLSITE or site.provider in providers.MEDIA_SERVERS


def state_of(shell, site: providers.BrowseSite) -> tuple[str, str]:
    """A row's second line and its tone."""
    if not site.supported():
        return tr("Needs the server's address", "需要填写服务器地址", "サーバーのアドレスが必要です"), ""
    if not site.listed():
        return (about_site(site) if site.opt_in else
                tr("Not in the site menu", "不在站点菜单中", "サイトメニューに表示しません")), ""
    name = site_account_name(shell, site.provider)
    if name:
        signed_in = tr("Signed in", "已登录", "ログイン済み")
        return (name if name == signed_in else f"{signed_in} · {name}"), GOOD
    session = shell.site_session(site.provider)
    if session is not None:
        if session.state.busy:
            return tr("Signing in…", "正在登录…", "ログイン中…"), ""
        if session.state.error:
            return session.state.error, WAITING
        if session.saved_login:  # restored when the site opens
            return tr("Sign-in saved", "已保存登录", "ログインを保存済み"), GOOD
        if needs_account(site):
            return tr("Sign in to browse it", "登录后才能浏览", "閲覧にはログインが必要です"), WAITING
    return tr("Browsing as a guest", "未登录，以游客浏览", "未ログイン（ゲストで閲覧）"), ""


@ft.component
def SitesCard():
    shell = use_shell()
    page = shell.page
    palette = palette_for(page)
    subscribe(shell.state)
    for session in (shell.hanime_account, shell.asmr_account, shell.dlsite_account, *shell.media_accounts.values()):
        subscribe(session.state)
    moving, set_moving = ft.use_state(False)
    sites = providers.offered()

    def open_page(site: providers.BrowseSite) -> None:
        shell.open(routes.route(routes.SETTINGS, site_group(site.provider)))

    async def turn(site: providers.BrowseSite, on: bool) -> None:
        if on and not site.supported():
            open_page(site)  # its address first
        elif await site_switches.turn(shell, site, on) and on:
            waiting = needs_account(site) and not (site_account_name(shell, site.provider)
                                                   or shell.site_session(site.provider).saved_login)
            notice(page, "success", tr(f"{site.label} is in the site menu", f"已把 {site.label} 加入站点菜单",
                                       f"{site.label} をサイトメニューに追加しました"),
                   action=tr("Sign in", "去登录", "ログイン") if waiting else tr("Open", "前往", "開く"),
                   on_action=lambda: open_page(site) if waiting else shell.pick_site(site.key))
        shell.state.sites_revision += 1  # the switch shows what is so, whatever was answered

    def move(index: int, step: int) -> None:
        keys = [site.key for site in sites]
        keys[index], keys[index + step] = keys[index + step], keys[index]
        providers.set_order(keys)
        shell.state.sites_revision += 1

    def line(index: int, site: providers.BrowseSite) -> ft.Control:
        text, tone = state_of(shell, site)
        on = site.listed()
        color = {GOOD: palette.primary, WAITING: palette.warning.fg}.get(tone, palette.on_surface_variant)
        names = ft.Column(spacing=Space.XXS, expand=True, tight=True, controls=[
            ft.Text(site.label, style=text_style(TYPE.label), max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
            ft.Text(text, style=text_style(TYPE.meta, color=color), max_lines=2, overflow=ft.TextOverflow.ELLIPSIS),
        ])
        icon = site_icon(site, active=on, size=Size.ICON_LG, color=palette.primary if on else palette.on_surface_variant)
        if moving:
            tools: list[ft.Control] = [
                ft.IconButton(key=f"site-up-{site.key}", icon=StateIcon.EXPAND.active, disabled=index == 0,
                              tooltip=tr("Move up", "上移", "上へ"), on_click=lambda _e: move(index, -1)),
                ft.IconButton(key=f"site-down-{site.key}", icon=StateIcon.EXPAND.rest, disabled=index == len(sites) - 1,
                              tooltip=tr("Move down", "下移", "下へ"), on_click=lambda _e: move(index, 1)),
            ]
        else:
            last = on and site_switches.is_last(site)
            tools = [
                ft.Switch(key=f"site-on-{site.key}", value=on, disabled=last,
                          tooltip=tr("One site stays in the menu", "菜单里至少保留一个站点", "メニューには 1 つ以上残します") if last else
                          tr("In the site menu", "加入站点菜单", "サイトメニューに表示"),
                          on_change=lambda e: page.run_task(turn, site, bool(e.control.value))),
                ft.Icon(AppIcon.CHEVRON_RIGHT, size=Size.ICON, color=palette.on_surface_variant),
            ]
        return ft.Container(
            key=f"site-{site.key}", border_radius=Radius.CONTROL, padding=ft.Padding.symmetric(vertical=Space.XS),
            ink=not moving, on_click=None if moving else lambda _e: open_page(site),
            tooltip=None if moving else tr(f"{site.label} settings", f"{site.label} 的设置", f"{site.label} の設定"),
            content=ft.Row(spacing=Space.MD, vertical_alignment=ft.CrossAxisAlignment.CENTER,
                           controls=[icon, names, ft.Row(tight=True, spacing=Space.XS, controls=tools)]))

    return card(page, "", [
        ft.Column(spacing=Space.XS, controls=[line(index, site) for index, site in enumerate(sites)]),
        buttons(ft.FilledButton(key="sites-done", content=tr("Done", "完成", "完了"), icon=AppIcon.CHECK,
                                on_click=lambda _e: set_moving(False)) if moving else
                ft.OutlinedButton(key="sites-move", content=tr("Change the order", "调整顺序", "順番を変更"),
                                  icon=AppIcon.SORT, on_click=lambda _e: set_moving(True))),
    ], description=tr("The site menu lists the sites that are on, in this order. A row opens the site's account, "
                      "quality and other settings.",
                      "站点菜单只列出打开的站点，顺序与这里一致。点一行进入该站的账号、画质等设置。",
                      "サイトメニューには、オンにしたサイトがこの順番で並びます。行を押すと、アカウントや画質などの設定を開きます。"))
