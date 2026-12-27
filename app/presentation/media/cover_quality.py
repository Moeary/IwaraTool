"""Choose the best known cover without fetching every item's detail page."""
from __future__ import annotations

from ...config import app_config

PREFER_FULL_COVERS_KEY = "prefer_full_size_covers"


def prefer_full_covers() -> bool:
    return app_config.get_ui_flag(PREFER_FULL_COVERS_KEY, False)


def set_prefer_full_covers(enabled: bool) -> None:
    app_config.set_ui_value(PREFER_FULL_COVERS_KEY, bool(enabled))


def choose_cover(preview: str, original: str) -> tuple[str, str]:
    """Return preferred URL and a lower-cost fallback, if one is available."""
    if prefer_full_covers() and original and original != preview:
        return original, preview
    return preview or original, ""
