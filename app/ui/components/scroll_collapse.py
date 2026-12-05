"""Hide a page's header while its list scrolls down (the author page, the search page).

``use_scroll_collapse`` returns ``(collapsed, on_scroll)``: hand ``on_scroll`` to the
scrolling ``GridView`` / ``ListView`` and leave the header out (or swap in a slim
one) while ``collapsed``.  Removing the header only makes the list taller, so the
scroll offset stays where it is and nothing jumps under the finger.

* scrolled past ``threshold``          → collapsed
* back within ``threshold / 2`` of the top → shown again
* ``reveal_on_scroll_up``: scrolling up by ``reveal`` pixels shows it too (the
  search controls come back without travelling to the top).
"""
from __future__ import annotations

from typing import Callable

import flet as ft

COLLAPSE_AFTER = 160.0  # pixels scrolled before the header goes
REVEAL_AFTER = 96.0  # pixels scrolled back up that bring it back (reveal_on_scroll_up)


def collapse_step(collapsed: bool, pixels: float, anchor: float, *, threshold: float = COLLAPSE_AFTER,
                  reveal: float = REVEAL_AFTER, reveal_on_scroll_up: bool = False) -> tuple[bool, float]:
    """The next ``(collapsed, anchor)`` for a scroll offset; ``anchor`` is the deepest offset seen while collapsed."""
    pixels = max(0.0, float(pixels or 0.0))
    if not collapsed:
        return (True, pixels) if pixels > threshold else (False, pixels)
    if pixels <= threshold / 2:
        return False, pixels
    anchor = max(anchor, pixels)
    if reveal_on_scroll_up and anchor - pixels >= reveal:
        return False, pixels
    return True, anchor


def scroll_step(state: dict, pixels: float, *, threshold: float = COLLAPSE_AFTER, reveal: float = REVEAL_AFTER,
                reveal_on_scroll_up: bool = False) -> bool:
    """Updates ``state`` (``collapsed``, ``anchor``, ``shown_at``) for a scroll offset; returns ``collapsed``.

    Once scrolling up brought the header back mid-list (``shown_at``), only going down
    ``reveal`` pixels past that point hides it again; scrolling further up keeps it.
    """
    pixels = max(0.0, float(pixels or 0.0))
    was, shown_at = state["collapsed"], state["shown_at"]
    if not was and shown_at is not None:
        if pixels > shown_at + reveal:
            state.update(collapsed=True, anchor=pixels, shown_at=None)
        elif pixels <= threshold / 2:
            state.update(anchor=pixels, shown_at=None)
        elif pixels < shown_at:
            state.update(anchor=pixels, shown_at=pixels)
        return state["collapsed"]
    now, anchor = collapse_step(was, pixels, state["anchor"], threshold=threshold, reveal=reveal,
                                reveal_on_scroll_up=reveal_on_scroll_up)
    state.update(collapsed=now, anchor=anchor,
                 shown_at=pixels if was and not now and pixels > threshold else None)
    return now


def use_scroll_collapse(*, threshold: float = COLLAPSE_AFTER, reveal: float = REVEAL_AFTER,
                        reveal_on_scroll_up: bool = False, enabled: bool = True,
                        ) -> tuple[bool, Callable[[ft.OnScrollEvent], None]]:
    collapsed, set_collapsed = ft.use_state(False)
    track = ft.use_ref(None)  # {"collapsed", "anchor", "shown_at"}: read by the handler between renders
    if track.current is None:
        track.current = {"collapsed": False, "anchor": 0.0, "shown_at": None}

    def on_scroll(e: ft.OnScrollEvent) -> None:
        state = track.current
        if not enabled:
            return
        was = state["collapsed"]
        now = scroll_step(state, float(e.pixels or 0.0), threshold=threshold, reveal=reveal,
                          reveal_on_scroll_up=reveal_on_scroll_up)
        if now != was:
            set_collapsed(now)

    if not enabled and collapsed:
        track.current["collapsed"] = False
        set_collapsed(False)
    return collapsed and enabled, on_scroll
