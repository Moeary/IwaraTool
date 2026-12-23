"""A search taken to another site: what of its keyword still makes sense there."""
from __future__ import annotations

import re

from ...core import dlsite, providers

_CONDITION = re.compile(r"\$(-?)([a-z]+):([^$]*)\$", re.I)
_NAMES = frozenset({"circle", "va"})  # a circle or a voice actor may be found anywhere
_SHARED = _NAMES | {"tag"}  # the conditions both sites of audio works know
LONGEST = 120
SHOWN = 40


def words_for(target: providers.BrowseSite, source: str, scope: str, keyword: str) -> str:
    """The keyword to search ``target`` for; ``""`` when the search means nothing outside its own site.

    That is so for a link, for a list of tags (each site has its own) and, on a site of videos, for a work's
    code. A circle or voice actor picked on a site of audio works is looked for by name.
    """
    text = " ".join(str(keyword or "").split())
    if not text or "://" in text or scope == "tags":
        return ""
    to_works = target.provider in providers.AUDIO_WORKS
    if source in providers.AUDIO_WORKS:
        def kept(match: re.Match) -> str:
            exclude, kind, value = match[1], match[2].casefold(), match[3]
            if to_works:
                return match[0] if kind in _SHARED else " "
            return value if kind in _NAMES and not exclude else " "

        text = " ".join(_CONDITION.sub(kept, text).split())
    if not to_works and dlsite.product_code(text):
        return ""
    return text[:LONGEST].strip()


def shown(words: str) -> str:
    """``$circle:name$`` → ``name``, and not too long for a button."""
    text = " ".join(_CONDITION.sub(r"\1\3", words).split())
    return text if len(text) <= SHOWN else text[:SHOWN - 1].rstrip() + "…"
