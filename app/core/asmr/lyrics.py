"""Timed lines from a work's subtitle file: LRC, WebVTT and SRT (ASS is shown as plain cues).

``parse(text, ext)`` returns ``Line(start_ms, end_ms, text)`` in time order;
``line_at(lines, ms)`` is the line showing at a position (-1 before the first).
"""
from __future__ import annotations

import bisect
import re
from collections.abc import Sequence
from dataclasses import dataclass

MAX_BYTES = 2 * 1024 * 1024  # a subtitle file larger than this is not one


@dataclass(frozen=True, slots=True)
class Line:
    start: int
    end: int  # 0: until the next line
    text: str
    under: str = ""  # its translation, when both are shown


# [mm:ss], [mm:ss.ff], [mm:ss,ff] or [mm:ss:ff]; three parts begin with the hours when a fraction follows them.
_LRC_TIME = re.compile(r"\[(?:(\d{1,2}):(?=\d{1,2}:\d{1,2}[.,]))?(\d{1,3}):(\d{1,2})(?:[.,:](\d{1,6}))?\]")
_LRC_OFFSET = re.compile(r"^\[offset:\s*([+-]?\d+)\]", re.I | re.M)
_CUE_TIME = re.compile(
    r"(?:(\d{1,2}):)?(\d{1,2}):(\d{1,2})[.,](\d{1,3})\s*-->\s*(?:(\d{1,2}):)?(\d{1,2}):(\d{1,2})[.,](\d{1,3})")
_TAGS = re.compile(r"<[^>]{0,200}>|\{\\[^}]{0,200}\}")


def _fraction(text: str | None) -> int:
    if not text:
        return 0
    return int(text.ljust(3, "0")[:3])


def _clock(hours, minutes, seconds, fraction) -> int:
    return ((int(hours or 0) * 60 + int(minutes)) * 60 + int(seconds)) * 1000 + _fraction(fraction)


def _clean(text: str) -> str:
    return " ".join(_TAGS.sub("", text).replace("\\N", " ").split())


def parse_lrc(text: str) -> list[Line]:
    offset_match = _LRC_OFFSET.search(text)
    offset = int(offset_match[1]) if offset_match else 0  # positive: lines show earlier
    found: list[Line] = []
    for raw in text.splitlines():
        raw = raw.lstrip()
        stamps = list(_LRC_TIME.finditer(raw))
        if not stamps or stamps[0].start() != 0:
            continue
        words = _clean(raw[stamps[-1].end():])
        for stamp in stamps:
            start = _clock(*stamp.groups()) - offset
            found.append(Line(max(0, start), 0, words))
    found.sort(key=lambda line: line.start)
    return [line for line in found if line.text]


def parse_cues(text: str) -> list[Line]:
    """WebVTT and SRT: a timing line, then text lines up to a blank line."""
    found: list[Line] = []
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    index = 0
    while index < len(lines):
        match = _CUE_TIME.search(lines[index])
        index += 1
        if not match:
            continue
        words = []
        while index < len(lines) and lines[index].strip():
            words.append(lines[index])
            index += 1
        cleaned = _clean(" ".join(words))
        if cleaned:
            found.append(Line(_clock(*match.group(1, 2, 3, 4)), _clock(*match.group(5, 6, 7, 8)), cleaned))
    found.sort(key=lambda line: line.start)
    return found


def parse_ass(text: str) -> list[Line]:
    found: list[Line] = []
    for raw in text.splitlines():
        if not raw.startswith("Dialogue:"):
            continue
        parts = raw.split(",", 9)
        if len(parts) < 10:
            continue
        try:
            start, end = (_ass_clock(parts[1]), _ass_clock(parts[2]))
        except ValueError:
            continue
        words = _clean(parts[9])
        if words:
            found.append(Line(start, end, words))
    found.sort(key=lambda line: line.start)
    return found


def _ass_clock(value: str) -> int:
    hours, minutes, rest = value.strip().split(":")
    seconds, _, hundredths = rest.partition(".")
    return _clock(hours, minutes, seconds, (hundredths or "0").ljust(2, "0")[:2] + "0")


def parse(text: str, ext: str) -> list[Line]:
    ext = ext.lower().lstrip(".")
    text = text.lstrip("﻿")
    if ext == "lrc":
        return parse_lrc(text)
    if ext == "ass" or ext == "ssa":
        return parse_ass(text)
    return parse_cues(text)


def parse_any(text: str, ext: str) -> list[Line]:
    """The lines of a file picked by hand: its name may say little (``.txt``) or be wrong."""
    for kind in dict.fromkeys((ext.lower().lstrip("."), "lrc", "srt", "ass")):
        if lines := parse(text, kind):
            return lines
    return []


def shifted(lines: Sequence[Line], shift_ms: int) -> tuple[Line, ...]:
    """The lines shown ``shift_ms`` later (below 0: earlier); those that would end before the track begins go."""
    if not shift_ms:
        return tuple(lines)
    return tuple(Line(max(0, line.start + shift_ms), line.end + shift_ms if line.end else 0, line.text, line.under)
                 for line in lines if not line.end or line.end + shift_ms > 0)


ENCODINGS = ("utf-8", "shift_jis", "gb18030", "big5", "utf-16")


def decode(data: bytes, encoding: str = "") -> str:
    """Subtitle files come in UTF-8, UTF-16 or Shift-JIS / GBK; ``encoding``: read it as this one."""
    if encoding:
        return data.decode(encoding, errors="replace").lstrip("\ufeff")
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        pass
    found = []
    for encoding in ("shift_jis", "gb18030"):
        try:
            found.append(data.decode(encoding))
        except UnicodeDecodeError:
            continue
    if not found:
        return data.decode("utf-8", errors="replace")
    # Chinese GBK text often decodes as Shift-JIS too, into half-width katakana and odd kanji:
    # the reading with more kana and fewer half-width forms is the right one.
    return max(found, key=_plausible)


def _plausible(text: str) -> int:
    score = 0
    for char in text:
        code = ord(char)
        if 0x3040 <= code <= 0x30FF:  # hiragana, katakana: Japanese
            score += 2
        elif 0x4E00 <= code <= 0x9FFF:  # CJK ideographs: either
            score += 1
        elif 0xFF61 <= code <= 0xFF9F:  # half-width katakana: rare in real subtitles
            score -= 3
    return score


def line_at(lines: Sequence[Line], position_ms: int) -> int:
    """The index of the line showing at ``position_ms``; -1 before the first or in a cue's gap."""
    index = begun_at(lines, position_ms)
    if index < 0 or lines[index].end and position_ms >= lines[index].end:
        return -1
    return index


def begun_at(lines: Sequence[Line], position_ms: int) -> int:
    """The last line begun by ``position_ms``, still showing or not; -1 before the first."""
    return bisect.bisect_right(lines, position_ms, key=lambda line: line.start) - 1


def next_change(lines: Sequence[Line], position_ms: int) -> int:
    """When the line showing changes next (one begins, or ends before the next begins); -1 when none does."""
    index = begun_at(lines, position_ms)
    found = [lines[index + 1].start] if index + 1 < len(lines) else []
    if index >= 0 and lines[index].end > position_ms:
        found.append(lines[index].end)
    return min(found, default=-1)
