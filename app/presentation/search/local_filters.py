"""Portable local search filters shared by recent and named searches."""
from __future__ import annotations

import math

from ...core.search.post_filter import PUBLISHED_WITHIN_DAYS, PostFilter
from ...i18n import tr
from . import post_filter_text as labels


def filter_fields(filters: PostFilter) -> dict[str, str]:
    """The flat history format stores only non-default fields."""
    values = {
        "min_likes": filters.min_likes, "max_likes": filters.max_likes,
        "min_views": filters.min_views, "max_views": filters.max_views,
        "min_minutes": filters.min_duration_minutes, "max_minutes": filters.max_duration_minutes,
        "within_days": filters.published_within_days, "min_ratio": filters.min_like_ratio_percent,
        "exclude_tags": " ".join(filters.exclude_tags), "orientation": filters.orientation,
        "sort": filters.sort if filters.sort != "server" else "",
    }
    return {f"local_{key}": labels.number_text(value) for key, value in values.items()
            if value is not None and value != ""}


def local_filters(entry: dict) -> PostFilter:
    """Use the form's parser for data read from disk. Never pass arbitrary keys to the model."""
    def value(key: str) -> str:
        raw = entry.get(f"local_{key}")
        return raw.strip() if isinstance(raw, str) else ""

    days = next((n for n in PUBLISHED_WITHIN_DAYS if str(n) == value("within_days")), None)
    orientation = value("orientation")
    try:
        filters = labels.build_filter(
            min_likes=value("min_likes"), max_likes=value("max_likes"),
            min_views=value("min_views"), max_views=value("max_views"),
            min_minutes=value("min_minutes"), max_minutes=value("max_minutes"),
            min_ratio=value("min_ratio"), exclude_tags=value("exclude_tags"), within_days=days,
            sort=value("sort"), orientation=orientation if orientation in labels.ORIENTATIONS else "any",
        )
    except (ValueError, OverflowError):
        return PostFilter()
    decimals = filters.min_duration_minutes, filters.max_duration_minutes, filters.min_like_ratio_percent
    if filters.validation_error() or any(n is not None and (n < 0 or not math.isfinite(n)) for n in decimals):
        return PostFilter()
    return filters


def filter_summary(filters: PostFilter) -> str:
    """Distinguish otherwise identical queries without exposing internal field names."""
    parts = []
    for key, low, high in (
        ("likes", filters.min_likes, filters.max_likes),
        ("views", filters.min_views, filters.max_views),
        ("duration", filters.min_duration_minutes, filters.max_duration_minutes),
    ):
        if low is None and high is None:
            continue
        first, last = labels.number_text(low), labels.number_text(high)
        span = f"{first}–{last}" if first and last else f"≥{first}" if first else f"≤{last}"
        parts.append(f"{labels.label(key)} {span}")
    if filters.min_like_ratio_percent is not None:
        parts.append(f"{tr('Like ratio', '点赞率', 'いいね率')} ≥{labels.number_text(filters.min_like_ratio_percent)}%")
    if filters.published_within_days:
        parts.append(labels.within_label(filters.published_within_days))
    if filters.orientation:
        parts.append(labels.orientation_label(filters.orientation))
    if filters.exclude_tags:
        parts.append(f"{labels.label('exclude')} {' / '.join(filters.exclude_tags)}")
    if filters.sort != "server":
        parts.append(f"{tr('Local sort', '本地排序', '表示順')} {labels.sort_label(filters.sort)}")
    return " · ".join(parts)
