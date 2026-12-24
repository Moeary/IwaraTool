"""Offline fixtures for 'pixi run demo-dual'. Exercise the real parsers, account, queue and player."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
from html import escape
from urllib.parse import parse_qs, urlsplit

import demo_fixture as demo

SESSION = "offline-hanime1-demo"
FIRST = 900000000000001
IDS = tuple(str(FIRST + i) for i in range(36))
CREATORS = ("Nova Studio", "Paper Boats", "Moonlight", "Sky Workshop", "Harbour")
TAGS = ("音樂", "MMD", "日常", "舞蹈", "動畫")
VERSIONS = (("main", "通常版"), ("v1", "夜晚版"), ("v2", "無字幕版"))  # every fourth film comes in these
HEIGHTS = (720, 480)
OWNER = '<a href="/user/8/edit">Demo</a><meta name="csrf-token" content="demo-form">'


def install():
    """Run only after demo_fixture has isolated the data folder and intercepted all requests."""
    from app.config import app_config
    from app.core import hanime1
    from app.ui.components import hanime_account

    if not demo.ROOT or not (demo.ROOT / "data").samefile(app_config.app_data_dir):
        raise RuntimeError("Dual demo needs a temporary demo profile")

    def demo_login(shell):
        shell.close_account()
        shell.page.run_task(shell.hanime_account.sign_in, SESSION, False)

    hanime1.available = lambda: True
    hanime_account.open_login = demo_login  # never ask for a real login in a demo
    app_config.hanime1_enabled = True
    route = sys.argv[sys.argv.index("--route") + 1] if "--route" in sys.argv[:-1] else ""
    site = os.environ.get("IWARATOOL_DEMO_SITE", "")
    if site not in ("iwara", hanime1.SOURCE):
        site = "iwara" if route.startswith(("/subscriptions", "/detail/video/demo")) else hanime1.SOURCE
    app_config.search_default_source = site
    return DemoSite()


def _author(index):
    return CREATORS[index % len(CREATORS)]


def _versions(index):
    return VERSIONS if index % 4 == 0 else VERSIONS[:1]


def _file(key, version, height, language=""):
    """A file's address, named as the site names them."""
    part = "" if version == "main" else version + "-"
    return f"https://demo.hembed.com/{key}-{part}{'sc-' if language == 'zhs' else ''}{height}p.mp4"


def _tags(index):
    return (TAGS[index % len(TAGS)], TAGS[(index + 2) % len(TAGS)])


def library_record(index: int) -> dict:
    from app.core import hanime1

    post = demo.video(index)
    key = hanime1.PREFIX + IDS[index]
    return {
        "video_id": key, "source_url": hanime1.watch_url(key), "title": post["title"],
        "author": _author(index), "rating": "ecchi", "duration": 12, "views": post["numViews"], "likes": None,
        "published_at": post["createdAt"], "quality": "720", "tags_json": json.dumps(_tags(index)),
    }


def _cover(key):
    return f"https://demo.hembed.com/image/cover/{key}.jpg"


def _card(key, playlist=False):
    i = IDS.index(key)
    post = demo.video(i)
    kind = "playlist-video-card" if playlist else "video-item-container"
    return f"""<div class="{kind}">
        <a class="video-link" href="/watch?v={key}"><img src="{_cover(key)}"></a>
        <div class="title">{post['title']}</div><div class="subtitle"><a>{_author(i)}</a></div>
        <span class="duration">0:12</span><span class="stat-item">{post['numViews']}</span>
        <span class="stat-item">{99 - i % 10}%</span></div>"""


def _cards(keys, page):
    batch = keys[page * 16:(page + 1) * 16]
    more = (f'<div class="pagination"><a href="?page={page + 2}">Next</a></div>'
            if len(keys) > (page + 1) * 16 else "")
    return '<div class="search-rows-wrapper">' + "".join(map(_card, batch)) + "</div>" + more


