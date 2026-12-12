"""Connect to a NAS, import records and manage paired devices."""
from __future__ import annotations

import asyncio

import flet as ft

from ....i18n import tr
from ....logging_setup import get_logger
from ...icons import AppIcon
from ...services.dialogs import confirm
from ...services.notify import notice
from ...stores.app_state import use_shell
from ...theme import text_style
from ...tokens import TYPE, Space
from .common import shared_title
from .rows import buttons, card, hint, use_refresh

logger = get_logger(__name__)


@ft.component
def NasCard():
    """Hand downloads and the library to an IwaraTool server (core/remote), or take them back."""
    from ....core.remote import connection as nas
    from ....core.remote.client import RemoteError

    shell = use_shell()
    page = shell.page
    url, set_url = ft.use_state("")
    password, set_password = ft.use_state("")
    busy, set_busy = ft.use_state(False)
    error, set_error = ft.use_state("")
    _shown_name, set_shown_name = ft.use_state("")
    backend = nas.backend()

    async def refresh_name() -> None:
        # Renamed on the NAS (IWARATOOL_WEB_NAME) since pairing: show the name it gives now.
        if nas.backend() is None:
            return
        try:
            found = await asyncio.to_thread(nas.refresh_info)
        except RemoteError:
            return
        if found is not None:
            set_shown_name(found.name)

    ft.use_effect(lambda: page.run_task(refresh_name), [shell.state.nas])

    async def connect(_e=None) -> None:
        if not url.strip() or busy:
            return
        set_busy(True)
        set_error("")
        try:
            found = await asyncio.to_thread(nas.connect, url, password)
        except RemoteError as exc:
            set_error(str(exc))
            return
        finally:
            set_busy(False)
        set_password("")
        if shell.caps.wasm:
            from ....browser.boot import reload

            await reload(page)  # the demo gives way to the NAS's real data
            return
        await shell.use_downloads_backend()
        notice(page, "success", tr("Connected to the NAS", "已连接 NAS", "NAS に接続しました"),
               tr(f"Downloads now go to {found.name or found.url}.", f"下载将交给 {found.name or found.url}。",
                  f"ダウンロードは {found.name or found.url} が行います。"))

    async def disconnect(_e=None) -> None:
        if not await confirm(page, tr("Leave the NAS", "断开 NAS", "NAS から切断"),
                             tr("Downloads and the library go back to this device. The NAS keeps its files and tasks.",
                                "下载与资料库将回到本机。NAS 上的文件与任务保持不变。",
                                "ダウンロードとライブラリはこの端末に戻ります。NAS のファイルとタスクはそのまま残ります。"),
                             confirm_label=tr("Disconnect", "断开", "切断")):
            return
        # Removals waiting for Undo, while the NAS still accepts this device (not waiting long for one that is down).
        if not await shell.library.commit_pending(timeout=10):
            notice(page, "warning", tr("Removal not confirmed", "删除未确认", "削除を確認できませんでした"),
                   tr("The NAS did not confirm deleting the library records just removed; check its library.",
                      "NAS 未确认删除刚移除的资料库记录，请到 NAS 的资料库中核对。",
                      "削除したライブラリの記録について NAS から確認が得られませんでした。NAS のライブラリを確認してください。"),
                   duration_ms=8000)
        await asyncio.to_thread(nas.disconnect)
        if shell.caps.wasm:
            from ....browser.boot import reload

            await reload(page)  # back to the demo
            return
        await shell.use_downloads_backend()

    async def import_library(_e=None) -> None:
        from ....core.download.manager import download_manager
        from ....core.remote import library_import
        from .library_import import choose_records

        manager = nas.active()
        if manager is None or backend is None or backend != nas.backend():
            return
        records = await asyncio.to_thread(library_import.local_records, download_manager.history)
        if not records:
            notice(page, "info", tr("Nothing to import", "没有可导入的记录", "取り込む記録がありません"),
                   tr("This device's library is empty.", "本机资料库是空的。", "この端末のライブラリは空です。"))
            return
        set_busy(True)
        try:
            records = await choose_records(page, manager, backend.name or backend.url, records)
            if not records:
                return
            if manager is not nas.active():
                notice(page, "warning", tr("The NAS changed. Import cancelled.", "NAS 连接已变更，已取消导入。",
                                           "NAS の接続先が変わったため、取り込みを中止しました。"))
                return
            found = await asyncio.to_thread(library_import.send, manager, records)
        except RemoteError as exc:
            notice(page, "error", tr("Import failed", "导入失败", "取り込みに失敗しました"), str(exc))
            return
        finally:
            set_busy(False)
        shell.library.request_reload()
        added, already, missing = found["added"], found["already"], found["missing"]
        skipped, conflicts = found.get("unsupported", 0), found.get("conflicts", 0)
        message = tr(f"{added} added, {already} already on the NAS, {missing} without a file on the NAS.",
                     f"新增 {added} 条，NAS 上已有 {already} 条，{missing} 条在 NAS 上找不到文件。",
                     f"追加 {added} 件、NAS に既存 {already} 件、NAS にファイルがない {missing} 件。")
        if skipped:
            message += tr(f" Skipped {skipped} Hanime1 records. Update the NAS and enable Hanime1 on both devices.",
                          f"跳过了 {skipped} 条 Hanime1 记录，请升级 NAS 端并在两端启用 Hanime1。",
                          f"Hanime1 の {skipped} 件を除外しました。NAS を更新し、両方で Hanime1 を有効にしてください。")
        if conflicts:
            message += tr(f" Skipped {conflicts} conflicting files. Keep the site and ID in the filename.",
                          f"跳过了 {conflicts} 条无法确认归属的记录，请检查文件名中的站点和编号。",
                          f"一致しない {conflicts} 件を除外しました。ファイル名のサイト名と ID を確認してください。")
        level = "warning" if skipped or conflicts else "success" if added else "info"
        notice(page, level, tr("Library imported", "资料库已导入", "ライブラリを取り込みました"), message)

    title = shared_title(tr("IwaraTool on a NAS", "NAS 上的 IwaraTool", "NAS の IwaraTool"))
    if backend is not None:
        shown = backend.name or backend.url
        return card(page, title, [
            ft.Text(tr(f"Downloads and the library are on {shown} ({backend.url}).",
                       f"下载与资料库在 {shown}（{backend.url}）上。",
                       f"ダウンロードとライブラリは {shown}（{backend.url}）にあります。"),
                    style=text_style(TYPE.body), selectable=True),
            hint(page, tr("The NAS downloads with its own rules, quality and file names; change them in its web "
                          "interface. Subscriptions, search and settings stay on this device, but what they mark as "
                          "downloaded is what the NAS has.",
                          "NAS 按它自己的规则、画质与命名下载，可在 NAS 的网页界面中修改；订阅、搜索与设置仍保存在本机，"
                          "但其中的“已下载”标记按 NAS 上的记录显示。",
                          "NAS は自身のルール・画質・ファイル名で保存します（NAS の Web 画面で変更）。購読・検索・設定はこの端末に"
                          "残りますが、「保存済み」の表示は NAS の記録に従います。")),
            None if shell.caps.wasm else hint(page, tr(
                "Videos this device downloaded before stay in its own library. Copy their files to the NAS and "
                "import the library to see them there too.",
                "本机以前下载的视频仍留在本机资料库中。把文件拷到 NAS 后导入资料库，NAS 上也能看到它们。",
                "この端末で以前に保存した動画は端末のライブラリに残ります。ファイルを NAS にコピーしてライブラリを取り込むと、"
                "NAS でも見られます。")),
            buttons(
                ft.OutlinedButton(content=tr("Open its web interface", "打开网页界面", "Web 画面を開く"), icon=AppIcon.SERVER,
                                  on_click=lambda _e: page.run_task(ft.UrlLauncher().launch_url, backend.url)),
                None if shell.caps.wasm else ft.OutlinedButton(
                    content=tr("Import this device's library", "导入本机资料库", "端末のライブラリを取り込む"),
                    icon=AppIcon.UPLOAD, disabled=busy, on_click=import_library),
                ft.OutlinedButton(content=tr("Disconnect", "断开", "切断"), icon=AppIcon.SIGN_OUT, on_click=disconnect),
            ),
        ])
    if shell.caps.wasm:
        intro = tr("This page shows a made-up demo. Connect your own IwaraTool server (the Docker image) to sign in "
                   "to Iwara, watch, and download to the NAS. The browser reaches it only at an HTTPS address that "
                   "lets this site in (IWARATOOL_WEB_ALLOWED_ORIGINS).",
                   "此页面目前显示虚构的演示数据。连接你自己的 IwaraTool 服务器（Docker 镜像）后，即可登录 Iwara、观看视频并下载到 NAS。"
                   "浏览器只能通过 HTTPS 地址访问它，且服务器需允许本网站（IWARATOOL_WEB_ALLOWED_ORIGINS）。",
                   "このページは架空のデモを表示しています。自分の IwaraTool サーバー（Docker イメージ）に接続すると、Iwara に"
                   "ログインして視聴し、NAS に保存できます。ブラウザーからは、このサイトを許可した HTTPS アドレスでのみ接続できます"
                   "（IWARATOOL_WEB_ALLOWED_ORIGINS）。")
    else:
        intro = ""
    return card(page, title, [
        hint(page, intro) if intro else None,
        None if intro else hint(page, tr("Run IwaraTool's Docker image on a NAS or server and this device hands it the downloads: "
                      "it keeps downloading while this device sleeps, and the library plays from the NAS.",
                      "在 NAS 或服务器上运行 IwaraTool 的 Docker 镜像后，本机可以把下载交给它：本机休眠时也继续下载，"
                      "资料库直接播放 NAS 上的文件。",
                      "NAS やサーバーで IwaraTool の Docker イメージを動かすと、この端末はダウンロードを任せられます。"
                      "端末がスリープしても保存が続き、ライブラリは NAS のファイルを再生します。")),
        ft.TextField(value=url, dense=True, label=tr("Address", "地址", "アドレス"),
                     hint_text="https://nas.example.com" if shell.caps.wasm else "http://192.168.1.10:8550",
                     on_change=lambda e: set_url(e.control.value or ""), on_submit=connect, disabled=busy),
        ft.TextField(value=password, dense=True, label=tr("Access password", "访问口令", "アクセスパスワード"),
                     password=True, can_reveal_password=True, on_change=lambda e: set_password(e.control.value or ""),
                     on_submit=connect, disabled=busy, error=error or None),
        buttons(ft.FilledButton(content=tr("Connect", "连接", "接続"), icon=AppIcon.SERVER,
                                disabled=busy or not url.strip(), on_click=connect)),
    ])


