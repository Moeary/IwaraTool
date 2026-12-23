"""A made-up DLsite Play account: three audio works, one manga and one hidden work, and a site that answers for it."""
from __future__ import annotations

import json
import re
from urllib.parse import parse_qs, urlsplit

SID = "a1b2c3d4e5f6a7b8c9d0e1f2g3"
VOICE, MUSIC, OLD, MANGA, HIDDEN = "RJ01000001", "VJ01000002", "RJ300003", "BJ400004", "RJ01000005"
BASE = "https://play.dl.dlsite.com/content/work/doujin/RJ01001000/"
SIGNATURE = {"Policy": "made-up-policy", "Signature": "made-up-signature", "Key-Pair-Id": "KMADEUP"}


def hashed(number: int) -> str:
    return f"{number:032x}"


def work(code: str, title: str, **fields) -> dict:
    row = {
        "workno": code, "name": {"ja_JP": title}, "name_phonetic": {}, "work_type": "SOU", "age": "r18",
        "maker": {"id": "RG00001", "name": {"ja_JP": "月の工房", "en_US": "Moon Workshop"}, "name_phonetic": None},
        "original_maker": None, "site_id": "maniax", "genre_ids": [7, 8], "tags": [], "series": None,
        "images": {"main": f"//img.dlsite.jp/modpub/images2/work/doujin/{code}_img_main.jpg", "thumb": ""},
        "release_date": "2026-01-01T15:00:00.000000Z", "file_type": "WAV", "playable": True, "authors": [],
    }
    return {**row, **fields}


WORKS = {
    VOICE: work(VOICE, "雨の日の図書館", name={"ja_JP": "雨の日の図書館", "zh_CN": "雨天的图书馆"},
                tags=[{"id": 1, "name": "青葉 みなと", "classification": "voice_by"},
                      {"id": 2, "name": "小川 はる", "classification": "scenario_by"}],
                series={"title_id": "SRI1", "name": "図書館の日々"}),
    MUSIC: work(MUSIC, "Night Train", work_type="MUS", age="all", site_id="pro", genre_ids=[8],
                maker={"id": "VG2", "name": {"ja_JP": "線路"}}, release_date="2025-05-05T00:00:00.000000Z"),
    OLD: work(OLD, "ＣＡＦＥの午後", age="r15", genre_ids=[7], release_date=None,
              original_maker={"id": "RG3", "name": {"ja_JP": "元のサークル"}},
              tags=[{"id": 1, "name": "青葉 みなと", "classification": "voice_by"}]),
    MANGA: work(MANGA, "Not audio", work_type="MNG", site_id="books"),
    HIDDEN: work(HIDDEN, "Hidden on the site"),
}
SALES = [{"workno": OLD, "sales_date": "2024-02-03T04:05:06Z"}, {"workno": VOICE, "sales_date": "2026-05-01T12:00:00Z"},
         {"workno": MANGA, "sales_date": "2026-06-01T12:00:00Z"}, {"workno": MUSIC, "sales_date": "2026-04-01T12:00:00Z"},
         {"workno": HIDDEN, "sales_date": "2026-06-02T12:00:00Z"}]
GENRES = {7: {"ja_JP": "癒し", "zh_CN": "治愈", "en_US": "Healing"}, 8: {"ja_JP": "環境音"}}


def audio(number: int, seconds: float = 60.5) -> dict:
    return {"type": "audio", "length": 9_000_000, "size": "8.6MB", "audio": {"files": {}, "optimized": {
        "name": f"{hashed(number + 100)}.mp3", "duration": seconds, "bit_rate": 112000, "length": 850_000, "size": "830KB"}}}


def file(name: str, number: int, extension: str) -> dict:
    return {"type": "file", "name": name, "hashname": f"{hashed(number)}.{extension}"}


def folder(name: str, path: str, *children) -> dict:
    return {"type": "folder", "name": name, "path": path, "children": list(children)}


