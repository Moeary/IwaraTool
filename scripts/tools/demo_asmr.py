"""A made-up, offline ASMR.one for the demo (``IWARATOOL_DEMO_ASMR=1`` or the dual demo).

Every work, circle, voice actor and tag here is invented; covers are the
fixture's generated artwork and the tracks are short tones made with FFmpeg
(silence when FFmpeg is missing). Nothing leaves the machine.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import threading
from urllib.parse import parse_qs, quote, unquote, urlsplit

import demo_fixture as demo
import demo_scenes

FIRST = 900100
CIRCLES = (("Moonlit Room", 7001), ("Quiet Lantern", 7002), ("Soft Static", 7003), ("Velvet Ear", 7004))
VAS = ("Hoshino Aki", "Mizuki Ren", "Sora Kotone", "Yuzuha Mei", "Kanade Rio", "Tsukimi Nao")
TAGS = ("Healing", "Ear cleaning", "Whispering", "Binaural", "Sleep", "Fantasy", "Everyday life", "Rain")
TITLES = (
    "Rainy Night Library", "Lantern Shrine Rest", "Seaside Inn After Dark", "Starlit Observatory",
    "Ear Cleaning at the Tea House", "Forest Cabin Lullaby", "Snowy Station Waiting Room", "Clockwork Doll's Care",
    "Firefly River Walk", "Moonlight Bakery", "Hot Spring Story", "Bookshop on a Quiet Street",
)
HOST = "demo-audio.asmr.one"
AUDIO_SECONDS = 180


def _id(index: int) -> int:
    return FIRST + index


def _work(index: int) -> dict:
    work_id = _id(index)
    circle, circle_id = CIRCLES[index % len(CIRCLES)]
    tags = [{"id": 100 + (index + k) % len(TAGS), "name": TAGS[(index + k) % len(TAGS)],
             "i18n": {}} for k in range(3)]
    vas = [{"id": f"va-{(index + k) % len(VAS)}", "name": VAS[(index + k) % len(VAS)]} for k in range(1 + index % 2)]
    age = ("general", "r15", "adult")[index % 3]
    cover = f"https://api.asmr-200.com/api/cover/{work_id}.jpg"
    return {
        "id": work_id, "source_id": f"RJ{work_id}", "source_type": "DLSITE",
        "title": f"{TITLES[index % len(TITLES)]}" + (f" {index // len(TITLES) + 1}" if index >= len(TITLES) else ""),
        "name": circle, "circle_id": circle_id, "circle": {"id": circle_id, "name": circle},
        "vas": vas, "tags": tags, "release": f"2026-{1 + index % 12:02d}-{1 + index % 27:02d}",
        "create_date": f"2026-{1 + index % 12:02d}-{2 + index % 26:02d}", "duration": 3600 + index * 431,
        "rate_average_2dp": round(4.0 + (index % 9) / 10, 2), "rate_count": 40 + index * 7,
        "review_count": 3 + index, "dl_count": 1200 + index * 97, "price": 1100, "age_category_string": age,
        "nsfw": age != "general", "has_subtitle": index % 2 == 0,
        "mainCoverUrl": cover + "?type=main", "samCoverUrl": cover + "?type=sam",
        "thumbnailCoverUrl": cover + "?type=240x240",
    }


WORKS = tuple(_work(i) for i in range(30))


def _file(work_id: int, folder: str, title: str, kind: str, file_id: int, seconds: float = 0, size: int = 0) -> dict:
    path = f"{work_id}/{folder}/{title}".replace("//", "/")
    url = f"https://{HOST}/media/{quote(path)}"
    item = {"type": kind, "hash": f"{work_id}/{file_id}", "title": title, "work": {"id": work_id},
            "mediaStreamUrl": url, "mediaDownloadUrl": url, "size": size}
    if seconds:
        item["duration"] = seconds
    if kind == "audio":
        item["streamLowQualityUrl"] = url
    return item


def _tracks(work_id: int) -> list:
    tracks = ("Welcome", "Ear cleaning", "Whispers", "Good night")
    folders = []
    for fmt, size in (("mp3", 300_000), ("wav", 3_500_000)):
        children = []
        for number, name in enumerate(tracks, 1):
            title = f"{number:02d} {name}"
            base = (1 if fmt == "mp3" else 50) + number * 2
            children.append(_file(work_id, fmt.upper(), f"{title}.{fmt}", "audio", base, AUDIO_SECONDS, size))
            if fmt == "mp3":
                children.append(_file(work_id, fmt.upper(), f"{title}.lrc", "text", base + 1, 0, 600))
        folders.append({"type": "folder", "title": fmt.upper(), "children": children})
    folders.append(_file(work_id, "", "Read me.txt", "text", 90, 0, 1200))
    folders.append({"type": "folder", "title": "Images", "children": [
        _file(work_id, "Images", name, "image", 91 + number, 0, width * height // 4)
        for number, (name, (width, height)) in enumerate(demo_scenes.SIZES.items())]})
    return folders


_READ_ME = """《雨夜图书馆》

