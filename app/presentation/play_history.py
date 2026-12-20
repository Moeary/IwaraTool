"""Words for the local play history: where an item stopped, and the day groups of the history page."""
from __future__ import annotations

import datetime as dt

from ..core.play_history import Entry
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
