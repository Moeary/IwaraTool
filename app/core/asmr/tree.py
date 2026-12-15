"""Choose what to play and download from a work's folder tree.

A work usually holds the same tracks several times (WAV and MP3, with and
without sound effects) beside scripts, subtitles and pictures. The *main
folder* is the one a listener most likely wants: the folder with the most
tracks, ties settled by the preferred audio format and then by how many of
its tracks have subtitles. The default download keeps every track once: the
main folder's copy first, then the best-format copy of any track only found
elsewhere (bonus tracks), plus the subtitles that belong to them.

Subtitle matching follows the order other Kikoeru clients settled on: the
same folder and name first, then the same name anywhere in the work.
"""
from __future__ import annotations

import re

import unicodedata
from dataclasses import dataclass

from . import AUDIO_EXTENSIONS, SUBTITLE_EXTENSIONS, extension
from .models import IMAGE, TEXT, Node, files

DEFAULT_ORDER = ("mp3", "flac", "wav", "m4a", "opus", "aac", "ogg")


def format_order(value: object = None) -> tuple[str, ...]:
    """The preferred audio formats from a comma list; unknown entries are dropped."""
    if value is None:
        from ...config import app_config

        value = app_config.asmr_format_order
    order = []
    for part in str(value or "").replace(" ", "").lower().split(","):
        if part in AUDIO_EXTENSIONS and part not in order:
            order.append(part)
    return tuple(order) or DEFAULT_ORDER


def _rank(name: str, order: tuple[str, ...]) -> int:
    ext = extension(name)
    return order.index(ext) if ext in order else len(order)


def stem(name: str) -> str:
    """``Track01.wav.vtt`` and ``Track01.lrc`` both give ``track01``."""
    text = unicodedata.normalize("NFKC", str(name or "")).strip()
    for extensions in (SUBTITLE_EXTENSIONS, AUDIO_EXTENSIONS):
        if extension(text) in extensions:
            text = text.rsplit(".", 1)[0]
    return "".join(text.split()).casefold()


@dataclass(frozen=True)
class MainFolder:
    path: str  # "" for the work's top level
    tracks: int


def _folders(nodes: tuple[Node, ...]) -> dict[str, list[Node]]:
    """Folder path → its own files, in tree order (the top level is ``""``)."""
    found: dict[str, list[Node]] = {}
    for node in files(nodes):
        found.setdefault(node.folder, []).append(node)
    return found


def main_folder(nodes: tuple[Node, ...], order: tuple[str, ...] | None = None) -> MainFolder | None:
    order = order or format_order()
    best = None
    best_score = None
    for path, entries in _folders(nodes).items():
        audio = [node for node in entries if node.is_audio]
        if not audio:
            continue
        stems = {stem(node.title) for node in entries if node.is_subtitle}
        rank = min(_rank(node.title, order) for node in audio)
        subtitled = sum(1 for node in audio if stem(node.title) in stems)
        score = (len(audio), -rank, subtitled)
        if best_score is None or score > best_score:
            best, best_score = MainFolder(path, len(audio)), score
    return best


def tracks_in(nodes: tuple[Node, ...], folder: str) -> list[Node]:
    """The audio files directly in ``folder``: the play queue for a track there."""
    return [node for node in files(nodes) if node.is_audio and node.folder == folder]


def subtitle_for(nodes: tuple[Node, ...], track: Node) -> Node | None:
    """The subtitle file that belongs to ``track``, or None."""
    name = stem(track.title)
    if not name:
        return None
    candidates = [node for node in files(nodes) if node.is_subtitle and stem(node.title) == name]
    if not candidates:
        return None
    same_folder = [node for node in candidates if node.folder == track.folder]
    # Subtitles kept apart (Subtitles/Disc 2) go with the track on the same disc.
    disc = _disc(track.folder)
    same_disc = [node for node in candidates if _disc(node.folder) == disc] if disc else []
    # Never a subtitle that plainly belongs to another disc; a shared one without a disc is fine.
    fallback = [node for node in candidates if not _disc(node.folder) or _disc(node.folder) == disc]
    pool = same_folder or same_disc or fallback
    if not pool:
        return None
    # Track01.wav and track01.wav side by side: each takes the subtitle named exactly like it.
    raw = {track.title, track.title.rsplit(".", 1)[0]}
    pool = [node for node in pool if node.title.rsplit(".", 1)[0] in raw] or pool
    # A timed format first: LRC and VTT scroll, SRT too; ASS last.
    return min(pool, key=lambda node: SUBTITLE_EXTENSIONS.index(node.ext))


