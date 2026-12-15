"""Read ASMR.one / Kikoeru JSON into plain records. Never trust a field's type."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ...i18n import current_language
from ..rating import RATING_ECCHI, RATING_GENERAL
from ..search.models import SearchVideo
from . import (AUDIO_EXTENSIONS, PREFIX, SOURCE, SUBTITLE_EXTENSIONS, extension, file_id_from_hash, file_key,
               is_custom, media_url, rj_code, server_cover, watch_url, work_key)

AUDIO = "audio"
TEXT = "text"
IMAGE = "image"
FOLDER = "folder"
OTHER = "other"
_LOCALES = {"zh": "zh-cn", "en": "en-us", "ja": "ja-jp"}


def _int(value: Any) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return 0


def _float(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _text(value: Any) -> str:
    return str(value).strip() if isinstance(value, (str, int, float)) else ""


def localized(item: dict, fallback: str = "") -> str:
    """A tag's or circle's name in the interface language when the site has one."""
    names = item.get("i18n") if isinstance(item, dict) else None
    if isinstance(names, dict):
        entry = names.get(_LOCALES.get(current_language(), "zh-cn"))
        if isinstance(entry, dict) and _text(entry.get("name")):
            return _text(entry.get("name"))
    return _text(item.get("name") if isinstance(item, dict) else "") or fallback


@dataclass(frozen=True)
class Tag:
    tag_id: int
    name: str
    count: int = 0


@dataclass(frozen=True)
class Person:
    """A circle (numeric id) or a voice actor (UUID)."""

    person_id: str
    name: str
    count: int = 0


@dataclass
class Work:
    work_id: int
    title: str
    code: str = ""
    circle: Person | None = None
    vas: tuple[Person, ...] = ()
    tags: tuple[Tag, ...] = ()
    release: str = ""
    added: str = ""
    duration: int = 0
    rating: float = 0.0
    rate_count: int = 0
    reviews: int = 0
    downloads: int = 0
    price: int = 0
    age: str = ""  # general / r15 / adult
    has_subtitle: bool = False
    cover: str = ""
    thumbnail: str = ""
    raw: dict[str, Any] = field(default_factory=dict, repr=False)

    @property
    def key(self) -> str:
        return work_key(self.work_id)

    @property
    def adult(self) -> bool:
        return self.age != "general"

    def search_video(self) -> SearchVideo:
        """The card shape the shared grids, bookmarks and history read."""
        circle = self.circle
        return SearchVideo(
            video_id=self.key, title=self.title,
            author_username=circle.person_id if circle else "", author_name=circle.name if circle else "",
            published_at=self.release, likes=self.downloads, views=self.downloads, duration=float(self.duration),
            comments=self.reviews, rating=RATING_GENERAL if self.age == "general" else RATING_ECCHI,
            tags=tuple(tag.name for tag in self.tags), characters=tuple(va.name for va in self.vas),
            thumbnail_url=self.thumbnail or self.cover, source_url=watch_url(self.key), slug=self.code,
            source_kind=SOURCE, download_video_id=self.key, downloadable=True, raw=self.metadata(), likes_known=False,
        )

    def metadata(self) -> dict[str, Any]:
        """Iwara-shaped stable fields for rules, history and the library."""
        circle = self.circle
        return {
            "id": self.key, "title": self.title, "source_url": watch_url(self.key), "provider": SOURCE,
            "createdAt": self.release, "rating": RATING_GENERAL if self.age == "general" else RATING_ECCHI,
            # The circle's name in both: download rows, the library and file names show it.
            "user": {"username": circle.name if circle else "", "name": circle.name if circle else ""},
            "numViews": self.downloads, "numLikes": None, "numComments": self.reviews,
            "tags": [tag.name for tag in self.tags], "file": {"duration": self.duration},
            "asmr": {
                "work_id": self.work_id, "code": self.code, "circle": circle.name if circle else "",
                "circle_id": circle.person_id if circle else "", "vas": [va.name for va in self.vas],
                "rating": self.rating, "rate_count": self.rate_count, "age": self.age,
                "has_subtitle": self.has_subtitle, "release": self.release, "cover": self.cover,
            },
        }


def _person(item: Any) -> Person | None:
    if not isinstance(item, dict):
        return None
    person_id = _text(item.get("id"))
    name = localized(item)
    return Person(person_id, name, _int(item.get("count"))) if person_id and name else None


def parse_tag(item: Any) -> Tag | None:
    if not isinstance(item, dict):
        return None
    tag_id = _int(item.get("id"))
    name = localized(item)
    return Tag(tag_id, name, _int(item.get("count"))) if tag_id and name else None


def parse_people(items: Any) -> list[Person]:
    return [person for person in map(_person, items if isinstance(items, list) else []) if person]


def parse_tags(items: Any) -> list[Tag]:
    return [tag for tag in map(parse_tag, items if isinstance(items, list) else []) if tag]


def parse_work(item: Any) -> Work | None:
    if not isinstance(item, dict):
        return None
    work_id = _int(item.get("id"))
    title = _text(item.get("title"))
    if work_id <= 0 or not title:
        return None
    circle = _person(item.get("circle")) or (
        Person(_text(item.get("circle_id")), _text(item.get("name"))) if _text(item.get("circle_id")) and
        _text(item.get("name")) else None)
    age = _text(item.get("age_category_string")).lower() or ("adult" if item.get("nsfw") else "general")
    return Work(
        work_id=work_id, title=title, code=_text(item.get("source_id")) or rj_code(work_id), circle=circle,
        vas=tuple(parse_people(item.get("vas"))), tags=tuple(parse_tags(item.get("tags"))),
        release=_text(item.get("release")), added=_text(item.get("create_date") or item.get("created_at"))[:10],
        duration=_int(item.get("duration")), rating=round(_float(item.get("rate_average_2dp")), 2),
        rate_count=_int(item.get("rate_count")), reviews=_int(item.get("review_count")),
        downloads=_int(item.get("dl_count")), price=_int(item.get("price")), age=age,
        has_subtitle=bool(item.get("has_subtitle")),
        cover=media_url(item.get("mainCoverUrl")) or server_cover(work_id),
        thumbnail=(media_url(item.get("thumbnailCoverUrl")) or media_url(item.get("samCoverUrl"))
                   or server_cover(work_id, "240x240")),
        raw=item,
    )


@dataclass(frozen=True)
class Node:
    """One entry of a work's track tree; ``path`` holds the folders above it."""

    kind: str
    title: str
    path: tuple[str, ...] = ()
    file_id: str = ""
    duration: float = 0.0
    size: int = 0
    stream_url: str = ""
    download_url: str = ""
    low_url: str = ""
    children: tuple["Node", ...] = ()
    # Another file of the folder differs only in case (Track01.wav / track01.wav): on Windows and
    # macOS they would be one file, so the saved name gets a tag.
    clash: bool = False
    clash_dirs: tuple[int, ...] = ()  # the folders of ``path`` that clash the same way (Voice / voice)
    depth: int = 0  # how many folders deep the work's files go

    @property
    def ext(self) -> str:
        return extension(self.title)

    @property
    def is_folder(self) -> bool:
        return self.kind == FOLDER

    @property
    def is_audio(self) -> bool:
        return self.kind == AUDIO or (self.kind != FOLDER and self.ext in AUDIO_EXTENSIONS)

    @property
    def is_subtitle(self) -> bool:
        return not self.is_folder and self.ext in SUBTITLE_EXTENSIONS

    @property
    def relative_path(self) -> str:
        return "/".join((*self.path, self.title))

    @property
    def folder(self) -> str:
        return "/".join(self.path)

    def key(self, work_id: int) -> str:
        return file_key(work_id, self.file_id)


