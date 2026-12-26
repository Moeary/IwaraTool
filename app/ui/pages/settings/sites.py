"""The settings that belong to one site: its quality, where its downloads go, and turning it on.

Each site has its own page in Settings (Iwara, Hanime1, ASMR.one, Jellyfin, Emby) holding its account,
its qualities and its folder below the shared download folder; the shared pages keep what every site
uses (appearance, proxies, the download folder, concurrency, the NAS…).  A site that is off shows only
the card that turns it on.
"""
from __future__ import annotations

import asyncio
import os

import flet as ft

from ....config import app_config
from ....core import hanime1, mediaserver, providers
from ....core.download import paths
from ....core.playback import preview_stream
from ....i18n import tr
from ....presentation.settings import values as sv
from ....presentation.settings.texts import stext
from ...icons import AppIcon
from ...services import site_switches
from ...stores.app_state import use_shell
from .browsing import HomeLayoutCard
from .common import hanime_quality, hanime_subtitles, is_compact
from .rows import buttons, card, dropdown, hint, row, switch_row, text_field, use_refresh


def _folder_rows(shell, site: str, refresh, tick: int, *, follows_switch: bool) -> list[ft.Control]:
    """The site's folder below the download folder, and where its files land."""
    page = shell.page
    compact = is_compact(shell)
    name = paths.site_folder_name(site)

    def set_folder(text: str) -> None:
        cleaned = paths.clean_site_folder(text)
        setattr(app_config, f"site_folder_{site}", cleaned or paths.SITE_FOLDER_DEFAULTS[site])
        refresh()

    used = app_config.download_site_folders or not follows_switch
    root = str(app_config.download_dir or "")
    where = os.path.join(root, *name.split("/")) if used else root
    rows: list[ft.Control] = [
        row(page, tr("Folder for this site", "本站下载文件夹", "このサイトのフォルダー"),
            text_field(name, set_folder, width=200, hint_text=paths.SITE_FOLDER_DEFAULTS[site], key=f"folder:{site}:{tick}"),
            help=tr("Below the download folder (Settings → Downloads); a path such as Videos/Iwara works too.",
                    "位于下载目录（设置 → 下载）之下；也可以写成 视频/Iwara 这样的多级路径。",
                    "保存先（設定 → ダウンロード）の下です。動画/Iwara のような階層も使えます。"),
            compact=compact),
        hint(page, tr(f"Files are saved in {where}", f"文件保存在 {where}", f"保存先: {where}")),
    ]
    if follows_switch and not app_config.download_site_folders:
        rows.append(hint(page, tr("“A folder per site” is off in Settings → Downloads, so this folder is not used.",
                                  "“按网站分文件夹”已在 设置 → 下载 中关闭，此文件夹暂不使用。",
                                  "「サイトごとのフォルダー」が 設定 → ダウンロード でオフのため、このフォルダーは使われません。")))
    return rows


def site_switch(shell, key: str, label: str, *, help: str = "", disabled: bool = False) -> ft.Control:
    """The switch at the top of a site's page: the one of Manage sites (services/site_switches.py)."""
    site = providers.BROWSE_SITES[key]

    async def turn(value: bool) -> None:
        if not await site_switches.turn(shell, site, value):
            shell.state.sites_revision += 1  # refused: the switch goes back

    return switch_row(shell.page, label, site.enabled(), lambda value: shell.page.run_task(turn, value),
                      help=help, disabled=disabled)


def downloads_title() -> str:
    return tr("Quality and downloads", "画质与下载", "画質とダウンロード")


@ft.component
def IwaraMediaCard():
    shell = use_shell()
    page = shell.page
    tick, refresh = use_refresh()
    compact = is_compact(shell)

    def put(name: str, value) -> None:
        setattr(app_config, name, value)
        refresh()

    return card(page, downloads_title(), [
        row(page, stext("preferred_quality"),
            dropdown(app_config.preferred_quality, sv.quality_choices(), lambda v: (sv.set_quality(v), refresh()), width=200),
            help=stext("if_preferred_quality_is_unavailable_fallback"), compact=compact),
        row(page, stext("streaming_quality"), dropdown(
            preview_stream.preview_quality(), sv.quality_choices(streaming=True, logged_in=shell.state.logged_in),
            lambda v: put("preview_quality", v), width=200), help=stext("source_quality_needs_an_account"), compact=compact),
        *_folder_rows(shell, "iwara", refresh, tick, follows_switch=True),
    ])


