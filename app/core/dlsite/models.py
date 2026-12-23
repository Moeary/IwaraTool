"""Read DLsite Play's JSON into the records the audio pages and the player use. Never trust a field's type.

A product is the same thing ASMR.one hosts (a folder tree of tracks, scripts and pictures), so works and
files extend ``core.asmr.models``: the player, the file list and the subtitle matching take either.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from typing import Any

from ...i18n import current_language
from ..asmr.models import AUDIO, FOLDER, IMAGE, OTHER, TEXT, Node, Person, Tag, Work
from ..rating import RATING_ECCHI, RATING_GENERAL
from ..search.models import SearchVideo
from . import SOURCE, cover_url, file_key, product_code, watch_url, work_key

VOICE = "SOU"
MUSIC = "MUS"
AUDIO_TYPES = (VOICE, MUSIC)
_JST = timezone(timedelta(hours=9))
# The interface language's own names first, then the original.
_LOCALES = {"zh": ("zh_CN", "zh_TW", "ja_JP", "en_US"), "en": ("en_US", "ja_JP"), "ja": ("ja_JP", "en_US")}
_AGES = {"all": "general", "r15": "r15", "r18": "adult"}
CREDITS = ("scenario_by", "illust_by", "music_by", "created_by", "other_by")
_KINDS = {"audio": AUDIO, "image": IMAGE, "text": TEXT, "vtt": TEXT}
_HASH = re.compile(r"([0-9a-f]{32})(?:\.[0-9A-Za-z]{1,8})?")
_STREAM = re.compile(r"[0-9A-Za-z_-]{8,80}\.[0-9a-z]{2,5}")
MAX_DEPTH = 32


def _text(value: Any) -> str:
    return " ".join(value.split()) if isinstance(value, str) else ""


def _number(value: Any) -> float:
    try:
        return max(0.0, float(value)) if not isinstance(value, bool) else 0.0
    except (TypeError, ValueError):
        return 0.0


def _dict(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _list(value: Any) -> list:
    return value if isinstance(value, list) else []


def localized(value: Any, language: str = "") -> str:
    """A name in the interface language when the site has one (``{"ja_JP": …}``), else the original."""
    if isinstance(value, str):
        return _text(value)
    names = _dict(value)
    for locale in _LOCALES.get(language or current_language(), _LOCALES["ja"]):
        if text := _text(names.get(locale)):
            return text
    return next((text for name in names.values() if (text := _text(name))), "")


def _every(value: Any) -> list[str]:
    """Every spelling of a name, for searching."""
    return [_text(value)] if isinstance(value, str) else [_text(name) for name in _dict(value).values() if _text(name)]


def _when(value: Any) -> datetime | None:
    try:
        found = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return found if found.tzinfo else found.replace(tzinfo=timezone.utc)


@dataclass
class PlayWork(Work):
    """One bought audio work. ``work_id`` is the product code."""

    kind: str = VOICE  # VOICE or MUSIC
    bought: str = ""  # local time of the purchase, "2026-05-01 20:15"
    playable: bool = True
    series: str = ""
    credits: tuple[tuple[str, tuple[str, ...]], ...] = ()  # (role, names), roles as in CREDITS
    floor: str = ""  # the store section it is sold in
    file_type: str = ""  # what the seller uploaded: WAV, MP3…
    words: str = ""  # every name of the work in one string, to search in

    @property
    def key(self) -> str:
        return work_key(self.code)

    def search_video(self) -> SearchVideo:
        circle = self.circle
        return SearchVideo(
            video_id=self.key, title=self.title, author_username=circle.name if circle else "",
            author_name=circle.name if circle else "", published_at=self.release, duration=float(self.duration),
            rating=RATING_GENERAL if self.age == "general" else RATING_ECCHI,
            tags=tuple(tag.name for tag in self.tags), characters=tuple(va.name for va in self.vas),
            thumbnail_url=self.cover, source_url=watch_url(self.key), slug=self.code, source_kind=SOURCE,
            downloadable=False, raw=self.metadata(), likes_known=False)

    def metadata(self) -> dict[str, Any]:
        """Stable fields for the history, saved lists and cards."""
        circle = self.circle.name if self.circle else ""
        return {
            "id": self.key, "title": self.title, "source_url": watch_url(self.key), "provider": SOURCE,
            "createdAt": self.release, "rating": RATING_GENERAL if self.age == "general" else RATING_ECCHI,
            "user": {"username": circle, "name": circle}, "tags": [tag.name for tag in self.tags],
            "dlsite": {"code": self.code, "circle": circle, "vas": [va.name for va in self.vas], "age": self.age,
                       "kind": self.kind, "bought": self.bought, "release": self.release, "cover": self.cover,
                       "playable": self.playable},
        }


@dataclass(frozen=True)
class PlayNode(Node):
    """One file of a work. ``stream_url`` names it on the media host without the signature that opens it."""

    @property
    def is_audio(self) -> bool:
        return self.kind == AUDIO and bool(self.stream_url)  # not a video, whatever its extension

    @property
    def is_subtitle(self) -> bool:
        return bool(self.stream_url) and super().is_subtitle

    def key(self, work_id) -> str:
        return file_key(work_id, self.file_id)


def genre_ids(row: Any) -> list[int]:
    return [int(value) for value in _list(_dict(row).get("genre_ids"))
            if isinstance(value, int) and not isinstance(value, bool) and value > 0]


def parse_work(row: Any, *, bought: Any = None, genres: dict[int, Any] | None = None) -> PlayWork | None:
    """A row of ``content/works``; None for anything but an audio work."""
    row = _dict(row)
    code, kind = product_code(row.get("workno")), _text(row.get("work_type"))
    if not code or kind not in AUDIO_TYPES:
        return None
    # A translated edition names its translator as the maker: the circle is the original's.
    maker = _dict(row.get("original_maker")) or _dict(row.get("maker"))
    circle = localized(maker.get("name"))
    people: dict[str, list[str]] = {}
    tags: list[str] = []
    for tag in map(_dict, _list(row.get("tags"))):
        name, role = localized(tag.get("name")), _text(tag.get("classification"))
        if name:
            (tags if role == "genre" else people.setdefault(role, [])).append(name)
    names = genres or {}
    known = [(number, names[number]) for number in genre_ids(row) if number in names]
    release, when = _when(row.get("release_date")), _when(bought)
    series = _dict(row.get("series"))
    spelled = [code, *_every(row.get("name")), *_every(row.get("name_phonetic")), *_every(maker.get("name")),
               *_every(maker.get("name_phonetic")), *(name for group in people.values() for name in group), *tags,
               *_every(series.get("name")), *(text for _number_, value in known for text in _every(value))]
    return PlayWork(
        work_id=code, title=localized(row.get("name")) or code, code=code,
        circle=Person(_text(maker.get("id")) or circle, circle) if circle else None,
        vas=tuple(Person(name, name) for name in dict.fromkeys(people.pop("voice_by", ()))),
        tags=tuple(Tag(number, localized(value)) for number, value in known if localized(value))
        + tuple(Tag(0, name) for name in dict.fromkeys(tags)),
        # The store dates its releases in Japan; a purchase is dated where the listener is.
        release=release.astimezone(_JST).strftime("%Y-%m-%d") if release else "",
        bought=when.astimezone().strftime("%Y-%m-%d %H:%M") if when else "",
        age=_AGES.get(_text(row.get("age")).lower(), "adult"),
        cover=cover_url(_dict(row.get("images")).get("main")) or cover_url(_dict(row.get("images")).get("thumb")),
        thumbnail=cover_url(_dict(row.get("images")).get("main")),
        kind=kind, playable=row.get("playable") is not False, series=localized(series.get("name")),
        credits=tuple((role, tuple(dict.fromkeys(people[role]))) for role in CREDITS if people.get(role)),
        floor=_text(row.get("site_id")), file_type=_text(row.get("file_type")),
        words=fold(" ".join(dict.fromkeys(spelled))), raw={})


def fold(text: str) -> str:
    """Spelling that does not matter to a search: width, case and spacing."""
    import unicodedata

    return " ".join(unicodedata.normalize("NFKC", str(text or "")).casefold().split())


# A work's files -----------------------------------------------------------------

def _file(item: dict, files: dict, path: tuple[str, ...], base: str, version: str) -> PlayNode | None:
    name = _text(item.get("name")).replace("/", "／")
    record = _dict(files.get(_text(item.get("hashname"))))
    match = _HASH.fullmatch(_text(item.get("hashname")))
    if not name or not match or not record:
        return None
    what = _text(record.get("type"))
    optimized = _dict(_dict(record.get(what)).get("optimized"))
    stream = _text(optimized.get("name"))
    kind = _KINDS.get(what, OTHER)
    # Pictures and PDF pages are stored in shuffled pieces and videos in parts: for the site's own viewer.
    address = f"{base}optimized/{stream}{version}" if kind in (AUDIO, TEXT) and _STREAM.fullmatch(stream) else ""
    size = optimized.get("length") if address else record.get("length")
    return PlayNode(kind, name, path, file_id=match[1], duration=_number(optimized.get("duration")),
                    size=int(_number(size)), stream_url=address)


def _nodes(items: list, files: dict, path: tuple[str, ...], base: str, version: str) -> tuple[PlayNode, ...]:
    if len(path) > MAX_DEPTH:
        return ()
    found: list[PlayNode] = []
    for item in map(_dict, items):
        if item.get("type") == "folder":
            name = _text(item.get("name")).replace("/", "／")
            children = _nodes(_list(item.get("children")), files, (*path, name), base, version)
            if name and children:
                found.append(PlayNode(FOLDER, name, path, children=children))
        elif item.get("type") == "file":  # "hidden" entries are the site's own
            node = _file(item, files, path, base, version)
            if node is not None:
                found.append(node)
    return tuple(found)


def _lifted(nodes: tuple[PlayNode, ...]) -> tuple[PlayNode, ...]:
    """The nodes one folder up."""
    return tuple(replace(node, path=node.path[1:], children=_lifted(node.children)) for node in nodes)


def parse_manifest(data: Any, code: str, base: str) -> tuple[PlayNode, ...]:
    """A work's files from ``ziptree.json``; ``base`` is the address its files are under.

    The archive's own folder, around everything else, says nothing: its contents come up a level."""
    data = _dict(data)
    if data.get("workno") not in (None, code):
        return ()
    revision = _text(data.get("revision"))
    version = f"?v={revision}" if re.fullmatch(r"[0-9A-Za-z_-]{1,64}", revision) else ""
    nodes = _nodes(_list(data.get("tree")), _dict(data.get("playfile")), (), base, version)
    if len(nodes) == 1 and nodes[0].is_folder:
        nodes = _lifted(nodes[0].children)
    return nodes
