"""The picture files behind the audio player's page (``backdrops`` says which one).

A work's picture is its downloaded copy when there is one, else fetched once and kept in the image cache, the
last used of them.  A picture picked from the device is copied into the data folder, since the original may be
moved or lie where the app cannot look again.  Everything here blocks.
"""
from __future__ import annotations

import glob
import hashlib
import os
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from functools import cached_property
from pathlib import Path

from ..i18n import tr
from ..logging_setup import get_logger
from . import works
from .asmr.models import IMAGE, Node, files
from .backdrops import AUTO, COVER, DEVICE, NONE, WORK
from .image_cache import SearchImageCache
from .image_size import EXTENSIONS, SYSTEM_KINDS, image_kind, image_size

logger = get_logger(__name__)

LIMIT = 24 * 1024 * 1024  # as the preview of a work's pictures
DEVICE_LIMIT = 48 * 1024 * 1024  # a phone's own photos can be larger
MOST_PIXELS = 50_000_000  # decoding a larger one may take more memory than a phone has
KEPT_BYTES = 200 * 1024 * 1024
HEADS = (64 * 1024, 1024 * 1024)  # read to learn a picture's size: a few keep a lot before it
LOOKED_AT = 8  # pictures of a work on the site whose size is asked for
LOOKED_AT_HERE = 60
_BYTES_A_PIXEL = {"png": 1.8, "bmp": 3.0, "webp": 0.2, "gif": 0.6}  # roughly; a JPEG 0.35


@dataclass(frozen=True, slots=True)
class Picture:
    """What was found: ``source`` COVER or NONE come without a file."""

    source: str
    path: str = ""
    name: str = ""
    width: int = 0
    height: int = 0
    file_id: str = ""


def is_picture(node: Node) -> bool:
    return node.kind == IMAGE or not node.is_folder and node.ext in EXTENSIONS


def _can_show(kind: str, width: int, height: int) -> bool:
    """A JPEG is decoded no larger than it is shown: a camera's largest will do."""
    return bool(kind) and 0 < width * height <= MOST_PIXELS * (4 if kind == "jpg" else 1)


# ── the device's pictures ────────────────────────────────────────────────────

def device_folder() -> Path:
    from ..paths import app_data_dir

    return app_data_dir() / "backdrops"


def device_picture(name: str) -> str:
    path = device_folder() / os.path.basename(name or "")
    return str(path) if name and path.is_file() else ""


def keep_device_picture(data: bytes, *, system: bool = True) -> str:
    """Copy a picked picture; its name here. ``ValueError`` for what cannot be shown.

    ``system``: the client may leave a picture to the system's own decoders (``SYSTEM_KINDS``)."""
    kind = image_kind(data)
    width, height = image_size(data)
    if not width or kind in SYSTEM_KINDS and not system:
        raise ValueError(tr("Not a picture this page can show. Choose a JPEG, PNG, WebP, GIF or BMP file.",
                            "不是可以显示的图片。请选择 JPEG、PNG、WebP、GIF 或 BMP 文件。",
                            "表示できる画像ではありません。JPEG、PNG、WebP、GIF、BMP のいずれかを選んでください。"))
    if not _can_show(kind, width, height):
        raise ValueError(tr(f"The picture is too large ({width} × {height}).", f"图片太大（{width} × {height}）。",
                            f"画像が大きすぎます（{width} × {height}）。"))
    name = f"{hashlib.sha256(data).hexdigest()[:20]}.{kind}"
    path = device_folder() / name
    if not path.is_file():
        _write(path, data)
    return name


def forget_device_pictures(used: set[str]) -> None:
    """Delete the copies nothing shows any more."""
    folder = device_folder()
    for path in folder.iterdir() if folder.is_dir() else ():
        if path.is_file() and path.name not in used:
            path.unlink(missing_ok=True)


def forget_left_over() -> None:
    """For a server as it starts: what a browser picked for a work ended with its page, and none is open yet."""
    from ..config import app_config
    from .backdrops import WorkBackdrops, everywhere
    from .play_history import PlayHistory

    if device_folder().is_dir():
        kept = WorkBackdrops(PlayHistory(app_config.history_db_path)).device_pictures()  # (a window's, before)
        forget_device_pictures(kept | {everywhere().picture})


# ── a work's pictures ────────────────────────────────────────────────────────

def cache_folder() -> Path:
    from ..config import app_config

    return Path(app_config.image_cache_dir) / "backdrop"


def _kept(work_key: str, file_id: str = "*", mark: str = "*") -> Path | None:
    """The kept file of a work's picture; ``mark`` AUTO: the one found to have the most pixels."""
    part = SearchImageCache._safe_segment
    file_id = file_id if file_id == "*" else part(file_id)
    found = glob.glob(str(cache_folder() / f"{glob.escape(part(work_key))}@{file_id}@{mark}.*"))
    for path in map(Path, found):
        if path.suffix != ".tmp":
            return path
    return None


def store(work_key: str, node: Node, data: bytes, mark: str = WORK) -> str:
    """Keep a work's picture in the cache; ``""`` for what cannot be shown."""
    kept = _kept(work_key, node.file_id)
    if kept is not None and mark in (WORK, kept.name.split("@")[2].split(".")[0]):
        return str(kept)
    kind = image_kind(data)
    if not _can_show(kind, *image_size(data)):
        return ""
    part = SearchImageCache._safe_segment
    path = cache_folder() / f"{part(work_key)}@{part(node.file_id)}@{mark}.{kind}"
    _write(path, data)
    _trim(path)
    return str(path)


