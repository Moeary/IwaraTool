"""IwaraTool — entry point.

    pixi run start
    pixi run web            # web server mode (app/server): http://127.0.0.1:8550

Web server mode:

    --web              serve the interface to browsers instead of opening a window
    --host ADDRESS     listen address (IWARATOOL_WEB_HOST, default 127.0.0.1)
    --port PORT        port (IWARATOOL_WEB_PORT, default 8550)

Development options:

    --viewport WxH     start with this window size (simulates phones and tablets)
    --route PATH       open this route first (``/settings/account``)
    --theme MODE       auto / light / dark for this run only
    --lang LANG        zh / en / ja (saved: point IWARATOOL_DATA_DIR elsewhere for checks)
    --shot FILE.png    save a screenshot after start-up and quit
    --account          open the account panel (for screenshots)
    --drawer           open the phone navigation drawer (for screenshots)
    --demo             offline made-up Iwara in a throw-away data folder (scripts/tools/demo_fixture.py)
    --platform NAME    behave as android / ios (the phone build's pages and settings, 8.3)
"""
import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

if sys.platform == "emscripten":
    # The WebAssembly page (flet build web): Python inside the browser, see app/browser.
    from app.browser.boot import start as start_in_browser

    start_in_browser()
    raise SystemExit(0)

from app.ui.runner import prepare_environment, run

WEB = "--web" in sys.argv or os.environ.get("IWARATOOL_WEB") == "1"
if WEB:
    # Before app.ui is imported: capabilities read it (app/server sets it again when it builds the app).
    os.environ["IWARATOOL_HOST"] = "server"

# Before the rest of ``app`` is imported (the core reads these at import time).
prepare_environment(Path(__file__).resolve().parent)

if "--platform" in sys.argv[:-1]:
    # Dev runs only: app/ui/platform/capabilities.py reads this.
    os.environ["IWARATOOL_PLATFORM"] = sys.argv[sys.argv.index("--platform") + 1].lower()

if "--demo" in sys.argv:
    # Made-up offline Iwara and a throw-away data folder (scripts/tools/demo_fixture.py).
    sys.path.insert(0, str(Path(__file__).resolve().parent / "scripts" / "tools"))
    import demo_fixture  # noqa: E402
    import demo_translation  # noqa: E402

    _lang = sys.argv[sys.argv.index("--lang") + 1] if "--lang" in sys.argv else "zh"
    demo_fixture.install(language={"zh": "zh_CN", "ja": "ja_JP"}.get(_lang, "en_US"))
    demo_translation.install()

from app import startup  # noqa: E402

# From here on a start that fails, or never ends, says why in the log.
startup.open_log()
if not WEB:
    startup.watch()

with startup.recorded("Loading the app"):
    from app import bootstrap

    # A restore staged in Settings must land before app.config opens any file: importing it reads config.ini.
    bootstrap.restore_pending_backup()

    import flet as ft

    from app.paths import app_data_dir
    from app.ui import routes
    from app.ui.app import mount
    from app.ui.lifecycle import shutdown, start_app, tell_failed_restore
    from app.version import __version__

startup.step("the app is loaded")

# Smoke test: ``--smoke-test`` or IWARATOOL_SMOKE_TEST=1 (packaged apps may not
# pass arguments). With IWARATOOL_SMOKE_REPORT set, a JSON report is written there.
SMOKE_TEST = "--smoke-test" in sys.argv or os.environ.get("IWARATOOL_SMOKE_TEST") == "1"


def write_smoke_report(page: ft.Page, extra: dict | None = None) -> None:
    target = os.environ.get("IWARATOOL_SMOKE_REPORT")
    if not target:
        return
    report = {
        "version": __version__,
        "python": sys.version.split()[0],
        "platform": str(page.platform.value if page.platform else ""),
        "packaged": bool(os.environ.get("FLET_PLATFORM")),
        "data_dir": str(app_data_dir()),
        "flet_storage": os.environ.get("FLET_APP_STORAGE_DATA", ""),
        "bootstrap": "prepared",
        **(extra or {}),
    }
    Path(target).write_text(json.dumps(report, indent=2), encoding="utf-8")


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--smoke-test", action="store_true")
    parser.add_argument("--viewport", default="")
    parser.add_argument("--route", default="")
    parser.add_argument("--theme", choices=("auto", "light", "dark"), default="")
    parser.add_argument("--lang", choices=("zh", "en", "ja"), default="")
    parser.add_argument("--shot", type=Path)
    parser.add_argument("--account", action="store_true")
    parser.add_argument("--drawer", action="store_true")
    parser.add_argument("--demo", action="store_true")
    parser.add_argument("--platform", choices=("android", "ios", "macos", "windows", "linux"), default="")
    parser.add_argument("--wait", type=float, default=1.5, help="seconds before --shot")
    parser.add_argument("--web", action="store_true")
    args, _unknown = parser.parse_known_args(argv)  # packaged runs may add their own
    if args.shot:
        args.shot = args.shot.resolve()  # the runner changes the working directory
    return args


