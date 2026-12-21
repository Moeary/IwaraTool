"""How long was listened or watched: sums over the plays logged on this device (``play_sessions``).

A play belongs to the day it began. Plays whose item was deleted from the history went with it, and
only the last ``KEEP_SESSIONS`` are kept, so "all time" reaches back that far.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Ranked:
    """An item or an author and what was played of it."""

    key: str
    title: str
    listened_ms: int
    plays: int
    author: str = ""
    cover: str = ""
    site: str = ""


@dataclass(frozen=True, slots=True)
class Stats:
    listened_ms: int = 0
    plays: int = 0
    items: int = 0
    days: tuple[tuple[str, int], ...] = ()  # (ISO day, ms), every day of the span, oldest first
    sites: tuple[tuple[str, int], ...] = ()  # longest first
    top_items: tuple[Ranked, ...] = ()
    top_authors: tuple[Ranked, ...] = ()

    @property
    def active_days(self) -> int:
        return sum(1 for _day, ms in self.days if ms)


def stats(history, *, days: int = 0, site: str = "", today: dt.date | None = None, top: int = 10) -> Stats:
    """The last ``days`` days, today included (0: everything)."""
    today = today or dt.date.today()
    since = dt.datetime.combine(today - dt.timedelta(days=days - 1), dt.time()).timestamp() if days else 0.0
    where, params = "s.started >= ?", [since]
    if site:
        where += " AND s.site = ?"
        params.append(site)
    source = f"FROM play_sessions s LEFT JOIN play_history h ON h.key = s.key WHERE {where}"
    with history._db() as conn:
        total, plays, items = conn.execute(
            f"SELECT COALESCE(SUM(s.listened_ms), 0), COUNT(*), COUNT(DISTINCT s.key) {source}", params).fetchone()
        by_day = dict(conn.execute(
            f"SELECT date(s.started, 'unixepoch', 'localtime') AS day, SUM(s.listened_ms) {source} GROUP BY day", params))
        by_site = conn.execute(f"SELECT s.site, SUM(s.listened_ms) AS ms {source} GROUP BY s.site HAVING ms > 0 "
                               "ORDER BY ms DESC", params).fetchall()
        top_items = conn.execute(
            f"SELECT s.key, COALESCE(h.title, ''), SUM(s.listened_ms) AS ms, COUNT(*), COALESCE(h.author, ''), "
            f"COALESCE(h.cover, ''), s.site {source} GROUP BY s.key HAVING ms > 0 ORDER BY ms DESC LIMIT ?",
            (*params, top)).fetchall()
        top_authors = conn.execute(
            f"SELECT h.author, h.author, SUM(s.listened_ms) AS ms, COUNT(*), '', '', s.site {source} "
            "AND COALESCE(h.author, '') != '' GROUP BY s.site, h.author HAVING ms > 0 ORDER BY ms DESC LIMIT ?",
            (*params, top)).fetchall()
    first = today - dt.timedelta(days=days - 1) if days else (
        min((dt.date.fromisoformat(day) for day in by_day), default=today))
    span = [(first + dt.timedelta(days=n)).isoformat() for n in range((today - first).days + 1)]
    return Stats(int(total), int(plays), int(items), tuple((day, int(by_day.get(day) or 0)) for day in span),
                 tuple((name, int(ms)) for name, ms in by_site),
                 tuple(Ranked(*row) for row in top_items), tuple(Ranked(*row) for row in top_authors))


def grouped(days: tuple[tuple[str, int], ...], limit: int = 31) -> list[tuple[str, str, int]]:
    """(first day, last day, ms) per bar: days, or weeks, then months once there are too many of them."""
    if len(days) <= limit:
        return [(day, day, ms) for day, ms in days]
    monthly = len(days) > limit * 7
    bars: list[list] = []
    label = None
    for day, ms in days:
        date = dt.date.fromisoformat(day)
        group = (date.year, date.month) if monthly else date.isocalendar()[:2]
        if group != label:
            bars.append([day, day, 0])
            label = group
        bars[-1][1] = day
        bars[-1][2] += ms
    return [tuple(bar) for bar in bars]
