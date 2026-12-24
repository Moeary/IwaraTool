"""The web page around the interface: Flet's own, with a script of ours (``web/measure_text.js``).

The server puts the page together when it starts; the build does it for the WebAssembly page
(``scripts/tools/flet_build.py``).
"""
from __future__ import annotations

import atexit
import shutil
import tempfile
from pathlib import Path

ASSETS = Path(__file__).with_name("web")  # icon, favicon, manifest and script over Flet's own client files
SCRIPT = "measure_text.js"


def add_script(site: Path) -> None:
    """Have the page in ``site`` load the script before Flutter starts (its own scripts are in the body)."""
    index = site / "index.html"
    html = index.read_text(encoding="utf-8")
    if SCRIPT in html:
        return
    head, end, body = html.partition("</head>")
    if not end:
        raise ValueError(f"{index} has no head")
    if not (site / SCRIPT).is_file():
        shutil.copyfile(ASSETS / SCRIPT, site / SCRIPT)
    index.write_text(f'{head}  <script src="{SCRIPT}"></script>\n{end}{body}', encoding="utf-8")


def assets(client: Path) -> Path:
    """A folder, there until the server ends, whose files go before those of Flet's web ``client``."""
    site = Path(tempfile.mkdtemp(prefix="iwaratool-web-"))
    atexit.register(shutil.rmtree, site, ignore_errors=True)
    shutil.copytree(ASSETS, site, dirs_exist_ok=True)
    shutil.copyfile(client / "index.html", site / "index.html")
    add_script(site)
    return site
