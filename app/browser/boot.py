"""Start-up of the WebAssembly page (``main.py`` hands over here under Pyodide)."""
from __future__ import annotations

import asyncio
import os
import sys

DATA_DIR = "/iwaratool/data"
DOWNLOAD_DIR = "/iwaratool/downloads"  # never written: downloads are not offered in the browser
# Pages that need files: left out of the navigation and refused as routes.
HIDDEN_DESTINATIONS = ("downloads", "library", "rules", "repair", "tools")
# Settings cards about downloads, the proxy, ffmpeg, the window or background work.
HIDDEN_CARDS = ("quality", "behavior", "concurrency", "download_policy", "aria2", "download_dir", "maintenance",
                "proxy", "ffmpeg", "window", "cover_performance", "subscription_automation")
EXTRA_PACKAGES = ["sqlite3", "ssl"]  # Pyodide ships them separately from the standard library


def start() -> None:
    """Set the browser host up and hand the page to ``boot`` (called at import of main.py)."""
    os.environ["IWARATOOL_HOST"] = "browser"
    os.environ["IWARATOOL_DATA_DIR"] = DATA_DIR
    os.environ["IWARATOOL_DOWNLOAD_DIR"] = DOWNLOAD_DIR
    import flet as ft

    ft.run(boot)


async def boot(page) -> None:
    import flet as ft
    import pyodide_js

    page.title = "IwaraTool"
    page.padding = 0
    page.controls.append(ft.Container(expand=True, alignment=ft.Alignment.CENTER, content=ft.ProgressRing()))
    page.update()
    await pyodide_js.loadPackage(EXTRA_PACKAGES)
    from . import relay, runtime, storage

    runtime.install()
    await storage.mount()
    await asyncio.to_thread(os.makedirs, DATA_DIR, exist_ok=True)
    config = relay.load()
    if not config.configured:
        config = await ask_for_relay(page)
        await storage.sync()
    page.controls.clear()
    page.update()
    await mount_app(page)


async def mount_app(page) -> None:
    import flet as ft

    from .. import bootstrap
    from ..presentation.settings import groups as settings_groups
    from ..ui import routes
    from ..ui.app import mount
    from . import storage

    routes.hide(HIDDEN_DESTINATIONS)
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


async def probe(config) -> str:
    """'' when the relay answers with Iwara's API, else what went wrong."""
    from pyodide.http import pyfetch

    from ..i18n import tr
    from . import relay

    headers = {relay.KEY_HEADER: config.key} if config.key else {}
    try:
        response = await pyfetch(relay.probe_url(config), headers=headers)
    except Exception as exc:  # network error, CORS refusal
        return tr(f"The relay cannot be reached ({exc}). Check the address and that it allows this site.",
                  f"无法连接中转（{exc}）。请检查地址，并确认它允许本网站访问。",
                  f"中継に接続できません（{exc}）。アドレスと、このサイトが許可されているか確認してください。")
    if response.status == 401:
        return tr("The relay refused the key.", "中转拒绝了这个密钥。", "中継がキーを拒否しました。")
    if response.status != 200:
        return tr(f"The relay answered HTTP {response.status} (Iwara may be blocking it).",
                  f"中转返回 HTTP {response.status}（可能被 Iwara 拦截）。",
                  f"中継が HTTP {response.status} を返しました（Iwara に拒否されている可能性があります）。")
    try:
        data = await response.json()
    except Exception:
        data = None
    if not isinstance(data, dict) or "results" not in data:
        return tr("The relay answered, but not with Iwara's API.", "中转有响应，但不是 Iwara 的接口数据。",
                  "中継は応答しましたが、Iwara の API ではありません。")
    return ""


async def ask_for_relay(page):
    """The first visit: where the relay is.  Returns the saved config."""
    import flet as ft

    from ..i18n import tr
    from . import relay

    loop = asyncio.get_running_loop()
    answer: asyncio.Future = loop.create_future()
    url_field = ft.TextField(label=tr("Relay address", "中转地址", "中継のアドレス"),
                             hint_text="https://iwaratool-relay.example.workers.dev", autofocus=True)
    key_field = ft.TextField(label=tr("Relay key", "中转密钥", "中継のキー"), password=True, can_reveal_password=True)
    status = ft.Text("", color=ft.Colors.ERROR)
    button = ft.FilledButton(content=tr("Connect", "连接", "接続"))

    async def connect(_event=None) -> None:
        config = relay.RelayConfig(relay.normalize_url(url_field.value or ""), (key_field.value or "").strip())
        if not config.url:
            status.value = tr("Enter the relay address.", "请填写中转地址。", "中継のアドレスを入力してください。")
            page.update()
            return
        button.disabled = True
        status.value = tr("Checking…", "正在检查…", "確認中…")
        status.color = None
        page.update()
        problem = await probe(config)
        button.disabled = False
        if problem:
            status.value = problem
            status.color = ft.Colors.ERROR
            page.update()
            return
        relay.save(config)
        if not answer.done():
            answer.set_result(config)

    button.on_click = connect
    url_field.on_submit = connect
    key_field.on_submit = connect
    guide = "https://github.com/Moeary/IwaraTool/blob/main/docs/guide/web.md"
    page.controls.clear()
    page.controls.append(ft.SafeArea(expand=True, content=ft.Container(
        expand=True, alignment=ft.Alignment.CENTER, padding=24,
        content=ft.Container(width=460, content=ft.Column(tight=True, spacing=14, controls=[
            ft.Text("IwaraTool", size=26, weight=ft.FontWeight.W_600),
            ft.Text(tr("This page runs IwaraTool inside your browser. Iwara accepts requests from other sites "
                       "only through a relay: your IwaraTool server (Docker) or a free Cloudflare Worker.",
                       "此页面在浏览器内运行 IwaraTool。Iwara 只接受来自其官网的跨站请求，因此需要经过一个中转："
                       "你的 IwaraTool 服务器（Docker），或一个免费的 Cloudflare Worker。",
                       "このページはブラウザー内で IwaraTool を動かします。Iwara は他サイトからの要求を受け付けないため、"
                       "中継（IwaraTool サーバー〈Docker〉か無料の Cloudflare Worker）が必要です。")),
            url_field, key_field,
            ft.Row(controls=[button, ft.TextButton(
                content=tr("How to set one up", "如何搭建", "設定方法"),
                on_click=lambda _e: page.run_task(ft.UrlLauncher().launch_url, guide))]),
            status,
            ft.Text(tr("Downloads, the library and the tools need the desktop app or the server; "
                       "this page browses, searches, follows and plays.",
                       "下载、资料库与工具需要桌面版或服务器版；此页面可浏览、搜索、订阅与播放。",
                       "ダウンロード・ライブラリ・ツールにはデスクトップ版かサーバー版が必要です。"
                       "このページでは閲覧・検索・購読・再生ができます。"), size=12, color=ft.Colors.ON_SURFACE_VARIANT),
        ])))))
    page.update()
    return await answer


def is_browser() -> bool:
    return sys.platform == "emscripten"
