"""Where the audio queue's tracks play from: the downloaded copy, the paired NAS or a stream."""
from __future__ import annotations

import threading

from ...core import works
from ...core.asmr.playback import Track
from ...logging_setup import get_logger

logger = get_logger(__name__)


def offline_source(manager, key: str):
    """Only the downloaded copy: the library never goes online for a missing file."""
    from ...core.playback import video_player
    from ..components.player import PlaySource

    local = video_player.downloaded_target(key, manager)
    if not local:
        raise FileNotFoundError(key)
    return PlaySource(local, local=True)


def nas_copies(tracks: list[Track]) -> set[str] | None:
    """Tracks the paired NAS has (one request), or None when no NAS is paired. An NAS
    that cannot be reached has none: the queue streams instead of waiting on each track."""
    from ...core.remote import connection

    remote = connection.active()
    if remote is None:
        return None
    try:
        states = remote.download_states([track.key for track in tracks])
    except Exception:
        logger.info("The NAS did not answer: the queue streams from the site", exc_info=True)
        return set()
    return {key for key, value in states.items() if str((value or {}).get("status", "")) == "downloaded"}


def resolve(manager, tracks: list[Track], must: Track | None, offline: bool, held: list[str],
            abandoned: threading.Event) -> list[tuple[Track, str]]:
    """An address for every track that has one (blocking).  ``must``: the track picked by hand, whose failure
    raises; another one is just left out.  Streams made go into ``held``, for the caller to release; once
    ``abandoned`` is set the caller is gone."""
    from ..components.player import release, resolve_source
    found = []
    site = works.site_of(tracks[0].key) if tracks else None
    copies = site is None or site.downloads  # a site to listen to online has none, here or on the NAS
    on_nas = (nas_copies(tracks) if copies else set()) if not offline else None
    for track in tracks:
        if abandoned.is_set():
            break
        # quality "" skips the copy lookup and streams (the NAS has no copy, or is away).
        quality = "" if on_nas is not None and track.key not in on_nas else None
        try:
            play = offline_source(manager, track.key) if offline else resolve_source(manager, track.key, "", quality)
        except Exception:
            if offline:
                logger.info("Leaving a missing download out of the queue", exc_info=True)
                continue
            if track is must:
                raise  # the track asked for must play; another one is just left out
            logger.info("Leaving a track out of the queue", exc_info=True)
            continue
        if play.proxied:
            if abandoned.is_set():
                release(play.url)
                break
            held.append(play.url)
        found.append((track, play.url))
    return found