def _safe_part(text: str) -> str:
    """A folder or file name from the site, never a path of its own."""
    return text.replace("/", "／").replace("\\", "＼").strip() or "_"


def parse_tree(items: Any, path: tuple[str, ...] = (), depth: int = 0,
               clash_dirs: tuple[int, ...] = ()) -> tuple[Node, ...]:
    if not isinstance(items, list) or depth > 32:
        return ()
    names: dict[str, set[str]] = {}
    for item in items:  # folders of this level whose names differ only in case
        if isinstance(item, dict) and _text(item.get("type")).lower() == FOLDER:
            title = _safe_part(_text(item.get("title")))
            names.setdefault(same_name(title), set()).add(title)
    nodes = []
    custom = is_custom()
    for item in items:
        if not isinstance(item, dict):
            continue
        kind = _text(item.get("type")).lower() or OTHER
        title = _safe_part(_text(item.get("title")))
        if title in (".", ".."):
            continue
        if kind == FOLDER:
            mine = (*clash_dirs, len(path)) if len(names.get(same_name(title), ())) > 1 else clash_dirs
            children = parse_tree(item.get("children"), (*path, title), depth + 1, mine)
            nodes.append(Node(FOLDER, title, path, children=children, clash_dirs=clash_dirs))
            continue
        file_id = file_id_from_hash(item.get("hash"), shift=custom)
        if not file_id:
            continue
        nodes.append(Node(
            kind if kind in (AUDIO, TEXT, IMAGE) else OTHER, title, path, file_id=file_id,
            duration=_float(item.get("duration")), size=_int(item.get("size")),
            stream_url=media_url(item.get("mediaStreamUrl")), download_url=media_url(item.get("mediaDownloadUrl")),
            low_url=media_url(item.get("streamLowQualityUrl")), clash_dirs=clash_dirs,
        ))
    folded: dict[str, set[str]] = {}
    for node in nodes:
        if not node.is_folder:
            folded.setdefault(same_name(node.title), set()).add(node.title)
    from dataclasses import replace

    nodes = [replace(node, clash=True) if not node.is_folder and len(folded[same_name(node.title)]) > 1 else node
             for node in nodes]
    if depth == 0:  # every node learns how deep the work's folders go (its Windows path budget)
        nodes = list(_with_depth(tuple(nodes), _deepest(tuple(nodes))))
    return tuple(nodes)


def same_name(title: str) -> str:
    """Names one file system folds together: case (Windows, macOS) and Unicode forms (macOS)."""
    import unicodedata

    return unicodedata.normalize("NFC", title).casefold()


def _deepest(nodes: tuple[Node, ...]) -> int:
    return max((len(node.path) if not node.is_folder else _deepest(node.children) for node in nodes), default=0)


def _with_depth(nodes: tuple[Node, ...], depth: int) -> tuple[Node, ...]:
    from dataclasses import replace

    return tuple(replace(node, depth=depth, children=_with_depth(node.children, depth)) for node in nodes)


def files(nodes: tuple[Node, ...]) -> list[Node]:
    """Every file of a tree in display order."""
    found: list[Node] = []
    for node in nodes:
        if node.is_folder:
            found.extend(files(node.children))
        else:
            found.append(node)
    return found


def is_key(key: str) -> bool:
    return str(key or "").startswith(PREFIX)
