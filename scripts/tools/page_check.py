"""Open every page of the offline demos, one after the other in one window, and name those that fail.

    pixi run pages                                             # as a phone, a tablet and a desktop
    pixi run pages -- --only 411x800 --lang en --out tmp/pages /library/played /settings

Where Flutter cannot lay a control out it draws a grey block, and says so to nobody: the play history was one on
phones for four releases.  The client reports it to Python (``app/ui/services/failures.py``), and so does a part
that Python cannot draw; this lists both.  ``--out`` keeps a picture of each page.

``main`` starts ``main.py --demo`` for each demo and size; ``visit`` runs in there (``demo_play.py``).
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SIZES = ("411x800", "800x1280", "960x411", "1280x800")
PHONE = 1000  # narrower than this: as the phone app
MARK = "PAGE "
SETTINGS = ("appearance", "browsing", "privacy", "network", "downloads", "storage", "search", "system", "shortcuts",
            "sites", "iwara", "hanime1", "asmr", "dlsite", "jellyfin", "emby", "about", "rows/iwara")
DEMOS: dict[str, tuple[dict[str, str], tuple[str, ...]]] = {
    "iwara": ({}, (
        "/home", "/home/videos/trending", "/subscriptions", "/subscriptions/saves", "/subscriptions/creators",
        "/subscriptions/likes", "/subscriptions/playlists", "/search", "/downloads", "/downloads/log", "/library",
        "/library/played", "/library/temp", "/library/folders", "/rules", "/repair", "/tools", "/settings",
        *(f"/settings/{group}" for group in SETTINGS),
        "/detail/video/demo001", "/detail/image/img001", "/author/tsuki_anim")),
    "hanime1": ({"IWARATOOL_DEMO_DUAL": "1", "IWARATOOL_DEMO_SITE": "hanime1"}, (
        "/home", "/subscriptions", "/subscriptions/creators", "/subscriptions/saves", "/search",
        "/settings/rows/hanime1", "/detail/video/hanime1-900000000000001")),
    "asmr": ({"IWARATOOL_DEMO_ASMR": "1", "IWARATOOL_DEMO_SITE": "asmr"}, (
        "/home", "/subscriptions", "/subscriptions/saves", "/search", "/settings/rows/asmr",
        "/detail/video/asmr-900100", "/library/folders")),
}
# A picture that cannot be loaded is not a page that fails.
LOADING = re.compile(r"SocketException|HttpException|HTTP request failed|Failed to load|NetworkImage|Connection ")


async def visit(shell) -> None:
    """In the demo: go through the pages of ``IWARATOOL_DEMO_PAGES`` and print what each of them reports."""
    import flet as ft

    from app.ui.lifecycle import shutdown
    from app.ui.services import failures

    page, out = shell.page, os.environ.get("IWARATOOL_DEMO_OUT", "")
    page.enable_screenshots = bool(out)
    drawn = asyncio.Event()
    probe = ft.Container(width=1, height=1, on_size_change=lambda _e: drawn.set())
    page.overlay.append(probe)
    page.update()
    await asyncio.sleep(3)  # the first page and its data
    for path in os.environ["IWARATOOL_DEMO_PAGES"].split():
        failures.client_told.clear()
        failures.recent.clear()
        shell.open(path)
        await asyncio.sleep(1.2)
        drawn.clear()
        probe.width = 3 - probe.width  # answered by a frame that is laid out: a covered window has none
        probe.update()
        try:
            await asyncio.wait_for(drawn.wait(), 8)
            problems = [text for text in (*failures.recent, *failures.client_told) if not LOADING.search(text)]
        except TimeoutError:
            problems = ["the window draws nothing: is it covered or minimized?"]
        print(MARK + json.dumps({"page": path, "problems": list(dict.fromkeys(problems))}), flush=True)
        if out:
            data = await page.take_screenshot(pixel_ratio=1)
            (Path(out) / f"{re.sub(r'[^a-z0-9]+', '-', path.lower()).strip('-')}.png").write_bytes(data)
    await shutdown(page)


def check(demo: str, size: str, pages: tuple[str, ...], args: argparse.Namespace) -> list[str]:
    """The failures of one demo at one size, in words."""
    extra, _all = DEMOS[demo]
    command = [sys.executable, str(ROOT / "main.py"), "--demo", "--viewport", size, "--lang", args.lang, "--theme", args.theme]
    if int(size.split("x")[0]) < PHONE:
        command += ["--platform", "android"]
    env = {**os.environ, **extra, "IWARATOOL_DEMO_PAGES": " ".join(pages)}
    if args.out:
        folder = (args.out / f"{demo}-{size}").resolve()
        folder.mkdir(parents=True, exist_ok=True)
        env["IWARATOOL_DEMO_OUT"] = str(folder)
    with tempfile.TemporaryDirectory(prefix="iwaratool-pages-") as data:
        env |= {"IWARATOOL_DATA_DIR": data, "IWARATOOL_DOWNLOAD_DIR": str(Path(data) / "downloads")}
        try:
            result = subprocess.run(command, cwd=ROOT, env=env, capture_output=True, text=True, timeout=60 + 12 * len(pages))
            output, errors = result.stdout, result.stderr
        except subprocess.TimeoutExpired as late:
            output, errors = (text.decode() if isinstance(text, bytes) else text or "" for text in (late.stdout, late.stderr))
    seen = [json.loads(line.removeprefix(MARK)) for line in output.splitlines() if line.startswith(MARK)]
    failed = [f"{demo} {size} {entry['page']}: {problem}" for entry in seen for problem in entry["problems"]]
    if missing := [path for path in pages if path not in {entry["page"] for entry in seen}]:
        failed.append(f"{demo} {size}: never got to {missing[0]}\n{errors[-2000:]}")
    print(f"{demo} {size}: {len(seen)} pages, {len(failed)} problems", flush=True)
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
    for demo in args.demo or (("iwara",) if args.pages else tuple(DEMOS)):
        for size in args.only.split(","):
            failed += check(demo, size.strip(), tuple(args.pages) or DEMOS[demo][1], args)
    print("\n".join(["", *failed] if failed else ["Every page is drawn whole."]))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
