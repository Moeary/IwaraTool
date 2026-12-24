"""What the audio player shows (``stores/audio.py`` keeps it)."""
from __future__ import annotations

from dataclasses import dataclass, field

import flet as ft

from ...core.asmr import lyrics as asmr_lyrics
from ...core.asmr.playback import Track


@ft.observable
@dataclass
class AudioState:
    work_key: str = ""
    work_title: str = ""
    cover: str = ""
    tracks: tuple[Track, ...] = ()  # in the order they play
    sources: tuple[str, ...] = ()  # one playable address per track
    index: int = 0
    serial: int = 0  # a new queue: the host mounts a new player
    loading: bool = False
    error: str = ""
    playing: bool = False
    position: int = 0  # ms
    duration: int = 0
    lyrics: tuple[asmr_lyrics.Line, ...] = ()
    lyric: int = -1  # the line spoken, -1 between lines
    near: int = -1  # the last line begun: the subtitle panel stays on it between lines
    volume: float = 100.0  # 0–100, shared with the video players
    fade: float = 1.0  # the part of it that is heard: less just before the sleep timer stops the queue
    subtitle: str = ""  # the name of the file the lines come from
    subtitle_from: str = "auto"  # "auto" (matched by name) / "work" (another of its files) / "device"
    subtitle_id: str = ""  # the work's file shown
    shift: int = 0  # ms the lines are moved: above 0 later
    lyrics_state: str = ""  # "" while loading, "none" (no lines in the file) or "failed"
    expanded: bool = False
    start_index: int = 0
    loop: str = "off"  # off / one / all
    shuffle: bool = False
    rate: float = 1  # how fast it plays, until the app closes
    panel: str = ""  # what the full view shows: "cover" / "lyrics" / "queue" / "marks", "" = by its shape and the track
    revision: int = field(default=0)


@ft.observable
@dataclass
class NowPlaying:
    """Changes only with the track: pages that mark the playing file subscribe to this, not to the
    position updates twice a second."""
    work_key: str = ""
    track_key: str = ""


class PlayerRef:
    """Holds the mounted player; hashable by identity, as the sleep timer keeps refs in a set."""

    __slots__ = ("current", "__weakref__")

    def __init__(self):
        self.current = None
