"""The author page's tabs and texts (both interfaces)."""
from __future__ import annotations

from ...core.home.feed import MODE_AUTHOR, FeedSection, FeedTab
from ...i18n import tr


def author_section(username: str, name: str = "") -> FeedSection:
    """Videos and images by ``username``, newest first (``load_feed_page`` reads them)."""
    return FeedSection(
        "author",
        name or username,
        (
            FeedTab("videos", tr("Videos", "视频", "動画"), "video", (("sort", "date"),), mode=MODE_AUTHOR, value=username),
            FeedTab("images", tr("Images", "图片", "画像"), "image", (("sort", "date"),), mode=MODE_AUTHOR, value=username),
        ),
    )


def open_on_site_text() -> str:
    return tr("Open on Iwara", "在 Iwara 打开", "Iwaraで開く")