A made-up work for the IwaraTool demo.

【トラックリスト】
01 Welcome（3:00）
02 Ear cleaning（3:00）
03 Whispers（3:00）
04 Good night（3:00）

【使用说明】
请佩戴耳机收听。为了获得更好的体验，建议在安静的房间里、睡前半小时开始播放，音量调到刚好能听清说话声的程度就可以了，不需要太大。

ヘッドホン、またはイヤホンでお聴きください。
"""


def _lyrics(name: str) -> str:
    said = ("Welcome back.", "The rain has not stopped since this morning, so stay a while and listen to it with me.",
            "这边坐吧，茶刚刚泡好。", "目を閉じて、ゆっくり息を吸って。",
            "Is it too close? I will move a little further away, and then we can start with the left side.", "……")
    lines = [f"[{i * 3 // 60:02d}:{i * 3 % 60:02d}.00]{name} {i + 1}: {said[i % len(said)]}" for i in range(58)]
    return "\n".join(["[ti:Demo]", *lines])


def _page(works: list, page: int, size: int) -> dict:
    start = (page - 1) * size
    return {"works": works[start:start + size],
            "pagination": {"currentPage": page, "pageSize": size, "totalCount": len(works)}}


class DemoAsmr:
    def __init__(self):
        self._audio: bytes | None = None
        self._lock = threading.Lock()

    def owns(self, host: str) -> bool:
        return host.startswith("api.asmr") or host == HOST

    def audio(self) -> bytes:
        with self._lock:
            if self._audio is None:
                self._audio = b""
                ffmpeg = shutil.which("ffmpeg")
                if ffmpeg:
                    try:
                        self._audio = subprocess.run(
                            [ffmpeg, "-loglevel", "error", "-f", "lavfi", "-i",
                             f"sine=frequency=432:duration={AUDIO_SECONDS}", "-af", "volume=0.15",
                             "-b:a", "64k", "-f", "mp3", "-"],
                            capture_output=True, timeout=30, check=True).stdout
                    except (OSError, subprocess.SubprocessError):
                        self._audio = b""
            return self._audio

    def respond(self, request) -> tuple[int, dict, bytes]:
        parts = urlsplit(request.url)
        path, query = parts.path, parse_qs(parts.query)
        if parts.netloc == HOST:
            return self._media(request, unquote(path))
        if path.startswith("/api/cover/"):
            return 200, {"Content-Type": "image/jpeg"}, demo.artwork(path)
        status, data = self._api(request, path, query)
        return status, {"Content-Type": "application/json"}, json.dumps(data, ensure_ascii=False).encode()

    def _media(self, request, path: str) -> tuple[int, dict, bytes]:
        name = path.rsplit("/", 1)[-1]
        if name.endswith(".lrc"):
            return 200, {"Content-Type": "text/plain"}, _lyrics(name[:-4]).encode()
        if name.endswith(".txt"):
            return 200, {"Content-Type": "text/plain"}, _READ_ME.encode()
        if name.endswith(".jpg"):
            return 200, {"Content-Type": "image/jpeg"}, demo_scenes.scene(path)
        body = self.audio()
        headers = {"Content-Type": "audio/mpeg", "Accept-Ranges": "bytes"}
        status = 200
        value = request.headers.get("Range", "")
        if body and re.fullmatch(r"bytes=[0-9]+-[0-9]*", value):
            first, _, last = value[6:].partition("-")
            start, end = int(first), min(int(last), len(body) - 1) if last else len(body) - 1
            if start > end:
                return 416, {"Content-Range": f"bytes */{len(body)}"}, b""
            headers["Content-Range"] = f"bytes {start}-{end}/{len(body)}"
            body, status = body[start:end + 1], 206
        headers["Content-Length"] = str(len(body))
        return status, headers, body if request.method != "HEAD" else b""

    def _api(self, request, path: str, query: dict) -> tuple[int, object]:
        page = int((query.get("page") or ["1"])[0] or 1)
        size = int((query.get("pageSize") or ["20"])[0] or 20)
        works = list(WORKS)
        if (query.get("subtitle") or ["0"])[0] == "1":
            works = [w for w in works if w["has_subtitle"]]
        order = (query.get("order") or ["create_date"])[0]
        if order in ("dl_count", "rate_average_2dp", "review_count", "release", "create_date"):
            works.sort(key=lambda w: w[order], reverse=True)
        if path == "/api/health":
            return 200, {"available": True}
        if path == "/api/works":
            return 200, _page(works, page, size)
        if path.startswith("/api/search"):
            keyword = unquote(path.removeprefix("/api/search").strip("/"))
            return 200, _page(self._search(works, keyword), page, size)
        if path.startswith("/api/recommender/"):
            body = json.loads(request.body or b"{}")
            page = int(body.get("page") or 1)
            size = int(body.get("pageSize") or 20)
            ranked = sorted(works, key=lambda w: w["dl_count"], reverse=True)
            if "neighbors" in path:
                ranked = [w for w in ranked if w["id"] != int(str(body.get("itemId") or "0").removeprefix("RJ") or 0)]
            return 200, _page(ranked, page, size)
        if match := re.fullmatch(r"/api/workInfo/(\d+)|/api/work/(\d+)", path):
            work_id = int(match[1] or match[2])
            found = next((w for w in WORKS if w["id"] == work_id), None)
            return (200, found) if found else (404, {"error": "not found"})
        if match := re.fullmatch(r"/api/tracks/(\d+)", path):
            work_id = int(match[1])
            return (200, _tracks(work_id)) if any(w["id"] == work_id for w in WORKS) else (404, {"error": "not found"})
        if path.rstrip("/") == "/api/tags":
            return 200, [{"id": 100 + i, "name": name, "count": 30 - i} for i, name in enumerate(TAGS)]
        if path.rstrip("/") == "/api/circles":
            return 200, [{"id": cid, "name": name, "count": 8} for name, cid in CIRCLES]
        if path.rstrip("/") == "/api/vas":
            return 200, [{"id": f"va-{i}", "name": name, "count": 6} for i, name in enumerate(VAS)]
        if path == "/api/auth/me":
            return 200, {"token": "demo"}
        return 404, {"error": "not found"}

    @staticmethod
    def _search(works: list, keyword: str) -> list:
        terms = re.findall(r"\$(-?)([a-z]+):([^$]*)\$", keyword)
        words = re.sub(r"\$[^$]*\$", " ", keyword).split()
        for exclude, kind, value in terms:
            def has(w, kind=kind, value=value):
                if kind == "age":
                    return w["age_category_string"] == value
                if kind == "tag":
                    return any(t["name"] == value for t in w["tags"])
                if kind == "va":
                    return any(v["name"] == value for v in w["vas"])
                if kind == "circle":
                    return w["name"] == value
                return True
            works = [w for w in works if has(w) != bool(exclude)]
        for word in words:
            low = word.casefold()
            works = [w for w in works if low in w["title"].casefold() or low == w["source_id"].casefold()]
        return works


def install():
    """Run after demo_fixture isolated the profile: turns ASMR.one on and answers its requests."""
    from app.config import app_config
    from app.core import asmr

    import os

    from app.core.asmr import targets

    asmr.available = lambda: True
    public_host = targets.public_host
    # The made-up media host answers from here: no DNS lookup for it (offline demos too).
    targets.public_host = lambda host, **kwargs: host == HOST or public_host(host, **kwargs)
    app_config.asmr_enabled = True
    if os.environ.get("IWARATOOL_DEMO_SITE") == asmr.SOURCE:
        app_config.set_ui_value("browse_source", asmr.SOURCE)
    return DemoAsmr()
