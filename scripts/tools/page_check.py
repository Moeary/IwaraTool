"""Open every page of the offline demos, one after the other in one window, and name those that fail.

    pixi run pages                                             # as a phone, a tablet and a desktop
    pixi run pages -- --only 411x800 --lang en --out tmp/pages /library/played /settings

Where Flutter cannot lay a control out it draws a grey block, and says so to nobody: the play history was one on
phones for four releases.  The client reports it to Python (``app/ui/services/failures.py``), and so does a part
that Python cannot draw; this lists both.  ``--out`` keeps a picture of each page.

``main`` starts each demo at each size; ``visit`` runs in there, once the demo has its made-up lists and accounts.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SIZES = ("411x800", "800x1280", "960x411", "1280x800")
PHONE = 1000  # narrower than this: as the phone app
MARK = "PAGE "
WAITING = "/downloads/waiting/first"  # the demo's waiting batch, whatever its id


@dataclass(frozen=True)
class Demo:
    pages: tuple[str, ...]
    env: dict[str, str] = field(default_factory=dict)
    start: tuple[str, ...] = ("main.py", "--demo")


def _item(*parts) -> str:
    """An item of the made-up Jellyfin server (its ``_id``)."""
    return "/detail/video/jellyfin-" + hashlib.md5("/".join(map(str, parts)).encode()).hexdigest()


FILLED = {"IWARATOOL_DEMO_FILL": "1", "IWARATOOL_DEMO_LOGIN": "1", "IWARATOOL_DEMO_HISTORY": "1"}
DEMOS = {
    "iwara": Demo((
        "/home", "/home/hot_videos/trending", "/home/subscriptions/videos", "/subscriptions", "/subscriptions/1",
        "/subscriptions/bookmarks", "/subscriptions/likes", "/search", "/downloads", WAITING, "/downloads/log", "/library",
        "/library/demo030", "/library/played", "/library/temp", "/library/folders", "/rules", "/repair", "/tools",
        "/settings", *(f"/settings/{group}" for group in (
            "appearance", "browsing", "privacy", "network", "downloads", "storage", "search", "system", "shortcuts",
            "sites", "iwara", "about", "rows/iwara")),
        "/detail/video/demo001", "/detail/video/demo030", "/detail/image/img001", "/author/tsuki_anim"), FILLED),
    "guest": Demo((  # signed out, and nothing in any list
        "/home", "/home/gone/tab", "/subscriptions", "/subscriptions/bookmarks", "/subscriptions/likes", "/downloads",
        "/downloads/waiting/gone",
        "/library", "/library/played", "/repair")),
    "hanime1": Demo((
        "/home", "/subscriptions", "/subscriptions/saves", "/subscriptions/playlists", "/subscriptions/bookmarks",
        "/subscriptions/creators", "/search", "/library", "/library/played", "/settings/hanime1",
        "/settings/rows/hanime1", "/detail/video/hanime1-900000000000001"),
        {**FILLED, "IWARATOOL_DEMO_DUAL": "1", "IWARATOOL_DEMO_SITE": "hanime1"}),
    "asmr": Demo((
        "/home", "/subscriptions/bookmarks", "/subscriptions/creators", "/search", "/library", "/library/played",
        "/library/folders", "/settings/asmr", "/detail/video/asmr-900100"),
        {**FILLED, "IWARATOOL_DEMO_ASMR": "1", "IWARATOOL_DEMO_SITE": "asmr"}),
    "dlsite": Demo((
        "/home", "/subscriptions/bookmarks", "/subscriptions/creators", "/search", "/settings/dlsite",
        "/detail/video/dlsite-RJ01000001"),
        {"IWARATOOL_DEMO_STEP": "pages", "IWARATOOL_DEMO_FILL": "1"}, ("scripts/tools/demo_dlsite_play.py",)),
    "jellyfin": Demo((
        "/home", "/home/jellyfin_continue/resume", "/home/jellyfin_libraries/libraries", "/subscriptions/favorites",
        "/subscriptions/playlists", "/subscriptions/history", "/search", "/settings/jellyfin", "/settings/emby",
        "/settings/rows/jellyfin", _item("lib", "movies"), _item("movie", 0), _item("series", 0),
        _item("season", 0, 1), _item("folder", 0), _item("album", 0), _item("person", 0)),
        {"IWARATOOL_DEMO_STEP": "pages"}, ("scripts/tools/demo_media_server.py", "--app")),
}
# A picture that cannot be loaded is not a page that fails.
LOADING = re.compile(r"SocketException|HttpException|HTTP request failed|Failed to load|NetworkImage|Connection ")


def offered(shell, path: str) -> bool:
    """False for a page this device does not have (a desktop's keyboard shortcuts on a phone): another one shows."""
    from app.core import hanime1, providers
    from app.presentation.settings import groups
    from app.ui import routes

    place = routes.parse(path)
    if place.destination == routes.SETTINGS and place.parts[:1] == ("rows",):
        return place.parts[1:2] in [(site,) for site in (providers.IWARA, hanime1.SOURCE, *providers.MEDIA_SERVERS)]
    if place.destination == routes.SETTINGS and place.parts:
        return groups.find(place.parts[0], desktop=shell.state.layout.is_desktop) is not None
    return routes.allowed(path, desktop=shell.caps.desktop)


async def keep_some(shell) -> None:
    """The lists of this device: a few works of the home page, and who made them."""
    from app.core.asmr.search import follow_name

    local, home = shell.bookmarks.current, shell.homes[shell.state.provider]
    videos = [video for row in home.visible_rows() for video in row.items.values()][:6]
    await local.prepare()
    await local.change_many(tuple(videos), True)
    for name in dict.fromkeys(video.author_name for video in videos if video.author_name):
        await local.change(follow_name("circle", name) if shell.state.works else name, True)


async def visit(shell, fill=None) -> None:
    """In the demo: go through the pages of ``IWARATOOL_DEMO_PAGES`` and print what each of them reports.

    ``fill`` (a coroutine function) makes the demo's lists, with ``IWARATOOL_DEMO_FILL``.
    """
    import flet as ft

    from app.ui.lifecycle import shutdown
    from app.ui.services import failures

    page, out = shell.page, os.environ.get("IWARATOOL_DEMO_OUT", "")
    # Switching screenshots on starts the page's frame anew, and a notice on it at that moment never goes away.
    while page.pop_dialog() is not None:
        await asyncio.sleep(0.5)
    page.enable_screenshots = bool(out)
    drawn = asyncio.Event()
    probe = ft.Container(width=1, height=1, on_size_change=lambda _e: drawn.set())
    page.overlay.append(probe)
    page.update()

    async def draws() -> bool:
        """A frame is laid out: a window that is covered has none."""
        drawn.clear()
        probe.width = 3 - probe.width
        probe.update()
        try:
            await asyncio.wait_for(drawn.wait(), 8)
        except TimeoutError:
            return False
        return True

    await asyncio.sleep(3)  # the first page and its data
    if os.environ.get("IWARATOOL_DEMO_FILL"):
        if fill is not None:
            await fill()
        await keep_some(shell)
    for path in os.environ["IWARATOOL_DEMO_PAGES"].split():
        if not offered(shell, path):
            print(MARK + json.dumps({"page": path, "offered": False, "problems": []}), flush=True)
            continue
        failures.client_told.clear()
        failures.recent.clear()
        batch = (shell.downloads.manager.staged_batches() or [{}])[0].get("batch_id", "gone") if path == WAITING else ""
        shell.open(path.replace("first", batch) if batch else path)
        await asyncio.sleep(1.2)
        visible = await draws()
        if not visible:
            await page.window.to_front()
            await asyncio.sleep(1.2)
            visible = await draws()
        problems = ([text for text in (*failures.recent, *failures.client_told) if not LOADING.search(text)] if visible
                    else ["the window draws nothing: is it covered or minimized?"])
        print(MARK + json.dumps({"page": path, "offered": True, "problems": list(dict.fromkeys(problems))}), flush=True)
        if out:
            data = await page.take_screenshot(pixel_ratio=1)
            (Path(out) / f"{re.sub(r'[^a-z0-9]+', '-', path.lower()).strip('-')}.png").write_bytes(data)
    await shutdown(page)


def check(name: str, size: str, pages: tuple[str, ...], args: argparse.Namespace) -> list[str]:
    """The failures of one demo at one size, in words."""
    demo, phone = DEMOS[name], int(size.split("x")[0]) < PHONE
    command = [sys.executable, str(ROOT / demo.start[0]), *demo.start[1:], "--viewport", size, "--lang", args.lang,
               "--theme", args.theme, *(["--platform", "android"] if phone else [])]
    # A short folder: Flet's socket goes in there too, and the path of a socket is limited to some 100 characters.
    with tempfile.TemporaryDirectory(prefix="iwaratool-", dir=None if os.name == "nt" else "/tmp",
                                     ignore_cleanup_errors=True) as data:
        env = {**os.environ, **demo.env, **dict.fromkeys(("TMPDIR", "TEMP", "TMP", "IWARATOOL_DATA_DIR"), data),
               "IWARATOOL_DOWNLOAD_DIR": str(Path(data) / "downloads"), "IWARATOOL_DEMO_PAGES": " ".join(pages)}
        if args.out:
            folder = (args.out / f"{name}-{size}").resolve()
            folder.mkdir(parents=True, exist_ok=True)
            env["IWARATOOL_DEMO_OUT"] = str(folder)
        try:
            result = subprocess.run(command, cwd=ROOT, env=env, capture_output=True, text=True, timeout=60 + 12 * len(pages))
            output, errors = result.stdout, result.stderr
        except subprocess.TimeoutExpired as late:
            output, errors = (part.decode() if isinstance(part, bytes) else part or ""
                              for part in (late.stdout, late.stderr))
    seen = [json.loads(line.removeprefix(MARK)) for line in output.splitlines() if line.startswith(MARK)]
    failed = [f"{name} {size} {entry['page']}: {problem}" for entry in seen for problem in entry["problems"]]
    absent = [entry["page"] for entry in seen if not entry["offered"]]
    if not phone:  # a desktop has them all
        failed += [f"{name} {size} {path}: there is no such page" for path in absent]
    if missing := [path for path in pages if path not in {entry["page"] for entry in seen}]:
        failed.append(f"{name} {size}: never got to {missing[0]}\n{errors[-2000:]}")
    print(f"{name} {size}: {len(seen) - len(absent)} pages, {len(failed)} problems"
          + (f" (not on this device: {' '.join(absent)})" if absent and phone else ""), flush=True)
    return failed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("pages", nargs="*", help="routes to open (default: all of each demo)")
    parser.add_argument("--demo", choices=tuple(DEMOS), action="append", help="only this one (may be repeated)")
    parser.add_argument("--only", default=",".join(SIZES), help="comma-separated window sizes")
    parser.add_argument("--lang", choices=("zh", "en", "ja"), default="zh")
    parser.add_argument("--theme", choices=("light", "dark"), default="light")
    parser.add_argument("--out", type=Path, help="keep a picture of each page here")
    args = parser.parse_args()
    failed: list[str] = []
    for name in args.demo or (("iwara",) if args.pages else tuple(DEMOS)):
        for size in args.only.split(","):
            failed += check(name, size.strip(), tuple(args.pages) or DEMOS[name].pages, args)
    print("\n".join(["", *failed] if failed else ["Every page is drawn whole."]))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