_DISC = re.compile(r"(?i)(?:\b(?:disc|disk|cd|dvd|vol(?:ume)?|part)[\s._-]*\d+\b|^d\d+$|"
                   r"(?:ディスク|枚目|巻|卷)\s*\d*|\d+\s*(?:枚目|巻|卷))")


def _disc(folder: str) -> str:
    """The disc (or volume) marks of a folder path: ``Disc 2`` and ``CD2`` hold different tracks;
    ``Disc 2 WAV`` is the same disc as ``Disc 2``."""
    return "/".join(" ".join(match.group(0).casefold().split()) for part in folder.split("/")
                    if (match := _DISC.search(part)))


# Folders that hold another version of the same tracks: a format, a bit depth, with or without
# sound effects or music.  Folders apart from these (本編 / 特典) hold different tracks.
_VARIANT = re.compile(r"(?i)(?<![a-z])(?:mp3|wav|flac|m4a|aac|ogg|opus|alac|ape|wma|hi-?res|se|bgm|sfx|"
                      r"\d+\s*(?:k?hz|bit|kbps))(?![a-z])|ハイレゾ|高音質|効果音|效果音|音效")


_LEFTOVER = re.compile(r"(?i)有り|あり|無し|なし|有|無|无|版|バージョン|(?<![a-z])(?:on|off|with|without|no|ver)(?![a-z])|[\s._\-()\[\]（）【】]+")


def _without_variants(folder: str) -> str:
    """The folder path with format and effects marks taken out of each name: ``Disc 1 WAV`` keeps
    ``disc 1``, ``本編 MP3`` keeps ``本編``, ``SE有り`` goes."""
    kept = []
    for part in folder.split("/"):
        if _VARIANT.search(part):
            part = _LEFTOVER.sub(" ", _VARIANT.sub(" ", part)).strip()
        if part:
            kept.append(" ".join(part.casefold().split()))
    return "/".join(kept)


def track_order(node: Node) -> tuple:
    """Where a track goes in a work's play order: its content folder, then its name with numbers
    compared as numbers."""
    name = [int(part) if part.isdigit() else part.casefold() for part in re.split(r"(\d+)", stem(node.title))]
    return _without_variants(node.folder), [(isinstance(part, int), part) for part in name]


def default_selection(nodes: tuple[Node, ...], *, order: tuple[str, ...] | None = None,
                      subtitles: bool = True, texts: bool = True, images: bool = True,
                      usable=None) -> list[Node]:
    """Every track once (main folder first, best format otherwise) and its extras, in tree order."""
    order = order or format_order()
    main = main_folder(nodes, order)
    audio = [node for node in files(nodes) if node.is_audio]
    if usable is not None:
        # A version that cannot be used here (no address) makes way for one that can.
        audio = [node for node in audio if usable(node)] or audio
    chosen: dict[str, Node] = {}
    # The preferred format first for each track (a track only in another format still comes in),
    # then the main folder among versions of the same format.
    for node in sorted(audio, key=lambda n: (_rank(n.title, order), 0 if main and n.folder == main.path else 1)):
        # Same-named tracks in two formats (or with / without effects) are one track; on two
        # discs, or in two content folders (本編 / 特典), they are two.
        # Names that differ only in case are two files, not two versions of one.
        folder = node.folder if node.clash_dirs else _without_variants(node.folder)  # Voice / voice: two folders
        chosen.setdefault((folder, node.title if node.clash else stem(node.title)), node)
    picked = {node.file_id for node in chosen.values()}
    if subtitles:
        for node in chosen.values():
            match = subtitle_for(nodes, node)
            if match:
                picked.add(match.file_id)
    for node in files(nodes):
        if node.is_audio or node.is_subtitle or node.is_folder:
            continue
        if (texts and node.kind == TEXT) or (images and node.kind == IMAGE):
            picked.add(node.file_id)
    return [node for node in files(nodes) if node.file_id in picked]


def recommended(nodes: tuple[Node, ...]) -> list[Node]:
    """``default_selection`` with the extras the settings ask for: what a work page ticks first,
    its "Recommended files" and a whole work queued from a card all agree."""
    from ...config import app_config

    known = any(node.download_url for node in files(nodes))
    return default_selection(nodes, subtitles=bool(app_config.asmr_download_subtitles),
                             texts=bool(app_config.asmr_download_texts), images=bool(app_config.asmr_download_images),
                             usable=(lambda node: bool(node.download_url)) if known else None)


def find(nodes: tuple[Node, ...], file_id: str) -> Node | None:
    return next((node for node in files(nodes) if node.file_id == str(file_id)), None)


def total_size(selection: list[Node]) -> int:
    return sum(max(0, node.size) for node in selection)
