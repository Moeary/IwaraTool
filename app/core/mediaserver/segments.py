"""The parts of an episode worth skipping (intro, recap, credits, preview) and its chapters.

Where they come from, first that answers:

1. Jellyfin 10.10+'s media segments (``/MediaSegments/{id}``: its own detection or the Intro
   Skipper plugin);
2. Emby's chapter markers (``IntroStart`` / ``IntroEnd`` / ``CreditsStart``, from its intro detection);
3. chapters named like one (``OP``, ``Opening``, ``片头``, ``ED``, ``Credits``…), as many anime
   releases carry: from the chapter's start to the next chapter.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import quote

from ...i18n import tr
from ...logging_setup import get_logger
from . import client
from .client import JELLYFIN
from .models import Chapter, Item

logger = get_logger(__name__)

INTRO, OUTRO, RECAP, PREVIEW, COMMERCIAL = "Intro", "Outro", "Recap", "Preview", "Commercial"
KINDS = (INTRO, RECAP, OUTRO, PREVIEW, COMMERCIAL)
MIN_MS = 3000  # shorter than this is not worth a button

_NAMES = (
    (INTRO, re.compile(r"^(intro|opening( (credits|song|theme))?|op\s*\d*|opening\s*\d*|オープニング|片头曲?|片頭曲?|开场|開場)$", re.I)),
    (OUTRO, re.compile(r"^(outro|ending( (credits|song|theme))?|ed\s*\d*|ending\s*\d*|(end )?credits|エンディング|片尾曲?|片尾|演职员表)$", re.I)),
    (RECAP, re.compile(r"^(recap|previously( on.*)?|前情提要|前回のあらすじ|あらすじ)$", re.I)),
    (PREVIEW, re.compile(r"^(preview|next episode( preview)?|next time|予告|次回予告|下集预告|预告)$", re.I)),
)


@dataclass(frozen=True)
class Segment:
    kind: str
    start_ms: int
    end_ms: int

    def holds(self, position_ms: int) -> bool:
        return self.start_ms <= position_ms < self.end_ms - 1000


def skip_label(kind: str) -> str:
    return {
        INTRO: tr("Skip intro", "跳过片头", "イントロをスキップ"),
        OUTRO: tr("Skip credits", "跳过片尾", "エンディングをスキップ"),
        RECAP: tr("Skip recap", "跳过前情提要", "あらすじをスキップ"),
        PREVIEW: tr("Skip preview", "跳过预告", "予告をスキップ"),
        COMMERCIAL: tr("Skip ad", "跳过广告", "広告をスキップ"),
    }.get(kind, tr("Skip", "跳过", "スキップ"))


def _duration_ms(item: Item) -> int:
    return item.runtime_ticks // 10_000 if item.runtime_ticks else 0


def _tidy(found: list[Segment], duration_ms: int) -> tuple[Segment, ...]:
    tidy = []
    for segment in sorted(found, key=lambda s: s.start_ms):
        end = min(segment.end_ms, duration_ms) if duration_ms else segment.end_ms
        if segment.kind in KINDS and end - segment.start_ms >= MIN_MS:
            tidy.append(Segment(segment.kind, max(0, segment.start_ms), end))
    return tuple(tidy)


def from_markers(chapters: tuple[Chapter, ...], duration_ms: int) -> list[Segment]:
    """Emby's markers: IntroStart → IntroEnd, CreditsStart → the end."""
    starts = {c.marker: c.start_ms for c in chapters if c.marker}
    found = []
    if "IntroStart" in starts and starts.get("IntroEnd", 0) > starts["IntroStart"]:
        found.append(Segment(INTRO, starts["IntroStart"], starts["IntroEnd"]))
    if "CreditsStart" in starts and duration_ms > starts["CreditsStart"]:
        found.append(Segment(OUTRO, starts["CreditsStart"], duration_ms))
    return found


def from_names(chapters: tuple[Chapter, ...], duration_ms: int) -> list[Segment]:
    """Chapters named "OP", "Ending", "片头"…: each to the next chapter (or the end)."""
    named = [c for c in chapters if not c.marker]
    found = []
    for index, chapter in enumerate(named):
        name = chapter.name.strip()
        kind = next((kind for kind, pattern in _NAMES if pattern.match(name)), "")
        if not kind:
            continue
        end = named[index + 1].start_ms if index + 1 < len(named) else duration_ms
        if end > chapter.start_ms:
            found.append(Segment(kind, chapter.start_ms, end))
    return found


def parse_segments(data, duration_ms: int = 0) -> list[Segment]:
    """Jellyfin's ``/MediaSegments`` answer."""
    entries = data.get("Items") if isinstance(data, dict) else None
    found = []
    for entry in entries if isinstance(entries, list) else ():
        if not isinstance(entry, dict):
            continue
        try:
            start, end = int(entry.get("StartTicks") or 0) // 10_000, int(entry.get("EndTicks") or 0) // 10_000
        except (TypeError, ValueError):
            continue
        kind = str(entry.get("Type") or "")
        if end > start:
            found.append(Segment(kind, start, end))
    return found


def segments(item: Item) -> tuple[Segment, ...]:
    """What can be skipped in ``item`` (blocking; nothing when the server has none)."""
    duration = _duration_ms(item)
    if item.kind == JELLYFIN:
        try:
            data = client.cached(item.kind, ("segments", item.id), lambda: client.get(
                item.kind, f"/MediaSegments/{quote(item.id, safe='')}"), seconds=600)
            found = parse_segments(data, duration)
            if found:
                return _tidy(found, duration)
        except Exception:
            logger.debug("No media segments for %s (Jellyfin before 10.10?)", item.id, exc_info=True)
    found = from_markers(item.chapters, duration)
    if not found:
        found = from_names(item.chapters, duration)
    return _tidy(found, duration)


def chapter_list(item: Item) -> tuple[tuple[int, str], ...]:
    """``(start ms, name)`` of the chapters a viewer jumps between (markers left out)."""
    named = [c for c in item.chapters if not c.marker]
    if len(named) < 2:
        return ()
    return tuple((c.start_ms, c.name or tr(f"Chapter {n}", f"第 {n} 章", f"チャプター {n}"))
                 for n, c in enumerate(named, 1))
