"""A made-up Jellyfin server on 127.0.0.1 for trying the Jellyfin pages without a real one.

    pixi run python scripts/tools/demo_media_server.py                  # serve only (prints the address)
    pixi run python scripts/tools/demo_media_server.py --app [main.py options]

``--app`` serves it, points a throw-away data folder at it (Jellyfin enabled and chosen,
signed in as ``demo``) and starts the app with the options that follow, such as
``--viewport 1280x800 --platform android --route /search --shot out.png``.

Every movie, series, folder, album and person here is invented; pictures come from the
offline demo's artwork and every file plays the same short clip FFmpeg makes (a tone for
tracks). Favorite, watched and progress reports change only this process's memory.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import random
import re
import runpy
import shutil
import subprocess
import sys
import tempfile
import threading
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent.parent
TICKS = 10_000_000
USER_ID = "d3m0000000000000000000000000user"
TOKEN = "demo-token-0000000000000000000000"
SERVER_ID = "d3m0000000000000000000000server"
CLIP_SECONDS = 30

GENRES = ("动作", "喜剧", "科幻", "剧情", "动画", "悬疑", "纪录", "奇幻")
STUDIOS = ("Moonlit Pictures", "Paper Lantern", "North Window", "Blue Hour")
TAGS = ("4K", "收藏级", "周末", "经典", "治愈", "短片")
PEOPLE = ("林遥", "佐藤 葵", "Mira Holt", "陈默", "高橋 蓮", "Ada Reyes")
MOVIES = ("雨夜图书馆", "灯塔守望者", "星港来信", "第七号车站", "午夜面包房", "群山之间", "纸飞机", "海边旅馆",
          "钟表匠的女儿", "失落的地图", "夏日终章", "北境列车", "回声谷", "长街", "风之岛", "白鹭湾", "暗房",
          "月光剧场", "迷雾森林", "远方来客", "银河邮差", "冬日花园", "旧城往事", "晨雾", "无声之河", "玻璃城",
          "萤火虫之夜", "红砖巷", "南风", "最后一班渡轮", "山海经纪人", "镜中人", "雪国旅馆", "日落大道",
          "空中花园", "灰色地带")
SERIES = ("城市之光", "深海档案", "猫咪侦探社", "时间旅人")
FOLDERS = (("2024 京都旅行", 7), ("2025 家庭聚会", 6), ("动画短片", 8))
ALBUMS = (("夜航", "Quiet Lantern"), ("雨声合集", "Soft Static"), ("钢琴小品", "Ada Reyes"))
LOCK = threading.Lock()
ITEMS: dict[str, dict] = {}
CHILDREN: dict[str, list[str]] = {}


def _id(*parts) -> str:
    return hashlib.md5("/".join(map(str, parts)).encode()).hexdigest()


def _date(days: int) -> str:
    return (datetime(2026, 12, 1, tzinfo=timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S.0000000Z")


def _add(item: dict, parent: str = "") -> dict:
    item.setdefault("ServerId", SERVER_ID)
    item.setdefault("ImageTags", {"Primary": item["Id"][:8]})
    item.setdefault("UserData", {"Played": False, "IsFavorite": False, "PlayCount": 0, "PlaybackPositionTicks": 0})
    if parent:
        item["ParentId"] = parent
        CHILDREN.setdefault(parent, []).append(item["Id"])
    ITEMS[item["Id"]] = item
    return item


def _media(item: dict, *, audio: bool = False, tracks: int = 1) -> None:
    streams = [] if audio else [{"Type": "Video", "Codec": "h264", "Width": 1280, "Height": 720, "Index": 0,
                                 "DisplayTitle": "720p H264"}]
    languages = (("jpn", "日本語"), ("eng", "English"))
    for n in range(tracks):
        lang, title = languages[n % 2]
        streams.append({"Type": "Audio", "Codec": "aac", "Language": lang, "Title": title, "Channels": 2,
                        "Index": len(streams), "IsDefault": n == 0, "DisplayTitle": f"{title} AAC"})
    if not audio:
        streams.append({"Type": "Subtitle", "Codec": "srt", "Language": "chi", "Title": "简体中文",
                        "Index": len(streams), "IsExternal": True, "IsTextSubtitleStream": True})
    item["MediaType"] = "Audio" if audio else "Video"
    item["RunTimeTicks"] = item.get("RunTimeTicks") or CLIP_SECONDS * TICKS
    name = item["Name"]
    item["MediaSources"] = [{"Id": item["Id"], "Name": name, "Container": "m4a" if audio else "mp4",
                             "Path": f"/media/{name}.{'m4a' if audio else 'mp4'}", "Size": 4_200_000,
                             "Bitrate": 1_100_000, "Protocol": "File", "MediaStreams": streams}]
    item["CanDownload"] = True


def _people(rng: random.Random) -> list[dict]:
    chosen = rng.sample(range(len(PEOPLE)), 3)
    return [{"Id": _id("person", n), "Name": PEOPLE[n], "Role": "主演" if k else "导演",
             "Type": "Actor" if k else "Director", "PrimaryImageTag": _id("person", n)[:8]} for k, n in enumerate(chosen)]


def build() -> None:
    if ITEMS:
        return
    libraries = [("电影", "movies"), ("剧集", "tvshows"), ("家庭视频", "homevideos"), ("音乐", "music")]
    # IWARATOOL_DEMO_LIBRARIES=N adds N empty movie libraries, for a server with many of them.
    libraries += [(f"片库 {n + 1:02d}", f"extra{n}") for n in range(int(os.environ.get("IWARATOOL_DEMO_LIBRARIES") or 0))]
    for name, ctype in libraries:
        _add({"Id": _id("lib", ctype), "Name": name, "Type": "CollectionFolder", "CollectionType": ctype,
              "IsFolder": True})
    for n, name in enumerate(PEOPLE):
        _add({"Id": _id("person", n), "Name": name, "Type": "Person", "IsFolder": True})
    for n, name in enumerate(STUDIOS):
        _add({"Id": _id("studio", n), "Name": name, "Type": "Studio", "IsFolder": True})
    for n, name in enumerate(GENRES):
        _add({"Id": _id("genre", n), "Name": name, "Type": "Genre", "IsFolder": True})
    movies = _id("lib", "movies")
    for n, name in enumerate(MOVIES):
        rng = random.Random(n)
        genres = rng.sample(GENRES, 2)
        studio = STUDIOS[n % len(STUDIOS)]
        year = 1998 + (n * 7) % 28
        item = _add({
            "Id": _id("movie", n), "Name": name, "Type": "Movie", "IsFolder": False, "ProductionYear": year,
            "PremiereDate": f"{year}-0{1 + n % 9}-1{n % 9}T00:00:00.0000000Z", "DateCreated": _date(n * 3),
            "CommunityRating": round(5.5 + rng.random() * 4, 1), "OfficialRating": ("G", "PG-13", "R")[n % 3],
            "RunTimeTicks": (80 + n * 3) * 60 * TICKS, "Genres": genres,
            "GenreItems": [{"Id": _id("genre", GENRES.index(g)), "Name": g} for g in genres],
            "Studios": [{"Id": _id("studio", STUDIOS.index(studio)), "Name": studio}],
            "Tags": rng.sample(TAGS, 2), "People": _people(rng), "ProductionLocations": ["日本"],
            "Overview": f"《{name}》是一部虚构的影片，只为演示 IwaraTool 的 Jellyfin 页面而存在。" * 2,
            "Taglines": ["一切都从那个雨夜开始"], "BackdropImageTags": [_id("movie", n)[:8]],
            "ProviderIds": {"Tmdb": str(10000 + n)}, "Width": 1280, "Height": 720,
        }, movies)
        _media(item, tracks=2 if n % 4 == 0 else 1)
        user = item["UserData"]
        if n % 5 == 1:
            user.update(Played=True, PlayCount=1 + n % 3, LastPlayedDate=_date(n))
        if n % 6 == 2:
            user["PlaybackPositionTicks"] = item["RunTimeTicks"] // 3
            user["PlayedPercentage"] = 33.3
            user["LastPlayedDate"] = _date(1)
        if n % 7 == 3:
            user["IsFavorite"] = True
    box = _add({"Id": _id("boxset", 0), "Name": "雨夜三部曲", "Type": "BoxSet", "IsFolder": True,
                "Overview": "虚构的合集。", "DateCreated": _date(2)}, "")
    for n in (0, 7, 14):
        CHILDREN.setdefault(box["Id"], []).append(_id("movie", n))
    box["ChildCount"] = 3
    shows = _id("lib", "tvshows")
    for s, name in enumerate(SERIES):
        series = _add({"Id": _id("series", s), "Name": name, "Type": "Series", "IsFolder": True,
                       "ProductionYear": 2018 + s, "DateCreated": _date(s * 4 + 1), "Genres": [GENRES[s]],
                       "GenreItems": [{"Id": _id("genre", s), "Name": GENRES[s]}],
                       "Overview": f"《{name}》是一部虚构的剧集。", "Status": "Continuing", "ChildCount": 2,
                       "CommunityRating": 7.5 + s / 4, "Tags": [TAGS[s]], "People": _people(random.Random(100 + s))},
                      shows)
        for season in (1, 2):
            sid = _id("season", s, season)
            _add({"Id": sid, "Name": f"第 {season} 季", "Type": "Season", "IsFolder": True, "IndexNumber": season,
                  "SeriesId": series["Id"], "SeriesName": name, "ChildCount": 6, "DateCreated": _date(s * 4)},
                 series["Id"])
            for e in range(1, 7):
                episode = _add({
                    "Id": _id("episode", s, season, e), "Name": f"第 {e} 集", "Type": "Episode", "IsFolder": False,
                    "IndexNumber": e, "ParentIndexNumber": season, "SeriesId": series["Id"], "SeriesName": name,
                    "SeasonId": sid, "SeasonName": f"第 {season} 季", "DateCreated": _date(s * 4 + (2 - season) * 6 - e),
                    "Overview": f"{name} 第 {season} 季第 {e} 集。", "ProductionYear": 2018 + s,
                    "SeriesPrimaryImageTag": series["Id"][:8],
                }, sid)
                _media(episode)
                # Chapters as an anime release names them: the app finds the OP and ED in them.
                episode["Chapters"] = [{"Name": name, "StartPositionTicks": at * TICKS}
                                       for name, at in (("冷开场", 0), ("OP", 3), ("本篇", 9), ("ED", CLIP_SECONDS - 8))]
                if season == 1 and e <= 2 + s:
                    episode["UserData"].update(Played=True, PlayCount=1, LastPlayedDate=_date(e))
    home = _id("lib", "homevideos")
    for f, (name, count) in enumerate(FOLDERS):
        folder = _add({"Id": _id("folder", f), "Name": name, "Type": "Folder", "IsFolder": True,
                       "DateCreated": _date(f * 10), "ChildCount": count}, home)
        for v in range(count):
            target = folder["Id"]
            if v >= count - 2:  # a sub-folder holds the last two
                sub = _id("subfolder", f)
                if sub not in ITEMS:
                    _add({"Id": sub, "Name": "精选", "Type": "Folder", "IsFolder": True, "DateCreated": _date(f),
                          "ChildCount": 2}, folder["Id"])
                target = sub
            video = _add({"Id": _id("video", f, v), "Name": f"{name} · 片段 {v + 1:02d}", "Type": "Video",
                          "IsFolder": False, "DateCreated": _date(f * 10 + v), "ProductionYear": 2024 + f % 2}, target)
            _media(video)
    music = _id("lib", "music")
    for a, (name, artist) in enumerate(ALBUMS):
        artist_id = _id("artist", a)
        if artist_id not in ITEMS:
            _add({"Id": artist_id, "Name": artist, "Type": "MusicArtist", "IsFolder": True})
        album = _add({"Id": _id("album", a), "Name": name, "Type": "MusicAlbum", "IsFolder": True,
                      "AlbumArtist": artist, "ArtistItems": [{"Id": artist_id, "Name": artist}],
                      "ProductionYear": 2020 + a, "DateCreated": _date(a * 5 + 2), "ChildCount": 6}, music)
        for t in range(1, 7):
            track = _add({"Id": _id("track", a, t), "Name": f"{name} {t:02d}", "Type": "Audio", "IsFolder": False,
                          "IndexNumber": t, "Album": name, "AlbumId": album["Id"], "AlbumArtist": artist,
                          "ArtistItems": [{"Id": artist_id, "Name": artist}], "DateCreated": _date(a * 5 + 2),
                          "AlbumPrimaryImageTag": album["Id"][:8]}, album["Id"])
            _media(track, audio=True)
    for item_id, children in CHILDREN.items():
        item = ITEMS.get(item_id)
        if item is not None and item.get("IsFolder"):
            item["RecursiveItemCount"] = len(_descendants(item_id))


def _descendants(item_id: str) -> list[str]:
    found, stack = [], list(CHILDREN.get(item_id, ()))
    while stack:
        child = stack.pop(0)
        found.append(child)
        stack.extend(CHILDREN.get(child, ()))
    return found


def _ancestors(item_id: str) -> list[dict]:
    found, current = [], ITEMS.get(item_id, {}).get("ParentId")
    while current and current in ITEMS:
        found.append(ITEMS[current])
        current = ITEMS[current].get("ParentId")
    found.append({"Id": _id("root"), "Name": "Media Folders", "Type": "AggregateFolder", "IsFolder": True})
    return found


def _value(query: dict, name: str, default: str = "") -> str:
    for key, values in query.items():
        if key.lower() == name.lower() and values:
            return values[0]
    return default


def _list(query: dict, name: str, sep: str = ",") -> list[str]:
    raw = _value(query, name)
    return [part for part in raw.split(sep) if part] if raw else []


def _sort_key(name: str):
    def key(item: dict):
        user = item.get("UserData", {})
        return {
            "SortName": item.get("Name", ""), "DateCreated": item.get("DateCreated", ""),
            "PremiereDate": item.get("PremiereDate", ""), "ProductionYear": item.get("ProductionYear", 0),
            "CommunityRating": item.get("CommunityRating", 0), "Runtime": item.get("RunTimeTicks", 0),
            "PlayCount": user.get("PlayCount", 0), "DatePlayed": user.get("LastPlayedDate", ""),
            "IndexNumber": item.get("IndexNumber", 0), "ParentIndexNumber": item.get("ParentIndexNumber", 0),
        }.get(name, item.get("Name", ""))
    return key


def query_items(query: dict) -> dict:
    parent = _value(query, "ParentId")
    recursive = _value(query, "Recursive").lower() == "true"
    if parent:
        ids = _descendants(parent) if recursive else list(CHILDREN.get(parent, ()))
    elif recursive:
        ids = [i for i in ITEMS if ITEMS[i]["Type"] not in ("CollectionFolder", "Person", "Studio", "Genre")]
    else:
        ids = [i for i in ITEMS if ITEMS[i]["Type"] == "CollectionFolder"]
    found = [ITEMS[i] for i in ids]
    types = _list(query, "IncludeItemTypes")
    if types:
        found = [i for i in found if i["Type"] in types]
    media = _list(query, "MediaTypes")
    if media:
        found = [i for i in found if i.get("MediaType") in media]
    for flag in _list(query, "Filters"):
        test = {"IsPlayed": lambda u: u.get("Played"), "IsUnplayed": lambda u: not u.get("Played"),
                "IsResumable": lambda u: u.get("PlaybackPositionTicks", 0) > 0,
                "IsFavorite": lambda u: u.get("IsFavorite")}.get(flag)
        if test:
            found = [i for i in found if test(i.get("UserData", {}))]
    term = _value(query, "SearchTerm").lower()
    if term:
        found = [i for i in found if term in i.get("Name", "").lower()]
    for name, field in (("Genres", "Genres"), ("Tags", "Tags")):
        wanted = _list(query, name, "|")
        if wanted:
            found = [i for i in found if set(wanted) & set(i.get(field, ()))]
    studios = _list(query, "Studios", "|")
    if studios:
        found = [i for i in found if set(studios) & {s["Name"] for s in i.get("Studios", ())}]
    years = {int(y) for y in _list(query, "Years") if y.isdigit()}
    if years:
        found = [i for i in found if i.get("ProductionYear") in years]
    for name, test in (("PersonIds", lambda i, v: v & {p["Id"] for p in i.get("People", ())}),
                       ("GenreIds", lambda i, v: v & {g["Id"] for g in i.get("GenreItems", ())}),
                       ("StudioIds", lambda i, v: v & {s["Id"] for s in i.get("Studios", ())}),
                       ("ArtistIds", lambda i, v: v & {a["Id"] for a in i.get("ArtistItems", ())})):
        wanted = set(_list(query, name, "|"))
        if wanted:
            found = [i for i in found if test(i, wanted)]
    sorts = _list(query, "SortBy")
    descending = _value(query, "SortOrder") == "Descending"
    if sorts and sorts[0] == "Random":
        random.shuffle(found)
    else:
        for name in reversed(sorts or ["SortName"]):
            found.sort(key=_sort_key(name), reverse=descending)
    start = int(_value(query, "StartIndex", "0") or 0)
    limit = int(_value(query, "Limit", "0") or 0) or len(found)
    return {"Items": found[start:start + limit], "TotalRecordCount": len(found), "StartIndex": start}


def _latest(query: dict) -> list[dict]:
    parent = _value(query, "ParentId")
    ids = _descendants(parent) if parent else list(ITEMS)
    found, seen = [], set()
    for item in sorted((ITEMS[i] for i in ids), key=lambda i: i.get("DateCreated", ""), reverse=True):
        if item.get("IsFolder"):
            continue
        if item["Type"] == "Episode":
            item = ITEMS[item["SeriesId"]]
        elif item["Type"] == "Audio":
            item = ITEMS[item["AlbumId"]]
        if item["Id"] not in seen:
            seen.add(item["Id"])
            found.append(item)
    return found[:int(_value(query, "Limit", "24") or 24)]


def _next_up() -> list[dict]:
    found = []
    for s in range(len(SERIES)):
        episodes = [ITEMS[_id("episode", s, season, e)] for season in (1, 2) for e in range(1, 7)]
        if any(e["UserData"]["Played"] for e in episodes):
            following = next((e for e in episodes if not e["UserData"]["Played"]), None)
            if following:
                found.append(following)
    return found


def _names(items: list[dict], field: str) -> list[str]:
    seen = []
    for item in items:
        for value in item.get(field, ()):
            name = value["Name"] if isinstance(value, dict) else value
            if name not in seen:
                seen.append(name)
    return seen


class _Clip:
    def __init__(self):
        self.folder = Path(tempfile.mkdtemp(prefix="iwaratool-mediaserver-"))
        self.lock = threading.Lock()

    def path(self, audio: bool) -> Path | None:
        target = self.folder / ("clip.m4a" if audio else "clip.mp4")
        with self.lock:
            if target.exists():
                return target
            ffmpeg = shutil.which("ffmpeg")
            if not ffmpeg:
                return None
            if audio:
                args = ["-f", "lavfi", "-i", f"sine=frequency=330:duration={CLIP_SECONDS}", "-c:a", "aac"]
            else:
                args = ["-f", "lavfi", "-i", f"testsrc2=size=1280x720:rate=24:duration={CLIP_SECONDS}",
                        "-f", "lavfi", "-i", f"sine=frequency=440:duration={CLIP_SECONDS}",
                        "-f", "lavfi", "-i", f"sine=frequency=660:duration={CLIP_SECONDS}",
                        "-map", "0:v", "-map", "1:a", "-map", "2:a", "-c:v", "libx264", "-preset", "ultrafast",
                        "-pix_fmt", "yuv420p", "-c:a", "aac", "-metadata:s:a:0", "language=jpn",
                        "-metadata:s:a:1", "language=eng", "-movflags", "+faststart"]
            subprocess.run([ffmpeg, "-y", "-loglevel", "error", *args, str(target)], check=False)
            return target if target.exists() else None


CLIP = _Clip()
SUBTITLE = "\n".join(f"{n + 1}\n00:00:{n * 3:02d},000 --> 00:00:{n * 3 + 2:02d},500\n虚构字幕第 {n + 1} 行\n"
                     for n in range(9))


class Handler(BaseHTTPRequestHandler):
    server_version = "Kestrel"

    def log_message(self, *_args) -> None:
        if os.environ.get("DEMO_MEDIA_LOG"):
            super().log_message(*_args)

    def _send(self, status: int, body: bytes = b"", kind: str = "application/json", headers: dict | None = None):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, data, status: int = 200) -> None:
        self._send(status, json.dumps(data, ensure_ascii=False).encode())

    def _authorized(self) -> bool:
        header = self.headers.get("Authorization", "") + self.headers.get("X-Emby-Token", "")
        return TOKEN in header or TOKEN in (self.path or "")

    def do_HEAD(self):
        self.do_GET()

    def do_DELETE(self):
        self._mark(False)

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        path = urlsplit(self.path).path
        if path == "/Users/AuthenticateByName":
            body = json.loads(raw or b"{}")
            if body.get("Username") != "demo":
                return self._send(401)
            return self._json({"User": self._user(), "AccessToken": TOKEN, "ServerId": SERVER_ID})
        if not self._authorized():
            return self._send(401)
        if path.startswith("/Sessions/Playing"):
            body = json.loads(raw or b"{}")
            item = ITEMS.get(str(body.get("ItemId")))
            if item and path.endswith("Stopped"):
                with LOCK:
                    item["UserData"]["PlaybackPositionTicks"] = int(body.get("PositionTicks") or 0)
                    item["UserData"]["LastPlayedDate"] = _date(0)
            return self._send(204)
        if path == "/Sessions/Logout":
            return self._send(204)
        user_data = re.match(r"^/UserItems/([^/]+)/UserData$", path)
        if user_data and ITEMS.get(user_data.group(1)):
            body = json.loads(raw or b"{}")
            with LOCK:
                ITEMS[user_data.group(1)]["UserData"].update(
                    PlaybackPositionTicks=int(body.get("PlaybackPositionTicks") or 0))
            return self._json(ITEMS[user_data.group(1)]["UserData"])
        self._mark(True)

    def _mark(self, on: bool) -> None:
        if not self._authorized():
            return self._send(401)
        match = re.match(r"^/(?:UserFavoriteItems|UserPlayedItems)/([^/]+)$", urlsplit(self.path).path)
        item = ITEMS.get(match.group(1)) if match else None
        if item is None:
            return self._send(404)
        with LOCK:
            if "Favorite" in self.path:
                item["UserData"]["IsFavorite"] = on
            else:
                item["UserData"]["Played"] = on
                item["UserData"]["PlaybackPositionTicks"] = 0
        self._json(item["UserData"])

    def _user(self) -> dict:
        return {"Id": USER_ID, "Name": "demo", "ServerId": SERVER_ID, "Policy": {"IsAdministrator": False}}

    def do_GET(self):
        parts = urlsplit(self.path)
        path = unquote(parts.path)
        query = parse_qs(parts.query)
        if path == "/System/Info/Public":
            return self._json({"Id": SERVER_ID, "ServerName": "演示 Jellyfin", "Version": "10.10.7",
                               "ProductName": "Jellyfin Server", "LocalAddress": ""})
        image = re.match(r"^/Items/([^/]+)/Images/(\w+)", path)
        if image:
            return self._image(image.group(1), image.group(2))
        if not self._authorized():
            return self._send(401)
        stream = re.match(r"^/(?:Videos|Audio|Items)/([^/]+)/(?:stream|Download)", path)
        if stream:
            return self._file(stream.group(1))
        if re.match(r"^/Videos/[^/]+/[^/]+/Subtitles/", path):
            return self._send(200, SUBTITLE.encode(), "text/plain; charset=utf-8")
        with LOCK:
            data = self._route(path, query)
        if data is None:
            return self._send(404)
        self._json(data)

    def _route(self, path: str, query: dict):
        if path == f"/Users/{USER_ID}":
            return self._user()
        if path == "/UserViews":
            views = [i for i in ITEMS.values() if i["Type"] == "CollectionFolder"]
            return {"Items": views, "TotalRecordCount": len(views)}
        if path == "/Items":
            return query_items(query)
        if path == "/Items/Latest":
            return _latest(query)
        if path == "/UserItems/Resume":
            found = [i for i in ITEMS.values() if i.get("UserData", {}).get("PlaybackPositionTicks", 0) > 0
                     and i.get("MediaType") == (_value(query, "MediaTypes") or "Video")]
            return {"Items": found, "TotalRecordCount": len(found)}
        if path == "/Shows/NextUp":
            found = _next_up()
            return {"Items": found, "TotalRecordCount": len(found)}
        if path == "/Items/Filters":
            found = query_items({**query, "Limit": ["0"], "StartIndex": ["0"], "Recursive": ["true"]})["Items"]
            return {"Genres": _names(found, "Genres"), "Tags": _names(found, "Tags"),
                    "Years": sorted({i["ProductionYear"] for i in found if i.get("ProductionYear")}),
                    "OfficialRatings": []}
        if path in ("/Studios", "/Genres", "/Persons"):
            kind = {"/Studios": "Studio", "/Genres": "Genre", "/Persons": "Person"}[path]
            found = [i for i in ITEMS.values() if i["Type"] == kind]
            term = _value(query, "SearchTerm").lower()
            if term:
                found = [i for i in found if term in i["Name"].lower()]
            return {"Items": found, "TotalRecordCount": len(found)}
        segments = re.match(r"^/MediaSegments/([^/]+)$", path)
        if segments:  # Jellyfin 10.10's own detection, for the first series (the rest use their chapter names)
            item = ITEMS.get(segments.group(1))
            if item is None or item.get("Type") != "Episode" or item.get("SeriesId") != _id("series", 0):
                return {"Items": [], "TotalRecordCount": 0}
            found = [{"Id": f"{item['Id']}-{kind}", "ItemId": item["Id"], "Type": kind,
                      "StartTicks": start * TICKS, "EndTicks": end * TICKS}
                     for kind, start, end in (("Intro", 2, 9), ("Outro", CLIP_SECONDS - 8, CLIP_SECONDS))]
            return {"Items": found, "TotalRecordCount": len(found)}
        match = re.match(r"^/Shows/([^/]+)/(Seasons|Episodes)$", path)
        if match:
            series, what = match.groups()
            if what == "Seasons":
                found = [ITEMS[i] for i in CHILDREN.get(series, ())]
            else:
                season = _value(query, "SeasonId")
                seasons = [season] if season else CHILDREN.get(series, [])
                found = [ITEMS[i] for s in seasons for i in CHILDREN.get(s, ())]
            return {"Items": found, "TotalRecordCount": len(found)}
        match = re.match(r"^/Items/([^/]+)(?:/(Similar|Ancestors))?$", path)
        if match:
            item = ITEMS.get(match.group(1))
            if item is None:
                return None
            if match.group(2) == "Ancestors":
                return _ancestors(item["Id"])
            if match.group(2) == "Similar":
                genres = set(item.get("Genres", ()))
                found = [i for i in ITEMS.values() if i["Id"] != item["Id"] and i["Type"] == item["Type"]
                         and genres & set(i.get("Genres", ()))][:12]
                return {"Items": found, "TotalRecordCount": len(found)}
            return item
        return None

    def _image(self, item_id: str, image_type: str) -> None:
        sys.path.insert(0, str(TOOLS))
        import demo_fixture

        try:
            body = demo_fixture.artwork(f"{item_id}-{image_type}", avatar=item_id in
                                        {_id('person', n) for n in range(len(PEOPLE))})
        except Exception:
            return self._send(404)
        self._send(200, body, "image/png" if body[:4] == b"\x89PNG" else "image/jpeg",
                   {"Cache-Control": "max-age=3600"})

    def _file(self, item_id: str) -> None:
        item = ITEMS.get(item_id)
        clip = CLIP.path(audio=bool(item and item.get("MediaType") == "Audio")) if item else None
        if clip is None:
            return self._send(404)
        data = clip.read_bytes()
        kind = "audio/mp4" if clip.suffix == ".m4a" else "video/mp4"
        span = re.match(r"bytes=(\d+)-(\d*)", self.headers.get("Range", ""))
        if span:
            start = int(span.group(1))
            end = int(span.group(2)) if span.group(2) else len(data) - 1
            chunk = data[start:end + 1]
            return self._send(206, chunk, kind, {"Accept-Ranges": "bytes",
                                                 "Content-Range": f"bytes {start}-{start + len(chunk) - 1}/{len(data)}"})
        self._send(200, data, kind, {"Accept-Ranges": "bytes",
                                     "Content-Disposition": f'attachment; filename="{item_id}{clip.suffix}"'})


def serve(port: int = 0) -> str:
    """Start the server in a background thread; returns its address."""
    build()
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{server.server_address[1]}"


def _start_app(address: str, args: list[str]) -> None:
    data = Path(tempfile.mkdtemp(prefix="IwaraTool-mediaserver-"))
    os.environ["IWARATOOL_DATA_DIR"] = str(data)
    sys.path.insert(0, str(ROOT))
    os.chdir(ROOT)
    sys.argv = [str(ROOT / "main.py"), *args]
    from app.ui.runner import prepare_environment

    prepare_environment(ROOT)
    from app.config import app_config
    from app.core.mediaserver import client

    app_config.jellyfin_enabled = True
    app_config.jellyfin_server = address
    app_config.set_ui_value("browse_source", "jellyfin")
    from app.ui.services.classic_import import OFFERED_KEY

    app_config.set_ui_value(OFFERED_KEY, True)  # no offer to import this Mac's real data into the throw-away folder
    client.set_account("jellyfin", client.sign_in("jellyfin", "demo", ""))
    if os.environ.get("IWARATOOL_DEMO_PIN"):  # a customized Home: home videos on top, music left out
        from app.core.mediaserver import home_layout as hl

        build()
        homevideos, music = _id("lib", "homevideos"), _id("lib", "music")
        hl.save("jellyfin", hl.HomeLayout(rows=(hl.library_row(homevideos, "家庭视频", "Random"), *hl.default_rows()),
                                          order=(homevideos,), hidden=(music,)))
    if step := os.environ.get("IWARATOOL_DEMO_STEP", ""):
        _after_mount(step)
    runpy.run_path(str(ROOT / "main.py"), run_name="__main__")


def _after_mount(step: str) -> None:
    """IWARATOOL_DEMO_STEP, once the window is up: ``libraries`` (the Search page's library dialog), ``filters``
    (its filter form), ``season`` (a series' download), ``pages`` (``page_check``)."""
    from app.ui.stores import app_state

    mounted = app_state.register_shell

    def register(shell) -> None:
        mounted(shell)

        async def later() -> None:
            await asyncio.sleep(2.0)
            if step == "pages":
                import page_check

                await page_check.visit(shell)
            elif step == "libraries":
                from app.ui.components.media_library_picker import open_library_picker

                store = shell.search
                await store.load_media_libraries()
                open_library_picker(shell, store.media_libraries(), store.state.library, store.set_library)
            elif step == "filters":
                from app.ui.pages.search.controls import _server_filters

                _server_filters(shell)
            elif step.startswith("season"):  # the first series' download; "season-take" also confirms it
                from app.core.mediaserver import browse
                from app.ui.components.season_download import open_season_download

                item = await asyncio.to_thread(browse.item, "jellyfin", _id("series", 0))
                shell.open(f"/detail/video/{item.key}")
                await asyncio.sleep(1.5)
                open_season_download(shell, item)
                if step == "season-take":
                    await asyncio.sleep(1.5)
                    button = shell.page._dialogs.controls[-1].actions[-1]
                    await button.on_click(None)
                    await asyncio.sleep(2.0)
                    shell.open("/downloads")

        shell.page.run_task(later)

    app_state.register_shell = register


if __name__ == "__main__":
    port = int(os.environ.get("DEMO_MEDIA_PORT", "0"))
    address = serve(port)
    if "--app" in sys.argv:
        _start_app(address, sys.argv[sys.argv.index("--app") + 1:])
    else:
        print(f"Made-up Jellyfin at {address} (user demo, any password); Ctrl+C to stop", flush=True)
        threading.Event().wait()
