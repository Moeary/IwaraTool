"""What is behind the audio player's page: chosen for one work, for every work, or neither.

A work's own choice goes before the one for every work, and that before the default: the picture of the work
with the most pixels, else its cover.  The blur and the dimming follow the same order, each on its own; without
a choice the dimming follows the picture (``dimming``).  A chosen picture that is gone makes way for the next
in that order.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass

AUTO = "auto"  # the work's picture with the most pixels
COVER = "cover"
WORK = "work"  # one of the work's pictures
DEVICE = "device"  # one picked from this device
NONE = "none"  # the page's own color
SOURCES = (AUTO, COVER, WORK, DEVICE, NONE)
UNSET = -1
SAVED = "audio_backdrop"  # the choice for every work, among the interface's settings


@dataclass(frozen=True, slots=True)
class Backdrop:
    """One place's choice; what is left out there is taken from the next."""

    source: str = ""
    picture: str = ""  # WORK: the file's ID; DEVICE: its name among the pictures kept (``backdrop_pictures``)
    blur: int = UNSET  # 0–100
    dim: int = UNSET  # 0–100: how much of the page's own color lies over the picture


DEFAULT = Backdrop(AUTO, blur=35)  # its dimming: by the picture
TONES = (60, 200)  # of a picture not measured


@dataclass(frozen=True, slots=True)
class Look:
    """What a work's page shows: the pictures to try in turn, and how they are drawn."""

    tries: tuple[tuple[str, str], ...]  # (source, picture)
    blur: int
    dim: int  # UNSET: by the picture


def look(own: Backdrop, everywhere: Backdrop) -> Look:
    places = (own, everywhere, DEFAULT)
    tries = tuple(dict.fromkeys((place.source, place.picture) for place in places if place.source))
    blur, dim = (next((value for value in (getattr(place, name) for place in places) if value >= 0), UNSET)
                 for name in ("blur", "dim"))
    return Look(tries, blur, dim)


def dimming(tones: tuple[int, int], dark: bool) -> int:
    """How much of the page's color (0–100) keeps the text readable on a picture.

    ``tones``: its dark and its bright parts, 0–255 (a seventh of it lies beyond each).  A white picture on a
    dark page needs a lot, a night scene little.
    """
    # The page's own brightness, and how far what is behind the text may be from it.
    page, reach, tone = (19, 53, tones[1]) if dark else (247, 39, tones[0])
    away = max(reach, abs(tone - page))
    return max(50, round(100 * (1 - reach / away)))


def _level(value: object) -> int:
    try:
        return max(UNSET, min(100, int(float(value))))
    except (TypeError, ValueError):
        return UNSET


def everywhere() -> Backdrop:
    """The choice for every work."""
    from ..config import app_config

    try:
        saved = json.loads(str(app_config.get_ui_value(SAVED, "") or "{}"))
        source, picture = saved.get("source"), str(saved.get("picture") or "")
        source = source if source in SOURCES and source != WORK else ""
        return Backdrop(source, picture if source == DEVICE else "", _level(saved.get("blur")), _level(saved.get("dim")))
    except (ValueError, AttributeError):
        return Backdrop()


def save_everywhere(chosen: Backdrop) -> None:
    from ..config import app_config

    app_config.set_ui_value(SAVED, "" if chosen == Backdrop() else json.dumps(asdict(chosen)))


class WorkBackdrops:
    """Each work's own choice.  The table sits in ``history.db`` but is not history: clearing it leaves these."""

    def __init__(self, history):
        self._db = history._db  # the same file and lock
        self.persistent = history._path is not None  # (a browser's session keeps them in memory)

    def get(self, work_key: str) -> Backdrop:
        with self._db() as conn:
            row = conn.execute("SELECT source, picture, blur, dim FROM work_backdrops WHERE work_key=?",
                               (work_key,)).fetchone()
        return Backdrop(row[0] if row[0] in SOURCES else "", row[1], _level(row[2]), _level(row[3])) if row else Backdrop()

    def save(self, work_key: str, chosen: Backdrop) -> None:
        with self._db() as conn:
            if chosen == Backdrop():
                conn.execute("DELETE FROM work_backdrops WHERE work_key=?", (work_key,))
            else:
                conn.execute("INSERT OR REPLACE INTO work_backdrops(work_key, source, picture, blur, dim) "
                             "VALUES (?, ?, ?, ?, ?)",
                             (work_key, chosen.source, chosen.picture, chosen.blur, chosen.dim))

    def device_pictures(self) -> set[str]:
        """The pictures of this device some work still shows."""
        with self._db() as conn:
            return {row[0] for row in conn.execute("SELECT picture FROM work_backdrops WHERE source=?", (DEVICE,))}
