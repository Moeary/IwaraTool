"""The failure every non-Iwara media source raises (kept apart to avoid import cycles)."""
from __future__ import annotations


class SourceError(RuntimeError):
    """A short, displayable failure without a signed URL or a response body."""