MANIFEST = {
    "workno": VOICE, "revision": "r2", "hash": "x", "updated_at": "2026-01-02",
    "tree": [folder("RJ01000001", "RJ01000001",
                    folder("本編", "RJ01000001/本編", file("01_雨.wav", 1, "wav"), file("01_雨.wav.vtt", 2, "vtt"),
                           file("02_夜.wav", 3, "wav")),
                    file("台本.txt", 4, "txt"), file("cover.jpg", 5, "jpg"), file("movie.mp4", 6, "mp4"),
                    {"type": "hidden", "name": "Thumbs.db"}, file("missing.wav", 99, "wav"))],
    "playfile": {
        f"{hashed(1)}.wav": audio(1), f"{hashed(3)}.wav": audio(3, 30),
        f"{hashed(2)}.vtt": {"type": "vtt", "length": 20, "vtt": {"optimized": {"name": f"{hashed(102)}.json"}}},
        f"{hashed(4)}.txt": {"type": "text", "length": 30, "text": {"optimized": {"name": f"{hashed(104)}.txt", "length": 12}}},
        f"{hashed(5)}.jpg": {"type": "image", "length": 999, "image": {"optimized": {"name": f"{hashed(105)}.jpg", "crypt": True}}},
        f"{hashed(6)}.mp4": {"type": "video", "length": 7, "video": {"optimized": {"name": f"{hashed(106)}.m3u8"}}},
    },
}
SUBTITLES = {"webvtt": [
    {"start_time": "00:00:04.500", "end_time": "00:00:06.000", "subtitles": ["<v 青葉>二行目", "つづき"]},
    {"start_time": "00:00:01.200", "end_time": "00:00:03.400", "subtitles": ["一行目"]},
    {"start_time": "bad", "subtitles": ["lost"]}, "junk"]}


class Response:
    def __init__(self, status=200, data=None, *, body=None, headers=None, cookies=None):
        self.status_code, self._data = status, data
        self.content = body if body is not None else json.dumps(data).encode()
        self.headers, self.cookies = headers or {}, cookies or {}
        self.closed = False

    def json(self):
        if self._data is None:
            raise ValueError("no JSON")
        return self._data

    def iter_content(self, chunk_size=65536):
        yield self.content

    def close(self):
        self.closed = True


class Site:
    """Stands in for both of the client's sessions; ``calls`` holds what was asked for."""

    def __init__(self):
        self.calls: list[tuple[str, str, dict]] = []
        self.signed_in = True
        self.signatures = 0
        self.refuse_media = 0  # so many media requests answer 403
        self.answers: dict[str, Response] = {}  # path → an answer in place of the usual one
        self.cookies = {}

    def paths(self) -> list[str]:
        return [urlsplit(url).path for _method, url, _kwargs in self.calls]

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        path = urlsplit(url).path
        if path in self.answers:
            return self.answers[path]
        known = self.signed_in and (kwargs.get("cookies") or {}).get("__DLsite_SID") == SID
        if path == "/api/authorize":
            return Response(data={"customer_id": "made-up"} if known else [], cookies={"play_session": "visit"})
        if not known:
            return Response(401, {"message": "Unauthenticated."})
        if path == "/api/v4/content/count":
            return Response(data={"user": len(SALES), "production": 0, "page_limit": 2, "concurrency": 6})
        if path == "/api/v4/content/sales":
            return Response(data=SALES)
        if path == "/api/ignore":
            return Response(data={"works": [HIDDEN]})
        if path == "/api/v4/content/works":
            return Response(data={"works": [WORKS[code] for code in reversed(kwargs["json"]["worknos"]) if code in WORKS]})
        if path == "/api/v3/genres":
            return Response(data={"genres": [{"id": number, "name": GENRES[number]} for number in kwargs["json"]["genre_ids"]]})
        if path == "/api/v4/download/sign/url":
            self.signatures += 1
            code = kwargs["params"]["workno"]
            return Response(data={"url": BASE + code + "/", "expires": "2999-01-01T00:00:00Z",
                                  "params": {**SIGNATURE, "Signature": f"made-up-{self.signatures}"}})
        return Response(404, {"message": "Not found"})

    def get(self, url, **kwargs):
        self.calls.append(("GET", url, kwargs))
        parts = urlsplit(url)
        if parts.netloc == "img.dlsite.jp":
            return Response(body=b"picture")
        if self.refuse_media or "Signature" not in parse_qs(parts.query):
            self.refuse_media = max(0, self.refuse_media - 1)
            return Response(403, body=b"<Error/>")
        name = parts.path.rsplit("/", 1)[-1]
        if name == "ziptree.json":
            return Response(data=MANIFEST)
        if name.endswith(".json"):
            return Response(data=SUBTITLES)
        if name.endswith(".txt"):
            return Response(body="台本の中身".encode())
        return Response(206 if (kwargs.get("headers") or {}).get("Range") else 200, body=b"mp3")


def secret_free(text: str) -> bool:
    return SID not in text and not re.search(r"made-up-(?:policy|signature|\d)", text)