def _trim(newest: Path) -> None:
    """The pictures used longest ago go once they take more than ``KEPT_BYTES``."""
    kept = []
    for path in cache_folder().iterdir():
        try:
            kept.append((path != newest, -path.stat().st_mtime, path.stat().st_size, path))
        except OSError:
            continue
    total = 0
    for _other, _age, size, path in sorted(kept):
        total += size
        if total > KEPT_BYTES and path != newest:
            path.unlink(missing_ok=True)


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(handle, "wb") as file:
            file.write(data)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def _described(source: str, path: str, name: str = "", file_id: str = "") -> Picture:
    with open(path, "rb") as handle:
        width, height = image_size(handle.read(HEADS[-1]))
    return Picture(source, path, name, width, height, file_id)


def _used(source: str, path: Path, name: str = "") -> Picture:
    os.utime(path)
    return _described(source, str(path), name, path.name.split("@")[1])


class WorkPictures:
    """The pictures of one work: ``nodes`` are the files its queue knows."""

    def __init__(self, work_key: str, nodes: tuple[Node, ...], manager):
        self.key, self.nodes, self.manager = work_key, nodes, manager
        self.site = works.site_of(work_key)
        self.work_id = self.site.parse(work_key)[0]
        self.sure = True  # every picture looked at said how large it is

    @cached_property
    def shown(self) -> list[Node]:
        """Those that can be read (DLsite Play keeps its own for its viewer)."""
        found = self._readable(self.nodes)
        online = any(node.stream_url or node.download_url for node in files(self.nodes))
        if found or online or not self.site.downloads or not self.site.enabled():
            return found
        try:  # a queue from the library knows the downloaded files only
            return self._readable(self.site.tracks(self.work_id))
        except Exception:
            logger.debug("The work's files could not be read", exc_info=True)
            return []

    def _readable(self, nodes: tuple[Node, ...]) -> list[Node]:
        return [node for node in files(nodes) if is_picture(node) and (self.site.downloads or node.stream_url)]

    def by_pixels(self) -> list[Node]:
        """Those with the most pixels first.  A site is asked about the likeliest few only, by the size of
        their files; one whose size in pixels is not known is left out."""
        likely = sorted(self.shown, key=lambda node: -node.size / _BYTES_A_PIXEL.get(node.ext, 0.35))
        likely = likely[:LOOKED_AT if any(node.size for node in likely) else LOOKED_AT_HERE]
        if len(likely) < 2:
            return likely
        with ThreadPoolExecutor(max_workers=4, thread_name_prefix="backdrop") as pool:
            sizes = list(pool.map(self._size, likely))
        self.sure = None not in sizes
        counted = [(-size[0] * size[1], index) for index, size in enumerate(sizes)
                   if size and 0 < size[0] * size[1] <= MOST_PIXELS]
        return [likely[index] for _pixels, index in sorted(counted)]

    def _size(self, node: Node) -> tuple[int, int] | None:
        """None: it could not be read this time."""
        try:
            for length in HEADS:
                data = self.site.file_head(self.work_id, node, self.manager, length)
                size = image_size(data)
                if size[0] or not image_kind(data) or len(data) < length:
                    break
            return size
        except Exception:
            logger.debug("Could not look at %s", node.title, exc_info=True)
            return None

    def file(self, node: Node, mark: str = WORK) -> Picture | None:
        """One of them as a file here; None when it cannot be had."""
        copy = self.site.local_copy(self.work_id, node, self.manager)
        if copy:
            found = _described(mark, copy, node.title, node.file_id)
            if found.width:
                return found
        kept = _kept(self.key, node.file_id)
        if kept is not None:
            if mark == AUTO and f"@{AUTO}." not in kept.name:
                kept = kept.replace(kept.with_name(kept.name.replace(f"@{WORK}.", f"@{AUTO}.")))
            return _used(mark, kept, node.title)
        try:
            data = self.site.file_bytes(self.work_id, node, self.manager, LIMIT)
            path = store(self.key, node, data, mark) if data else ""
        except Exception:
            logger.info("The picture %s could not be loaded", node.title, exc_info=True)
            return None
        return _described(mark, path, node.title, node.file_id) if path else None

    def _known(self, file_id: str) -> Node | None:
        """Among the queue's own files, without asking the site."""
        return next((node for node in self._readable(self.nodes) if node.file_id == file_id), None)

    def chosen(self, file_id: str) -> Picture | None:
        node = self._known(file_id)
        if node is None and (kept := _kept(self.key, file_id)) is not None:
            return _used(WORK, kept)
        node = node or next((node for node in self.shown if node.file_id == file_id), None)
        return self.file(node) if node is not None else None

    def automatic(self) -> Picture | None:
        """The one with the most pixels; found once, it is taken again without asking the site."""
        kept = _kept(self.key, mark=AUTO)
        if kept is not None:
            node = self._known(kept.name.split("@")[1])
            return _used(AUTO, kept, node.title if node is not None else "")
        for place, node in enumerate(self.by_pixels()[:3]):
            # Remembered only when nothing failed on the way: another time a larger one may load.
            found = self.file(node, AUTO if self.sure and not place else WORK)
            if found is not None:
                return replace(found, source=AUTO)
        return None


def find(tries, pictures: WorkPictures, unreadable: set[str] = frozenset()) -> Picture:
    """The first picture of ``tries`` (``backdrops.Look``) that can be had; the cover when none can.

    ``unreadable``: files the client could not decode."""
    for source, picture in tries:
        found = None
        if source in (NONE, COVER):
            return Picture(source)
        if source == DEVICE:
            path = device_picture(picture)
            found = _described(DEVICE, path) if path else None
        elif source == AUTO:
            found = pictures.automatic()
        elif source == WORK:
            found = pictures.chosen(picture)
        if found is not None and found.width and found.path not in unreadable:
            return found
    return Picture(COVER)
