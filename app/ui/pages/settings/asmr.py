"""ASMR.one: enable it, pick a mirror (or a self-hosted Kikoeru server), and what a work's download takes."""
from __future__ import annotations

import asyncio

import flet as ft

from ....config import app_config
from ....core import asmr
from ....core.asmr import files as asmr_files
from ....core.asmr import tree as asmr_tree
from ....i18n import tr
from ...icons import AppIcon
from ...services.notify import notice
from ...stores.app_state import use_shell
from .common import is_compact
from .rows import buttons, card, dropdown, hint, row, switch_row, text_field, use_refresh

AUTO = ""


def title() -> str:
    return tr("ASMR.one audio works", "ASMR.one 音声", "ASMR.one 音声作品")


@ft.component
def AsmrCard():
    shell = use_shell()
    page = shell.page
    tick, refresh = use_refresh()
    timings, set_timings = ft.use_state({})
    busy, set_busy = ft.use_state(False)
    compact = is_compact(shell)

    def put(name: str, value) -> None:
        setattr(app_config, name, value)
        refresh()

    def enable(value: bool) -> None:
        app_config.asmr_enabled = bool(value)
        if not value:
            if shell.state.asmr:
                from ....core import providers
                from ....presentation import preferences

                shell.set_site(providers.for_provider(providers.IWARA, preferences.current_site()).key)
            shell.asmr_home.close()
            shell.asmr_account.close()  # a remembered sign-in comes back when the site does
            shell.works.clear(asmr.SOURCE)
            shell.audio.stop_online(asmr.SOURCE)
        refresh()

    def switched() -> None:
        """Another server: nothing of the last one (its lists, account, open works) stays."""
        from ....core.asmr import client

        client.clear_cache()
        shell.asmr_account.close()
        shell.works.clear(asmr.SOURCE)
        shell.asmr_home.rebuild()
        shell.audio.stop_online(asmr.SOURCE)
        page.run_task(shell.search.server_changed)
        if shell.state.asmr:
            page.run_task(shell.asmr_account.restore)

    def set_mirror(value: str) -> None:
        was = asmr.custom_server()
        put("asmr_api_base", value)
        if asmr.custom_server() != was:
            switched()
        else:
            from ....core.asmr import client

            client.clear_cache()

    def set_server(text: str) -> None:
        address = asmr.server_address(text)
        if text.strip() and not address:
            notice(page, "warning", tr("Not a server address", "服务器地址无效", "サーバーのアドレスではありません"),
                   tr("Enter it as http://host:port or https://host.", "请填写 http://主机:端口 或 https://主机 形式的地址。",
                      "http://ホスト:ポート または https://ホスト の形で入力してください。"))
            refresh()
            return
        if address == asmr.server_address(app_config.asmr_custom_server):
            return
        was = asmr.custom_server()
        put("asmr_custom_server", address)
        if asmr.custom_server() != was:
            switched()

    async def test_server() -> None:
        from ....core.asmr import client

        set_busy(True)
        try:
            took = await asyncio.to_thread(client.ping, app_config.asmr_custom_server, server=True)
            notice(page, "success", tr("The server answers", "服务器可以连接", "サーバーに接続できます"), f"{took * 1000:.0f} ms")
        except asmr.AsmrError as exc:
            notice(page, "error", tr("Cannot reach the server", "无法连接服务器", "サーバーに接続できません"), str(exc))
        finally:
            set_busy(False)

    async def test_mirrors() -> None:
        from ....core.asmr import client

        set_busy(True)

        def probe(base: str) -> str:
            try:
                return f"{client.ping(base) * 1000:.0f} ms"
            except asmr.AsmrError as exc:
                return str(exc)

        results = await asyncio.gather(*(asyncio.to_thread(probe, base) for base in asmr.MIRRORS))
        set_timings(dict(zip(asmr.MIRRORS, results)))
        set_busy(False)

    def set_formats(text: str) -> None:
        order = asmr_tree.format_order(text)
        put("asmr_format_order", ",".join(order))

    def set_template(text: str) -> None:
        put("asmr_folder_template", text.strip() or asmr_files.DEFAULT_FOLDER_TEMPLATE)
        if asmr_files.folder_template() != app_config.asmr_folder_template.strip().replace("\\", "/"):
            notice(page, "warning", tr("Folder template reset", "目录模板已还原", "フォルダー名テンプレートを戻しました"),
                   tr("Use a relative path below the download folder.", "请使用下载目录下的相对路径。",
                      "保存先の下の相対パスを指定してください。"))
            put("asmr_folder_template", asmr_files.DEFAULT_FOLDER_TEMPLATE)

    enabled = asmr.enabled()
    rows: list[ft.Control | None] = [switch_row(
        page, tr("Enable ASMR.one", "启用 ASMR.one", "ASMR.one を有効にする"), enabled, enable,
        help=tr("Browse, play and download audio works (voice dramas, ASMR). Selecting it in the site menu also "
                "enables it. It follows the content filter.",
                "浏览、播放和下载音声作品（ASMR、广播剧）。在站点菜单中选择它也会启用；分级跟随当前设置。",
                "音声作品（ASMR・ボイスドラマ）を閲覧・再生・ダウンロードします。サイトメニューで選んでも有効になり、"
                "コンテンツ区分に従います。"))]
    if enabled:
        mirrors = [(AUTO, tr("Automatic (fastest that answers)", "自动（使用可用的镜像）", "自動（応答するミラー）"))]
        configured = str(app_config.asmr_api_base or "")
        mirrors += [(base, base.removeprefix("https://") + (f" · {timings[base]}" if base in timings else ""))
                    for base in asmr.MIRRORS]
        mirrors.append((asmr.CUSTOM, tr("Self-hosted Kikoeru server", "自建 Kikoeru 服务器", "自前の Kikoeru サーバー")))
        if configured not in dict(mirrors):
            configured = AUTO  # an address set by hand in an older version: back to Automatic
        own = configured == asmr.CUSTOM
        formats = ", ".join(asmr_tree.format_order())
        rows += [
            row(page, tr("Server", "服务器", "サーバー"), dropdown(configured, mirrors, set_mirror, width=220),
                help=tr("Automatic tries each mirror in turn and keeps the one that answers. A self-hosted Kikoeru "
                        "server takes ASMR.one's place: its works, files and account, without ASMR.one's "
                        "recommendations, similar works and playlists.",
                        "自动模式会依次尝试各镜像，并沿用能连上的那个。选择自建 Kikoeru 服务器后，浏览、播放、下载"
                        "和账号都改用该服务器；它没有 ASMR.one 的推荐、相似作品和歌单。",
                        "自動では各ミラーを順に試し、応答したものを使い続けます。自前の Kikoeru サーバーを選ぶと、閲覧・再生・"
                        "ダウンロード・アカウントはそのサーバーを使います。ASMR.one のおすすめ、似た作品、プレイリストはありません。"),
                compact=compact),
            row(page, tr("Server address", "服务器地址", "サーバーのアドレス"),
                text_field(str(app_config.asmr_custom_server or ""), set_server, width=220,
                           hint_text="http://192.168.1.10:8888", key=f"server:{tick}"),
                help=tr("Its address in a browser; a link to one of its pages works too.",
                        "即在浏览器中打开它的地址；粘贴它任一页面的链接也可以。",
                        "ブラウザーで開くアドレスです。どのページのリンクでも構いません。"),
                compact=compact) if own else None,
            buttons(ft.OutlinedButton(content=tr("Test the server", "测试连接", "接続をテスト"), icon=AppIcon.SPEED,
                                      disabled=busy or not app_config.asmr_custom_server,
                                      on_click=lambda _e: page.run_task(test_server))) if own else
            buttons(ft.OutlinedButton(content=tr("Test mirrors", "测试镜像速度", "ミラーを測定"), icon=AppIcon.SPEED,
                                      disabled=busy, on_click=lambda _e: page.run_task(test_mirrors))),
            row(page, tr("Preferred formats", "格式优先级", "形式の優先順位"),
                text_field(formats, set_formats, width=220, key=f"formats:{tick}"),
                help=tr("When a work offers several formats of the same track, Play and the recommended selection "
                        "take the first one listed here.",
                        "作品同一音轨有多种格式时，播放与推荐选择取此处靠前的那种。",
                        "同じトラックに複数の形式があるとき、再生とおすすめの選択はここで先にある形式を使います。"),
                compact=compact),
            switch_row(page, tr("Also download subtitles", "同时下载字幕", "字幕もダウンロード"),
                       bool(app_config.asmr_download_subtitles), lambda v: put("asmr_download_subtitles", v)),
            switch_row(page, tr("Also download texts", "同时下载文本", "テキストもダウンロード"),
                       bool(app_config.asmr_download_texts), lambda v: put("asmr_download_texts", v)),
            switch_row(page, tr("Also download images", "同时下载图片", "画像もダウンロード"),
                       bool(app_config.asmr_download_images), lambda v: put("asmr_download_images", v)),
            row(page, tr("Work folder", "作品目录", "作品フォルダー"),
                text_field(asmr_files.folder_template(), set_template, width=220, key=f"template:{tick}"),
                help=tr("Below the download folder. {rjid}, {title}, {circle} and {cv} are replaced; the work's own "
                        "folders follow inside it.",
                        "位于下载目录下；{rjid}、{title}、{circle}、{cv} 会被替换，作品自带的文件夹结构放在其中。",
                        "保存先の下に作ります。{rjid}・{title}・{circle}・{cv} を置き換え、作品のフォルダー構成をその中に保ちます。"),
                compact=compact),
        ]
    elif not asmr.available():
        rows.append(hint(page, tr("Not available in the offline demo or the static WebAssembly page.",
                                  "离线演示和静态网页演示页不可用。",
                                  "オフラインデモと静的な WebAssembly ページでは使えません。")))
    return card(page, title(), rows)
