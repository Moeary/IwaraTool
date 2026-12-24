"""Subtitle lines translated by Claude, with an API key of the listener's own; nothing is sent before one is entered.

What leaves the device is the lines' text and the language wanted, to Anthropic's API (``claude.py``).  The
translations stay on this device (``store.py``): a line paid for once is not sent again.
"""
from __future__ import annotations

from dataclasses import dataclass

from ...i18n import current_language


@dataclass(frozen=True, slots=True)
class Model:
    id: str
    name: str
    price_in: float  # US dollars for a million tokens
    price_out: float
    fallback: bool = True  # the API may hand what it declines on to another model

    @property
    def short(self) -> str:
        """Its name beside other Claude models."""
        return self.name.removeprefix("Claude ")


# Prices of December 2026 (platform.claude.com/docs/en/pricing).
MODELS = (Model("claude-opus-5-6", "Claude Opus 5.6", 4, 20),
          Model("claude-sonnet-5-6", "Claude Sonnet 5.6", 2, 10),
          Model("claude-haiku-5-5", "Claude Haiku 5.5", 0.1, 0.5, fallback=False))


@dataclass(frozen=True, slots=True)
class Language:
    key: str
    name: str  # in the language itself
    english: str  # for the request


LANGUAGES = (Language("zh-Hans", "简体中文", "Simplified Chinese"),
             Language("zh-Hant", "繁體中文", "Traditional Chinese"),
             Language("en", "English", "English"),
             Language("ja", "日本語", "Japanese"))


def model(key: str) -> Model:
    return next((item for item in MODELS if item.id == key), MODELS[0])


def language(key: str) -> Language:
    """The language chosen; the interface's own for ``""``."""
    key = key or {"zh": "zh-Hans", "ja": "ja"}.get(current_language(), "en")
    return next((item for item in LANGUAGES if item.key == key), LANGUAGES[0])


class TranslationError(Exception):
    """Ready to show; never holds the key.  ``kind``: ``"key"`` when the key itself was refused."""

    def __init__(self, message: str, kind: str = ""):
        super().__init__(message)
        self.kind = kind
