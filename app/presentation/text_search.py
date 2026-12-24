"""Finding words in a text on screen: case, full-width forms and the two kinds of kana make no difference."""
from __future__ import annotations

import unicodedata
from collections.abc import Sequence


class _Comparable(dict):
    """A ``str.translate`` table that fills itself.  One character for one: places stay those of the text."""

    def __missing__(self, code: int) -> str:
        plain = unicodedata.normalize("NFKC", chr(code)).casefold()
        if len(plain) != 1:
            plain = chr(code)
        elif "ァ" <= plain <= "ヶ":
            plain = chr(ord(plain) - 0x60)
        self[code] = plain
        return plain


_COMPARABLE = _Comparable()


def comparable(text: str) -> str:
    return text.translate(_COMPARABLE)


def places(texts: Sequence[str], words: str, most: int) -> list[tuple[int, int]]:
    """Where ``words`` are in some ``comparable`` texts: which text and where in it, at most ``most`` of them."""
    wanted = comparable(words.strip())
    found: list[tuple[int, int]] = []
    if wanted:
        for number, text in enumerate(texts):
            at = text.find(wanted)
            while at >= 0:
                found.append((number, at))
                if len(found) >= most:
                    return found
                at = text.find(wanted, at + len(wanted))
    return found
