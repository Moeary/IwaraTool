"""Subtitle lines translated by an AI service the listener sets up; nothing is sent before they ask for it.

What leaves the device is the lines' text and the language wanted, to that service (``core/openai_api.py``).  The
translations stay on this device (``store.py``): a line translated once is not sent again.
"""
from __future__ import annotations

from dataclasses import dataclass

from ...i18n import current_language


@dataclass(frozen=True, slots=True)
class Language:
    key: str
    name: str  # in the language itself
    english: str  # for the request


LANGUAGES = (Language("zh-Hans", "简体中文", "Simplified Chinese"),
             Language("zh-Hant", "繁體中文", "Traditional Chinese"),
             Language("en", "English", "English"),
             Language("ja", "日本語", "Japanese"))


def language(key: str) -> Language:
    """The language chosen; the interface's own for ``""``."""
    key = key or {"zh": "zh-Hans", "ja": "ja"}.get(current_language(), "en")
    return next((item for item in LANGUAGES if item.key == key), LANGUAGES[0])
