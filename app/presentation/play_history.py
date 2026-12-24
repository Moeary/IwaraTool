"""Words for the local play history: where an item stopped, and the day groups of the history page; and its export."""
from __future__ import annotations

import csv
import datetime as dt
from collections.abc import Sequence

from ..core import site as sites
from ..core.play_history import Entry, Session
from ..i18n import tr

TODAY, YESTERDAY, WEEK, EARLIER = "today", "yesterday", "week", "earlier"


def clock(ms: int) -> str:
    seconds = max(0, int(ms) // 1000)
    hours, rest = divmod(seconds, 3600)
    minutes, seconds = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{seconds:02d}" if hours else f"{minutes}:{seconds:02d}"


def listened_text(ms: int) -> str:
    minutes = max(0, int(ms)) // 60_000
    if minutes < 1:
        return ""
    if minutes < 60:
        return tr(f"{minutes} min played", f"已播放 {minutes} 分钟", f"{minutes} 分再生")
    hours, minutes = divmod(minutes, 60)
    return tr(f"{hours} h {minutes} min played", f"已播放 {hours} 小时 {minutes} 分", f"{hours} 時間 {minutes} 分再生")


def where_text(entry: Entry) -> str:
    """"Track 3/12 · 12:34", "12:34 / 24:00", "Played to the end"; "" before anything is known."""
    if entry.finished:
        return tr("Played to the end", "已看完", "最後まで再生")
    if entry.part_count > 1:
        track = tr(f"Track {entry.part_index + 1}/{entry.part_count}", f"第 {entry.part_index + 1}/{entry.part_count} 轨",
                   f"{entry.part_index + 1}/{entry.part_count} トラック")
        return f"{track} · {clock(entry.position_ms)}" if entry.position_ms else track
    if entry.duration_ms and entry.position_ms:
        return f"{clock(entry.position_ms)} / {clock(entry.duration_ms)}"
    return ""


def continue_label(entry: Entry) -> str:
    """The work page's button: "Continue · Track 3/12 12:34"."""
    where = where_text(entry)
    word = tr("Continue", "继续收听", "続きから")
    return f"{word} · {where}" if where and not entry.finished else word


def day_group(timestamp: float, now: float) -> str:
    day = dt.date.fromtimestamp(timestamp)
    today = dt.date.fromtimestamp(now)
    if day >= today:
        return TODAY
    if day == today - dt.timedelta(days=1):
        return YESTERDAY
    if day > today - dt.timedelta(days=7):
        return WEEK
    return EARLIER


def group_title(group: str) -> str:
    return {
        TODAY: tr("Today", "今天", "今日"),
        YESTERDAY: tr("Yesterday", "昨天", "昨日"),
        WEEK: tr("This week", "近 7 天", "この 1 週間"),
        EARLIER: tr("Earlier", "更早", "それ以前"),
    }[group]


def when_text(timestamp: float, now: float) -> str:
    moment = dt.datetime.fromtimestamp(timestamp)
    group = day_group(timestamp, now)
    if group in (TODAY, YESTERDAY):
        return moment.strftime("%H:%M")
    if moment.year == dt.datetime.fromtimestamp(now).year:
        return moment.strftime("%m-%d %H:%M")
    return moment.strftime("%Y-%m-%d")


def date_title(timestamp: float, now: float) -> str:
    """A timeline day: "Today", "Yesterday", or its date and weekday."""
    group = day_group(timestamp, now)
    if group in (TODAY, YESTERDAY):
        return group_title(group)
    day = dt.date.fromtimestamp(timestamp)
    weekday = tr(("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")[day.weekday()],
                 "周" + "一二三四五六日"[day.weekday()], "月火水木金土日"[day.weekday()] + "曜")
    same_year = day.year == dt.date.fromtimestamp(now).year
    if same_year:
        return tr(f"{day:%b} {day.day}, {weekday}", f"{day.month} 月 {day.day} 日 {weekday}",
                  f"{day.month}月{day.day}日（{weekday}）")
    return f"{day:%Y-%m-%d} {weekday}"


def day_key(timestamp: float) -> str:
    return dt.date.fromtimestamp(timestamp).isoformat()


def span_text(started: float, ended: float) -> str:
    start = dt.datetime.fromtimestamp(started).strftime("%H:%M")
    end = dt.datetime.fromtimestamp(max(started, ended)).strftime("%H:%M")
    return start if end == start else f"{start}–{end}"


def amount_text(ms: int) -> str:
    """"1 h 20 min", "12 min", "<1 min"."""
    minutes = max(0, int(ms)) // 60_000
    if minutes < 1:
        return tr("<1 min", "不到 1 分钟", "1 分未満")
    if minutes < 60:
        return tr(f"{minutes} min", f"{minutes} 分钟", f"{minutes} 分")
    hours, minutes = divmod(minutes, 60)
    return (tr(f"{hours} h {minutes} min", f"{hours} 小时 {minutes} 分", f"{hours} 時間 {minutes} 分") if minutes
            else tr(f"{hours} h", f"{hours} 小时", f"{hours} 時間"))


# ── export ───────────────────────────────────────────────────────────────────

ITEM_FIELDS = ("title", "author", "site", "first_played", "last_played", "plays", "played_seconds", "position_seconds",
               "duration_seconds", "finished", "track", "track_number", "track_count", "url", "id")
PLAY_FIELDS = ("started", "ended", "played_seconds", "title", "author", "site", "track", "url", "id")


def _moment(timestamp: float) -> str:
    return dt.datetime.fromtimestamp(timestamp).strftime("%Y-%m-%d %H:%M:%S") if timestamp else ""


def _item_values(entry: Entry) -> tuple:
    track = (entry.part_title, entry.part_index + 1, entry.part_count) if entry.part_count else ("", "", "")
    return (entry.title, entry.author, entry.site, _moment(entry.first_played), _moment(entry.last_played), entry.plays,
            entry.listened_ms // 1000, entry.position_ms // 1000, entry.duration_ms // 1000, int(entry.finished), *track,
            sites.video_url(entry.key), entry.key)


def _play_values(play: Session) -> tuple:
    return (_moment(play.started), _moment(play.ended), play.listened_ms // 1000, play.title, play.author, play.site,
            play.part_title, sites.video_url(play.key), play.key)


def write_csv(path: str, found: Sequence[Entry] | Sequence[Session], *, plays: bool) -> None:
    """A row for each item, or for each play; UTF-8 with a BOM so Excel opens CJK text."""
    with open(path, "w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(PLAY_FIELDS if plays else ITEM_FIELDS)
        writer.writerows(map(_play_values if plays else _item_values, found))