ARGS = parse_args(sys.argv[1:])


def viewport(text: str) -> tuple[int, int] | None:
    try:
        width, height = (int(v) for v in text.lower().split("x"))
    except ValueError:
        return None
    return width, height


async def take_shot(page: ft.Page, target: Path) -> None:
    await asyncio.sleep(ARGS.wait)  # let fonts, layout, the first resize (and demo work) settle
    data = await page.take_screenshot(pixel_ratio=1)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    print(f"saved {target}", flush=True)
    await shutdown(page)


async def web_main(page: ft.Page) -> None:
    """One browser tab in server mode: the services already run (app/server/app.py)."""
    from app.ui.stores.app_state import unregister_shell

    page.title = "IwaraTool"
    page.padding = 0
    shell = mount(page, theme_override=ARGS.theme)
    if ARGS.route:
        shell.open(ARGS.route)
    await start_app(page)

    def closed(_event=None) -> None:
        from app.ui.components.player import forget_page

        unregister_shell(shell)
        forget_page(page)
        try:
            shell.close()
        except Exception:
            pass

    page.on_close = closed
    await shell.refresh_badges()
    await shell.tasks.reload()
    tell_failed_restore(page)


async def main(page: ft.Page) -> None:
    startup.step("the client is connected")
    page.title = "IwaraTool"
    if sys.platform == "win32" and not os.environ.get("FLET_PLATFORM"):
        page.window.icon = str(Path(__file__).resolve().parent / "app/icon.ico")
    page.padding = 0
    page.window.min_width, page.window.min_height = 320, 560
    size = viewport(ARGS.viewport) or (1280, 800)
    page.window.min_width = min(page.window.min_width, size[0])
    page.window.min_height = min(page.window.min_height, size[1])
    page.window.width, page.window.height = size
    page.enable_screenshots = bool(ARGS.shot)
    if ARGS.lang:
        from app.presentation.preferences import set_language

        set_language(ARGS.lang)
    shell = mount(page, theme_override=ARGS.theme)
    if ARGS.route:
        route = routes.parse(ARGS.route)
        if route.is_root:
            shell.select(route.destination)  # a start page, not a step Back returns from
        else:
            shell.open(ARGS.route)
    if ARGS.account:
        shell.open_account()
    if ARGS.drawer:
        shell.open_drawer()
    startup.window_up()
    # The smoke test only prepares (no task resume, no timed network checks).
    services = not (SMOKE_TEST or ARGS.shot) or ARGS.demo
    await start_app(page, services=services)
    if SMOKE_TEST:
        extra = None
        if os.environ.get("IWARATOOL_SMOKE_DESKTOP") == "1" and shell.caps.desktop:
            from app.ui import desktop_check

            extra = {"desktop": await desktop_check.run(page)}
        write_smoke_report(page, extra)
        await shutdown(page)
        return
    await shell.refresh_badges()
    await shell.tasks.reload()
    tell_failed_restore(page)
    if services:
        page.run_task(shell.restore_login)
    if services and not ARGS.demo and shell.caps.desktop:
        from app.ui.services.classic_import import offer_classic_import

        page.run_task(offer_classic_import, page)  # once: data of v1.2 or earlier was found elsewhere
    if ARGS.demo:
        import demo_play  # scripts/tools, on sys.path in demo runs

        await demo_play.play(shell, ARGS.route)
    if ARGS.shot:
        await take_shot(page, ARGS.shot)


if __name__ == "__main__":
    with startup.recorded("Running the app"):
        if WEB:
            from app.server import settings as server_settings
            from app.server.app import serve

            serve(web_main, server_settings.parse(sys.argv[1:]))
        else:
            run(main)
