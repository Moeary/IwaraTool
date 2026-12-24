"""What the audio player needs from a work: its queue and each track's subtitle lines (blocking)."""
from __future__ import annotations

import os
from dataclasses import dataclass

from . import AUDIO_EXTENSIONS
from . import tree as asmr_tree
from .lyrics import MAX_BYTES, Line, decode, parse
from .models import Node


@dataclass(frozen=True, slots=True)
class Track:
    key: str
    title: str
    duration: float = 0.0
    subtitle: Node | None = None
    folder: str = ""

    @property
    def name(self) -> str:
        """The title without the file's extension, which says nothing about what is heard."""
        base, _dot, extension = self.title.rpartition(".")
        return base if base.strip() and extension.lower() in AUDIO_EXTENSIONS else self.title


def queue(work_id: int, nodes: tuple[Node, ...], start: Node | None = None) -> tuple[list[Track], int]:
    """The tracks to play and where to start: the folder of ``start``, else the work's tracks."""
    if start is None or not start.is_audio:
        # The work's own "Play": every track once, each in the preferred format (a track only in
        # another format comes in that one), in the work's order.  A track picked by hand plays
        # with its own folder as it is.
        # Online, a version without an address makes way for one with (offline nodes have none).
        online = any(node.stream_url or node.download_url for node in asmr_tree.files(nodes))
        usable = (lambda node: bool(node.stream_url or node.download_url)) if online else None
        tracks = [node for node in asmr_tree.default_selection(nodes, subtitles=False, texts=False, images=False,
                                                               usable=usable) if node.is_audio]
        # Content folders in the work's own order (Main before Bonus), and within one, track order
        # whichever format folder each track came from (WAV/03 after MP3/01, 02).
        groups: dict[str, int] = {}
        for node in asmr_tree.files(nodes):
            if node.is_audio:
                groups.setdefault(asmr_tree.track_order(node)[0], len(groups))
        tracks.sort(key=lambda node: (groups.get(asmr_tree.track_order(node)[0], 0), asmr_tree.track_order(node)[1]))
    else:
        tracks = asmr_tree.tracks_in(nodes, start.folder)
    tracks = tracks or [node for node in asmr_tree.files(nodes) if node.is_audio]
    found = [Track(node.key(work_id), node.title, node.duration, asmr_tree.subtitle_for(nodes, node), node.folder)
             for node in tracks]
    index = next((i for i, node in enumerate(tracks) if start is not None and node.file_id == start.file_id), 0)
    return found, index


def file_bytes(node: Node, local_path: str = "", limit: int = MAX_BYTES) -> bytes:
    """A small file of the work (subtitle, script, picture): the downloaded copy when there is one,
    else from the site; ``b""`` when it is larger than ``limit`` or has no address."""
    if local_path and os.path.isfile(local_path):
        with open(local_path, "rb") as handle:
            data = handle.read(limit + 1)
        return b"" if len(data) > limit else data
    from .client import open_file

    url = node.download_url or node.stream_url
    if not url:
        return b""
    from ..playback.preview_stream import _download_proxies

    return _bounded(open_file(url, timeout=30, proxies=_download_proxies()), limit)  # as the tracks stream


def file_bytes_at(session, url: str, limit: int = MAX_BYTES) -> bytes:
    """A small file the paired NAS serves (its signed media address)."""
    # The pairing token rides on this session: never follow the NAS somewhere else.
    return _bounded(session.get(url, stream=True, timeout=30, allow_redirects=False), limit)


def file_head(node: Node, local_path: str = "", size: int = 64 * 1024) -> bytes:
    """The first ``size`` bytes of a file of the work, from where ``file_bytes`` would take it."""
    if local_path and os.path.isfile(local_path):
        with open(local_path, "rb") as handle:
            return handle.read(size)
    from ..playback.preview_stream import _download_proxies
    from .client import open_file

    url = node.download_url or node.stream_url
    if not url:
        return b""
    return _beginning(open_file(url, headers=_range(size), timeout=30, proxies=_download_proxies()), size)


def file_head_at(session, url: str, size: int = 64 * 1024) -> bytes:
    """The first ``size`` bytes of a file the paired NAS serves."""
    return _beginning(session.get(url, headers=_range(size), stream=True, timeout=30, allow_redirects=False), size)


def subtitle_lines(work_id: int, node: Node, local_path: str = "") -> list[Line]:
    """The subtitle's timed lines: from the downloaded copy when there is one, else from the site."""
    data = file_bytes(node, local_path)
    return parse(decode(data), node.ext) if data else []


def subtitle_lines_at(session, url: str, ext: str) -> list[Line]:
    """The lines of a subtitle the paired NAS serves (its signed media address)."""
    return parse(decode(file_bytes_at(session, url)), ext)


def _range(size: int) -> dict[str, str]:
    return {"Range": f"bytes=0-{size - 1}"}


def _beginning(response, size: int) -> bytes:
    """The first ``size`` bytes of the body, also from a server that sends the whole file."""
    try:
        if response.status_code >= 400:
            raise OSError(f"HTTP {response.status_code}")
        data = b""
        for chunk in response.iter_content(16 * 1024):
            data += chunk
            if len(data) >= size:
                break
        return data[:size]
    finally:
        response.close()


def _bounded(response, limit: int = MAX_BYTES) -> bytes:
    """The body, or ``b""`` for one over ``limit``; an HTTP error raises (it may pass: retried)."""
    try:
        if response.status_code >= 400:
            raise OSError(f"HTTP {response.status_code}")
        chunks, size = [], 0
        for chunk in response.iter_content(64 * 1024):
            chunks.append(chunk)
            size += len(chunk)
            if size > limit:
                return b""
        return b"".join(chunks)
    finally:
        response.close()