@ft.component
def HanimeSiteCard():
    """Turning Hanime1 on or off (off signs out of it on this device), and which of its addresses to use."""
    shell = use_shell()
    page = shell.page
    _tick, refresh = use_refresh()
    results, set_results = ft.use_state(())
    busy, set_busy = ft.use_state(False)

    def choose(host: str) -> None:
        app_config.hanime1_address = "" if host == hanime1.ADDRESSES[0] else host
        refresh()

    async def test() -> None:
        from ....core.hanime1 import client

        def probe(host: str) -> tuple[str, str, bool]:
            try:
                return host, f"{client.ping(host) * 1000:.0f} ms", True
            except hanime1.HanimeError as exc:
                return host, str(exc), False

        set_busy(True)
        try:
            set_results(tuple(await asyncio.gather(*(asyncio.to_thread(probe, host) for host in hanime1.ADDRESSES))))
        finally:
            set_busy(False)

    rows = [site_switch(
        shell, hanime1.SOURCE, tr("Enable Hanime1 (18+)", "启用 Hanime1（18+）", "Hanime1 を有効にする（18+）"),
        help=tr("Adds it to the site menu. It is always 18+; the content filter chosen for the other sites stays.",
                "加入站点菜单。固定为 18+，不影响其他站点的分级。",
                "サイトメニューに追加します。常に 18+ で、他のサイトの区分には影響しません。"))]
    if hanime1.enabled():
        rows += [
            row(page, tr("Site address", "站点地址", "サイトのアドレス"),
                dropdown(hanime1.address(), [(host, host) for host in hanime1.ADDRESSES], choose, width=200),
                help=tr("The same films and accounts under each. hanimeone.me also lets Japanese IP addresses in. Choose the "
                        "other one if your network does not reach it; you stay signed in.",
                        "影片与账号都相同，hanimeone.me 不屏蔽日本 IP。当前网络打不开其中一个时可换另一个，登录不受影响。",
                        "動画もアカウントも共通で、hanimeone.me は日本の IP でもつながります。つながらないときは切り替えてください。"
                        "ログインはそのまま使えます。"),
                compact=is_compact(shell)),
            buttons(ft.OutlinedButton(content=tr("Test the addresses", "测试连接", "接続をテスト"), icon=AppIcon.SPEED,
                                      disabled=busy, on_click=lambda _e: page.run_task(test))),
            *(hint(page, tr(f"{host}: {said}", f"{host}：{said}", f"{host}: {said}"), danger=not works)
              for host, said, works in results),
        ]
    return card(page, "Hanime1", rows)


@ft.component
def HanimeMediaCard():
    shell = use_shell()
    tick, refresh = use_refresh()
    return card(shell.page, downloads_title(), [
        hanime_quality(shell, streaming=False, refresh=refresh),
        hanime_quality(shell, streaming=True, refresh=refresh),
        hanime_subtitles(shell, refresh=refresh),
        *_folder_rows(shell, hanime1.SOURCE, refresh, tick, follows_switch=True),
    ])


@ft.component
def HanimeHomeCard():
    return HomeLayoutCard(hanime1.SOURCE)


@ft.component
def MediaServerDownloadsCard(kind: str):
    shell = use_shell()
    tick, refresh = use_refresh()
    return card(shell.page, tr("Downloads", "下载", "ダウンロード"), [
        *_folder_rows(shell, kind, refresh, tick, follows_switch=False),
        hint(shell.page, tr("Inside it, each file keeps its series, album or folder name and its own file name.",
                            "其中每个文件按剧集、专辑或文件夹名分开，并保留原文件名。",
                            "その中で各ファイルはシリーズ・アルバム・フォルダー名ごとに分かれ、元のファイル名を保ちます。")),
    ])


@ft.component
def JellyfinCard():
    from .media_servers import MediaServerCard

    return MediaServerCard(mediaserver.JELLYFIN)


@ft.component
def EmbyCard():
    from .media_servers import MediaServerCard

    return MediaServerCard(mediaserver.EMBY)


@ft.component
def JellyfinDownloadsCard():
    return MediaServerDownloadsCard(mediaserver.JELLYFIN)


@ft.component
def EmbyDownloadsCard():
    return MediaServerDownloadsCard(mediaserver.EMBY)
