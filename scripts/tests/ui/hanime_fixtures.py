"""Lightweight shell and video fixtures for private Hanime1 views."""
from __future__ import annotations

import importlib.util
from types import SimpleNamespace
from unittest.mock import Mock

from app.core.search.models import SearchVideo
from app.ui.platform.capabilities import Capabilities

HAS_FLET = importlib.util.find_spec("flet") is not None


def video(key="hanime1-8", title="Test"):
    return SearchVideo(key, title, source_kind="hanime1", author_name="Studio", download_video_id=key,
                       source_url="https://hanime1.me/watch?v=" + key.split("-")[-1], rating="ecchi")


def shell():
    from app.ui.stores.app_state import AppState
    from app.ui.stores.bookmarks import BookmarkStore
    from app.ui.stores.collection import HanimeFeeds
    from app.ui.stores.hanime import HanimeSession

    client = SimpleNamespace(remote=False, history=SimpleNamespace(get_records=Mock(return_value={})))
    owner = SimpleNamespace(state=AppState(provider="hanime1", logged_in=True, profile={"name": "Iwara"}),
                            page=SimpleNamespace(web=False), caps=Capabilities("macos"),
                            downloads=SimpleNamespace(manager=client, page_action=Mock(return_value=("Download", ""))))
    owner.hanime_feeds = HanimeFeeds(owner, client)
    owner.hanime_bookmarks = BookmarkStore(owner, client, "hanime1", None)
    owner.hanime_home = Mock()
    owner.hanime_account = HanimeSession(owner)
    return owner
