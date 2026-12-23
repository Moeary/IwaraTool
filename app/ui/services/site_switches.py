"""Turning a site on or off: the same from Settings → Manage sites and from the site's own page.

Off, the site leaves the menu and the screen, and what plays from it stops. A kept sign-in waits for the next
time, except Hanime1's: turning that one off signs out of it. Iwara is never off; each of its hosts can be left
out of the menu.
"""
from __future__ import annotations

from ...config import app_config
from ...core import asmr, dlsite, hanime1, mediaserver, providers
from ...i18n import tr
from ...presentation import preferences
from ...presentation.settings import values as sv
from .dialogs import confirm


def is_last(site: providers.BrowseSite) -> bool:
    """An Iwara host that is all the menu has left: it stays."""
    return not site.opt_in and [item.key for item in providers.listed()] == [site.key]


async def turn(shell, site: providers.BrowseSite, on: bool) -> bool:
    """False when it stays as it was (the user thought better of it)."""
    if not site.opt_in:
        if not on and is_last(site):
            return False
        providers.set_hidden(site.key, not on)
        leave(shell, site)
    elif on:
        if not site.supported():
            return False  # a media server without its address
        setattr(app_config, site.opt_in, True)
        shell.page.run_task(shell.site_session(site.provider).restore)
    elif not await _turn_off(shell, site):
        return False
    shell.state.sites_revision += 1
    return True


def set_server(shell, kind: str, address: str) -> None:
    """A media server's address: with the first one entered the site is on, without one it is gone."""
    session, first = shell.media_accounts[kind], not mediaserver.server(kind)
    setattr(app_config, f"{kind}_server", address)
    if address and first:
        setattr(app_config, f"{kind}_enabled", True)
    leave(shell, providers.BROWSE_SITES[kind])
    session.server_changed()
    if mediaserver.enabled(kind):
        shell.page.run_task(session.restore)
    shell.state.sites_revision += 1


def leave(shell, site: providers.BrowseSite) -> None:
    """Off a site that is no longer in the menu, to one that is (with none left, Iwara is back)."""
    if site.listed():
        return
    if not any(item.listed() for item in providers.BROWSE_SITES.values()):
        providers.set_hidden(providers.listed()[0].key, False)
    if shell.state.browse_site.key == site.key:
        shell.set_site(providers.first(preferences.current_site()).key)


async def _turn_off(shell, site: providers.BrowseSite) -> bool:
    provider = site.provider
    session = shell.site_session(provider)
    if provider == hanime1.SOURCE:
        if (session.signed_in or session.saved_login) and not await confirm(
            shell.page, tr("Disable Hanime1?", "关闭 Hanime1？", "Hanime1 を無効にしますか？"),
            tr("This also signs you out of Hanime1 on this device. Downloads are kept.",
               "将退出本机 Hanime1 登录。已下载的文件会保留。",
               "この端末で Hanime1 からログアウトします。ダウンロード済みのファイルは残ります。"),
            confirm_label=tr("Disable and sign out", "关闭并退出", "無効にしてログアウト")):
            return False
        await session.sign_out()
    elif provider == dlsite.SOURCE and session.signed_in and not session.state.remembered and not await confirm(
        shell.page, tr("Disable DLsite Play?", "关闭 DLsite Play？", "DLsite Play を無効にしますか？"),
        tr("This sign-in is not kept on this device: you will have to sign in again.",
           "本次登录未保存在此设备，重新启用后需要再次登录。",
           "このログインは端末に保存されていないため、再度有効にしたときはログインが必要です。"),
        confirm_label=tr("Disable", "关闭", "無効にする")):
        return False
    setattr(app_config, site.opt_in, False)
    playing = providers.media_site(str(shell.state.mini.get("video_id", "")))
    if playing is not None and playing.provider == provider:
        shell.stop_mini()
    if provider == hanime1.SOURCE:
        shell.disable_hanime()
        if app_config.search_default_source == hanime1.SOURCE:
            sv.set_search_source(providers.IWARA)
    leave(shell, site)
    if provider == asmr.SOURCE:
        shell.asmr_home.close()
        session.close()  # a remembered sign-in comes back when the site does
        shell.works.clear(asmr.SOURCE)
        shell.audio.stop_online(asmr.SOURCE)
    elif provider == dlsite.SOURCE:
        session.turned_off()
    return True
