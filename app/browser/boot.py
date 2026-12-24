"""Start-up of the WebAssembly page (``main.py`` hands over here under Pyodide)."""
from __future__ import annotations

import asyncio
import os
import sys

DATA_DIR = "/iwaratool/data"  # kept in IndexedDB (storage.py)
DEMO_DATA_DIR = "/tmp/iwaratool-demo"  # the demo's settings, cache and subscriptions: gone with the tab
NAS_FILE = DATA_DIR + "/nas_backend.json"  # which NAS (core/remote/connection.py), kept in both
DOWNLOAD_DIR = "/iwaratool/downloads"  # never written: the NAS downloads
# Pages that need this device's files: left out of the navigation and refused as routes.
HIDDEN_DESTINATIONS = ("rules", "repair", "tools")
NAS_DESTINATIONS = ("downloads", "library")  # the NAS's, when one is connected
# Settings cards about this device's downloads, the proxy, ffmpeg, the window or background work.
HIDDEN_CARDS = ("quality", "behavior", "concurrency", "download_policy", "aria2", "download_dir", "maintenance",
                "proxy", "ffmpeg", "window", "cover_performance", "subscription_automation", "mcp", "translation")
EXTRA_PACKAGES = ["sqlite3", "ssl"]  # Pyodide ships them separately from the standard library


def start() -> None:
    """Set the browser host up and hand the page to ``boot`` (called at import of main.py)."""
    os.environ["IWARATOOL_HOST"] = "browser"
    os.environ["IWARATOOL_NAS_FILE"] = NAS_FILE
    os.environ["IWARATOOL_DOWNLOAD_DIR"] = DOWNLOAD_DIR
    import flet as ft

    ft.run(boot)


async def boot(page) -> None:
    """Storage first (it holds the NAS connection), then the demo or the NAS, then the interface."""
    import flet as ft
    import pyodide_js

    page.title = "IwaraTool"
    page.padding = 0
    page.controls.append(ft.Container(expand=True, alignment=ft.Alignment.CENTER, content=ft.ProgressRing()))
    page.update()
    await pyodide_js.loadPackage(EXTRA_PACKAGES)
    from . import runtime, storage

    runtime.install()
    await storage.mount()
    await asyncio.to_thread(os.makedirs, DATA_DIR, exist_ok=True)
    # Before anything reads the settings: the demo's made-up data never lands in the kept folder.
    nas = os.path.isfile(NAS_FILE)
    os.environ["IWARATOOL_DATA_DIR"] = DATA_DIR if nas else DEMO_DATA_DIR
    await asyncio.to_thread(os.makedirs, os.environ["IWARATOOL_DATA_DIR"], exist_ok=True)
    if not nas:
        from . import demo

        await pyodide_js.loadPackage(demo.PACKAGES)
        demo.install()
    page.controls.clear()
    page.update()
    await mount_app(page, nas=nas)


async def reload(page) -> None:
    """Start again (after connecting to or leaving a NAS: the demo and the NAS do not mix)."""
    import flet as ft

    from . import storage

    await storage.sync()
    await ft.UrlLauncher().launch_url("./", web_only_window_name="_self")


async def mount_app(page, *, nas: bool) -> None:
    import flet as ft

    from .. import bootstrap
    from ..presentation.settings import groups as settings_groups
    from ..ui import routes
    from ..ui.app import mount
    from . import storage

    routes.hide(HIDDEN_DESTINATIONS if nas else HIDDEN_DESTINATIONS + NAS_DESTINATIONS)
    settings_groups.hide_cards(HIDDEN_CARDS)
    await asyncio.to_thread(bootstrap.prepare, frontend="browser")
    shell = mount(page)

    async def on_lifecycle(event) -> None:
        if event.state in (ft.AppLifecycleState.HIDE, ft.AppLifecycleState.PAUSE, ft.AppLifecycleState.DETACH):
            await storage.sync()

    page.on_app_lifecycle_state_change = on_lifecycle
    page.run_task(storage.keep_saving)
    await shell.refresh_badges()
    page.run_task(shell.restore_login)
    if not nas:
        from ..i18n import tr
        from ..ui.services.notify import notice

        notice(page, "info", tr("Demo", "演示模式", "デモ"),
               tr("Made-up posts, offline. Connect your IwaraTool server to sign in and watch.",
                  "以下均为虚构的离线数据。连接你的 IwaraTool 服务器后即可登录并观看。",
                  "架空のオフラインデータです。IwaraTool サーバーに接続するとログインして視聴できます。"),
               action=tr("Connect", "连接", "接続"), duration_ms=20_000,
               on_action=lambda: shell.open(routes.route(routes.SETTINGS, "downloads")))


def is_browser() -> bool:
    return sys.platform == "emscripten"