def _when(stamp: float) -> str:
    import time

    return time.strftime("%Y-%m-%d %H:%M", time.localtime(stamp)) if stamp else "—"


@ft.component
def PairedDevicesCard():
    """Server mode: the apps that hand their downloads to this server, each removable on its own."""
    from ....server import devices as paired

    shell = use_shell()
    page = shell.page
    _tick, refresh = use_refresh()
    registry = paired.current()
    title = tr("Paired devices", "已配对的设备", "ペアリング済みの端末")
    if registry is None:
        return card(page, title, [hint(page, tr(
            "Without an access password (IWARATOOL_WEB_PASSWORD) any app on this machine may connect; "
            "set one to pair devices from the network and manage them here.",
            "未设置访问口令（IWARATOOL_WEB_PASSWORD）时，本机上的任何应用都能连接；设置口令后才能从局域网配对设备，并在这里管理。",
            "アクセスパスワード（IWARATOOL_WEB_PASSWORD）がない間は、このマシン上のどのアプリも接続できます。"
            "設定するとネットワークから端末をペアリングし、ここで管理できます。"))])

    async def remove(device) -> None:
        if not await confirm(page, tr("Remove the device", "移除设备", "端末を削除"),
                             tr(f"{device.name or '?'} can no longer use this server until it connects again with the password.",
                                f"「{device.name or '?'}」将无法再使用此服务器，除非用访问口令重新连接。",
                                f"「{device.name or '?'}」は、パスワードで接続し直すまでこのサーバーを使えなくなります。"),
                             confirm_label=tr("Remove", "移除", "削除")):
            return
        try:
            registry.remove(device.id)
        except OSError:
            logger.exception("Removing a paired device was not saved")
            notice(page, "warning", tr("Not saved", "未能保存", "保存できませんでした"),
                   tr("The device is signed out now, but the list could not be written: it may get in again after "
                      "the server restarts. Check the data folder's free space and permissions.",
                      "该设备已立即退出，但名单未能写入磁盘：服务器重启后它可能恢复访问。请检查数据目录的剩余空间与权限。",
                      "端末は今すぐサインアウトしましたが、一覧を書き込めませんでした。サーバーの再起動後に再び接続できる"
                      "可能性があります。データフォルダーの空き容量と権限を確認してください。"), duration_ms=10000)
        refresh()

    found = registry.list()
    rows: list[ft.Control | None] = [hint(page, tr(
        "Desktop and Android apps (and the WebAssembly page) connected under Settings → Downloads. Removing one "
        "signs only that device out; changing the access password signs out all of them.",
        "在「设置 → 下载」中连接到此服务器的桌面版、安卓版（以及 WebAssembly 页面）。移除只会让该设备退出；更改访问口令会让所有设备退出。",
        "設定 → ダウンロード でこのサーバーに接続したデスクトップ版・Android 版（と WebAssembly ページ）。削除するとその端末だけが"
        "サインアウトし、パスワードを変えるとすべての端末がサインアウトします。"))]
    if not found:
        rows.append(hint(page, tr("No device is paired yet.", "还没有配对的设备。", "ペアリング済みの端末はまだありません。")))
    for device in found:
        detail = tr(f"Paired {_when(device.paired_at)} · last seen {_when(device.last_seen)}",
                    f"配对于 {_when(device.paired_at)} · 最近使用 {_when(device.last_seen)}",
                    f"ペアリング {_when(device.paired_at)} · 最終利用 {_when(device.last_seen)}")
        if device.address:
            detail += f" · {device.address}"
        rows.append(ft.Row(spacing=Space.MD, vertical_alignment=ft.CrossAxisAlignment.CENTER, controls=[
            ft.Column(spacing=Space.XXS, expand=True, controls=[
                ft.Text(device.name or "?", style=text_style(TYPE.body)), hint(page, detail)]),
            ft.IconButton(icon=AppIcon.DELETE, tooltip=tr("Remove", "移除", "削除"),
                          on_click=lambda _e, d=device: page.run_task(remove, d)),
        ]))
    return card(page, title, rows)
