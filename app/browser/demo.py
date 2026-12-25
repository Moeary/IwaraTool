"""The WebAssembly page without a NAS: a made-up, offline Iwara to look around in.

The posts, authors, comments and pictures come from ``demo_fixture`` (the
same fixture the README screenshots use, ``scripts/tools/demo_fixture.py``,
copied into the web build): every request the app makes is answered by its
fake transport, so nothing leaves the browser.  Covers are generated
artwork, handed to the page as ``data:`` addresses (the page cannot read
files of the Python side).  The made-up videos do not play.
"""
from __future__ import annotations

import base64
import sys
from pathlib import Path
from urllib.parse import urlparse

PACKAGES = ["pillow"]  # the fixture draws its artwork with Pillow

_state: dict = {"fixture": None}
_images: dict[str, str] = {}


def _fixture():
    try:
        from . import demo_fixture  # type: ignore[attr-defined]  # staged here by the web build
    except ImportError:  # a source checkout
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "tools"))
        import demo_fixture  # type: ignore[no-redef]
    return demo_fixture


def install() -> None:
    """Answer every HTTP request from the fixture (call before the app's sessions are made)."""
    import requests

    from ..core import web_session
    from . import relay

    fixture = _fixture()
    real = requests.Session.get_adapter
    fake = fixture.FakeAdapter()

    def get_adapter(self, url):
        # Iwara and the fixture's made-up hosts are answered here; a NAS being connected is real.
        host = urlparse(url).hostname or ""
        return fake if relay.relayed_host(host) or host.startswith("demo-") else real(self, url)

    web_session.new_session = fixture.fake_session
    requests.Session.get_adapter = get_adapter
    _state["fixture"] = fixture


def active() -> bool:
    return _state["fixture"] is not None


def image_url(url: str) -> str:
    """The fixture's artwork for an image address, as a ``data:`` URL."""
    if not url or not active():
        return url
    found = _images.get(url)
    if found is None:
        path = urlparse(url).path
        avatar = "/avatar/" in url or "avatar-" in url
        data = _state["fixture"].artwork(path, avatar=avatar)
        found = f"data:image/{'png' if avatar else 'jpeg'};base64," + base64.b64encode(data).decode("ascii")
        _images[url] = found
    return found
