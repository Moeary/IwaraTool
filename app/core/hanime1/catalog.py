"""Hanime1's public search form. Only these refinements go to this provider."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date as calendar_date

from ..html_dom import _Node, _all, _attr, _direct_children, _first

DATES = ("過去 24 小時", "過去 2 天", "過去 1 週", "過去 1 個月", "過去 3 個月", "過去 1 年")
DURATIONS = ("1 分鐘 +", "5 分鐘 +", "10 分鐘 +", "20 分鐘 +", "30 分鐘 +", "60 分鐘 +",
             "0 - 10 分鐘", "0 - 20 分鐘")
TagGroups = tuple[tuple[str, tuple[str, ...]], ...]
_CALENDAR = re.compile(r"([0-9]{4}) 年(?: ([1-9]|1[0-2]) 月)?")
MAX_TAGS = 64


def calendar_parts(value: str) -> tuple[str, str]:
    match = _CALENDAR.fullmatch(value)
    if match and 1990 <= int(match[1]) <= calendar_date.today().year:
        return match[1], match[2] or ""
    return "", ""


def _valid_text(value: str) -> bool:
    return 0 < len(value) <= 64 and value.isprintable()


@dataclass(frozen=True, slots=True)
class Refinements:
    """Immutable so a draft, a page request and saved history never share mutable selections."""

    tags: tuple[str, ...] = ()
    broad: bool = False
    date: str = ""
    duration: str = ""

    def __post_init__(self):
        tags = tuple(dict.fromkeys(tag.strip() for tag in self.tags
                                   if isinstance(tag, str) and _valid_text(tag.strip())))[:MAX_TAGS]
        object.__setattr__(self, "tags", tags)
        object.__setattr__(self, "broad", bool(tags and self.broad))
        if self.date not in DATES and not calendar_parts(self.date)[0]:
            object.__setattr__(self, "date", "")
        if self.duration not in DURATIONS:
            object.__setattr__(self, "duration", "")

    def params(self) -> dict:
        params = {}
        if self.tags:
            params["tags[]"] = list(self.tags)
            if self.broad:
                params["broad"] = "on"
        if self.date:
            params["date"] = self.date
        if self.duration:
            params["duration"] = self.duration
        return params

    def history(self) -> dict[str, str]:
        fields = {}
        if self.tags:
            fields["tags"] = "\n".join(self.tags)
            if self.broad:
                fields["broad"] = "on"
        if self.date:
            fields["date"] = self.date
        if self.duration:
            fields["duration"] = self.duration
        return fields

    @classmethod
    def from_history(cls, entry: dict) -> Refinements:
        return cls(tuple(str(entry.get("tags") or "").split("\n")), entry.get("broad") == "on",
                   str(entry.get("date") or ""), str(entry.get("duration") or ""))


def parse_tag_groups(doc: _Node) -> TagGroups:
    """Read the headings and checkboxes in the site's tag picker in display order."""
    form = next((n for n in _all(doc, tag="form") if _attr(n, "id") == "hentai-form"), None)
    if form is None:
        return ()
    groups: dict[str, list[str]] = {}
    seen = set()
    for body in _all(form, class_name="modal-body"):
        heading = ""
        for child in _direct_children(body):
            if child.tag == "h5":
                heading = child.text().strip()
            elif child.tag == "label" and _valid_text(heading):
                box = _first(child, tag="input")
                if _attr(box, "name") != "tags[]" or _attr(box, "type") != "checkbox":
                    continue
                tag = _attr(box, "value")
                if tag not in seen and _valid_text(tag) and len(seen) < 1024:
                    seen.add(tag)
                    groups.setdefault(heading, []).append(tag)
    return tuple((name, tuple(tags)) for name, tags in groups.items())
