"""The settings that belong to one site: its quality, where its downloads go, and turning it on.

Each site has its own page in Settings (Iwara, Hanime1, ASMR.one, Jellyfin, Emby) holding its account,
its qualities and its folder below the shared download folder; the shared pages keep what every site
uses (appearance, proxies, the download folder, concurrency, the NAS…).
"""
from __future__ import annotations

import os

import flet as ft

from ....config import app_config
from ....core import hanime1, mediaserver
from ....core.download import paths
from ....core.playback import preview_stream
from ....i18n import tr
from ....presentation.settings import values as sv
from ....presentation.settings.texts import stext
from ...services.dialogs import confirm
from ...stores.app_state import use_shell
from .common import hanime_quality, is_compact
from .rows import card, dropdown, hint, row, switch_row, text_field, use_refresh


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
    """Turning Hanime1 on or off (off signs out of it on this device)."""
    shell = use_shell()
    page = shell.page
    _tick, refresh = use_refresh()

    async def enable(value: bool) -> None:
        session = shell.hanime_account
        if not value:
            if (session.signed_in or session.saved_login) and not await confirm(
                page, tr("Disable Hanime1?", "关闭 Hanime1？", "Hanime1 を無効にしますか？"),
                tr("This also signs you out of Hanime1 on this device. Downloads are kept.",
                   "将退出本机 Hanime1 登录。已下载的文件会保留。",
                   "この端末で Hanime1 からログアウトします。ダウンロード済みのファイルは残ります。"),
                confirm_label=tr("Disable and sign out", "关闭并退出", "無効にしてログアウト"),
            ):
                refresh()
                return
            await session.sign_out()
            app_config.hanime1_enabled = False
            shell.disable_hanime()
            if app_config.search_default_source == hanime1.SOURCE:
                sv.set_search_source("iwara")
        else:
            app_config.hanime1_enabled = True
        refresh()

    return card(page, "Hanime1", [switch_row(
        page, tr("Enable Hanime1 (18+)", "启用 Hanime1（18+）", "Hanime1 を有効にする（18+）"),
        hanime1.enabled(), lambda value: page.run_task(enable, value),
        help=tr("Selecting Hanime1 in the sidebar enables it. Iwara keeps its own content filter.",
                "侧栏选择 Hanime1 即可启用。Iwara 的分级会单独保留。",
                "サイドバーで Hanime1 を選ぶと有効になります。Iwara の区分は個別に保持されます。"))])


@ft.component
def HanimeMediaCard():
    shell = use_shell()
    tick, refresh = use_refresh()
    return card(shell.page, downloads_title(), [
        hanime_quality(shell, streaming=False, refresh=refresh, labelled=False),
        hanime_quality(shell, streaming=True, refresh=refresh, labelled=False),
        *_folder_rows(shell, hanime1.SOURCE, refresh, tick, follows_switch=True),
    ])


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