def _search(query, page):
    from app.core.hanime1 import GENRES, SORTS

    form = '<form id="hentai-form"><div class="modal-body"><h5>Demo</h5>' + "".join(
        f'<label><input name="tags[]" type="checkbox" value="{tag}"></label>' for tag in TAGS) + "</div></form>"
    word = query.get("query", [""])[0].casefold()
    order = query.get("sort", [""])[0]
    genre = query.get("genre", [""])[0]
    tags = set(query.get("tags[]", []))
    keys = []
    for i, key in enumerate(IDS):
        if word and word not in f"{_author(i)} {demo.video(i)['title']}".casefold():
            continue
        if genre and genre != GENRES[i % len(GENRES)]:
            continue
        if tags and not (tags.intersection(_tags(i)) if "broad" in query else tags.issubset(_tags(i))):
            continue
        keys.append(key)
    if order in SORTS.values() and order != SORTS["date"]:
        demo._rng(order).shuffle(keys)
    return form + _cards(keys, page)


class DemoSite:
    def __init__(self):
        self.following = {"10", "12", "13"}
        self.lists = {"save": "Watch later", "81": "Weekend", "82": "Favourites"}
        self.saved = {"save": list(IDS[:14]), "81": list(IDS[:5]), "82": list(IDS[3:11])}
        self.ffmpeg = shutil.which("ffmpeg")
        self._media_lock = threading.Lock()
        self._files = {}

    def _option(self, target, key):
        checked = "checked" if key in self.saved[target] else ""
        return (f'<label><input class="playlist-checkbox" type="checkbox" id="{target}" {checked}>'
                f'<span>{escape(self.lists[target])}</span></label>')

    def _watch(self, key, signed, version, language):
        i = IDS.index(key)
        artist = str(10 + i % len(CREATORS))
        post = demo.video(i)
        tags = "".join(f'<div class="single-video-tag"><a href="/search?tags[]={tag}">{tag}</a></div>'
                       for tag in _tags(i))
        version = version if version in dict(_versions(i)) else "main"
        sources = "".join(f'<source size="{p}" src="{_file(key, version, p, language)}">'
                          for p in HEIGHTS) if self.ffmpeg else ""
        html = f"""<meta property="og:url" content="https://hanime1.me/watch?v={key}">
        <meta property="og:video:duration" content="12"><div id="shareBtn-title">{post['title']}</div>
        <a id="video-artist-name">{_author(i)}</a><div class="video-description-panel">
        <div class="hidden-xs">{post['numViews']} views {post['createdAt'][:10]}</div></div>
        <div class="video-caption-text">IwaraTool · Offline demo</div>{tags}
        <video id="player" poster="{_cover(key)}">{sources}</video>
        <div id="playlist-scroll">{''.join(map(_card, IDS[i % 5::5]))}</div>
        <div id="related-tabcontent">{''.join(map(_card, IDS[:10]))}</div>"""
        if len(_versions(i)) > 1 and self.ffmpeg:
            rows = [{"key": name, "title": title, "duration": 12,
                     "qualities": {str(p): _file(key, name, p) for p in HEIGHTS}} for name, title in _versions(i)]
            html += f'<script>var playbackVersions = {json.dumps(rows)}; var activeKey = "{version}";</script>'
        elif i % 4 == 1:
            html += f'<div id="player-switch-lang" data-lang="{language or "zht"}"></div>'
        if signed:
            html += f"""<form id="video-save-form"><input name="playlist-video-id" value="{key}">
                {''.join(self._option(t, key) for t in self.lists)}</form>
                <form id="video-subscribe-form"><input name="subscribe-user-id" value="8">
                <input name="subscribe-artist-id" value="{artist}">
                <input name="subscribe-status" value="{'1' if artist in self.following else ''}"></form>"""
        return html

    def _change(self, path, data):
        if path == "/subscribe":
            artist = data["subscribe-artist-id"]
            (self.following.discard if data.get("subscribe-status") else self.following.add)(artist)
        elif path == "/save":
            items, key = self.saved[data["input_id"]], data["video_id"]
            if data["is_checked"] == "true" and key not in items:
                items.insert(0, key)
            elif data["is_checked"] == "false" and key in items:
                items.remove(key)
        elif path == "/createPlaylist":
            target = str(80 + len(self.lists))
            key = data["create-playlist-video-id"]
            self.lists[target], self.saved[target] = data["playlist-title"], [key]
            return {"checkbox": self._option(target, key)}
        return {"success": True}

    def respond(self, request):
        url = urlsplit(request.url)
        path, query = url.path, parse_qs(url.query)
        signed = "hanime1_session=" + SESSION in request.headers.get("Cookie", "")
        page = int(query.get("page", ["1"])[0]) - 1
        key = query.get("v", [""])[0]
        language = request.headers.get("Cookie", "").partition("user_lang=")[2][:3] if key else ""
        body = OWNER if signed else ""
        if request.method == "POST" and signed and request.headers.get("X-CSRF-TOKEN") == "demo-form":
            data = {k: v[0] for k, v in parse_qs(request.body, keep_blank_values=True).items()}
            return 200, {"Content-Type": "application/json"}, json.dumps(self._change(path, data)).encode()
        if path == "/search":
            body += _search(query, page)
        elif path == "/watch" and key in IDS:
            body += self._watch(key, signed, query.get("var", ["main"])[0], language)
        elif path == "/download" and key in IDS and self.ffmpeg:
            for name, title in _versions(IDS.index(key)):
                body += f"<h4>{title}</h4><table>" + "".join(
                    f'<tr><td></td><td>{p}p</td><td><a href="{_file(key, name, p, language)}"></a></td></tr>'
                    for p in HEIGHTS) + "</table>"
        elif not signed:
            return 401, {}, b""
        elif path == "/user/8/edit":
            body += '<input name="name" value="Hanime1 Demo">'
        elif path == "/user/8/saves":
            body += _cards(self.saved["save"], page)
        elif path == "/user/8/playlists":
            body += "".join(f'<div class="video-item-container"><a href="/playlist?list=list{t}">'
                            f'<span class="title">{escape(name)}</span></a></div>'
                            for t, name in self.lists.items() if t != "save")
        elif path == "/playlist":
            target = query["list"][0].removeprefix("list")
            body += "".join(_card(k, True) for k in self.saved[target])
        elif path == "/subscriptions":
            creators = [CREATORS[int(n) - 10] for n in sorted(self.following)]
            body += "".join(f'<div class="subscriptions-artist-card artist-option">'
                            f'<span class="search-artist-title">{escape(name)}</span></div>' for name in creators)
            chosen = query.get("query", creators)
            body += _cards([k for i, k in enumerate(IDS) if _author(i) in creators and _author(i) in chosen], page)
        elif path != "/":
            return 404, {}, b""
        return 200, {"Content-Type": "text/html"}, body.encode()

    def clip(self, height: int) -> bytes:
        """Share the same silent pattern between seeded library files, streams and downloads."""
        with self._media_lock:
            if height not in self._files:
                if not self.ffmpeg:
                    return b""
                size = f"{height * 8 // 9 * 2}x{height}"
                output = demo.ROOT / f"pattern-{height}.mp4"
                try:
                    subprocess.run([self.ffmpeg, "-nostdin", "-loglevel", "error", "-y", "-f", "lavfi",
                                    "-i", f"testsrc2=size={size}:rate=15:duration=12", "-threads", "2",
                                    "-c:v", "libx264", "-preset", "veryfast", "-movflags", "+faststart", str(output)],
                                   timeout=30, check=True)
                    self._files[height] = output.read_bytes()
                except (OSError, subprocess.SubprocessError):
                    self._files[height] = b""
            return self._files[height]

    def media(self, request):
        height = re.search(r"(360|480|540)p?\.mp4\Z", urlsplit(request.url).path)
        height = int(height[1]) if height else 720
        body = self.clip(height)
        if not body:
            return 503, {}, b""
        headers = {"Content-Type": "video/mp4", "Accept-Ranges": "bytes"}
        status = 200
        value = request.headers.get("Range", "")
        if re.fullmatch(r"bytes=(?:[0-9]+-[0-9]*|-[0-9]+)", value):
            first, _, last = value[6:].partition("-")
            start = int(first) if first else max(0, len(body) - int(last))
            end = min(int(last), len(body) - 1) if first and last else len(body) - 1
            if start > end:
                return 416, {"Content-Range": f"bytes */{len(body)}"}, b""
            headers["Content-Range"] = f"bytes {start}-{end}/{len(body)}"
            body = body[start:end + 1]
            status = 206
        headers["Content-Length"] = str(len(body))
        return status, headers, body if request.method != "HEAD" else b""
