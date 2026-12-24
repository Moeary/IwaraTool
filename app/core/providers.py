"""Browsing sites and their capabilities. Only Iwara hosts belong in the X-Site table.

Three lists of them: ``choices`` (what this device can browse), ``listed`` (what the user has in use: the site
menu, the shortcut) and ``offered`` (everything Settings → Manage sites can turn on).
"""
from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass

from . import asmr, dlsite, hanime1, mediaserver, site
from .rating import RATING_ALL, RATING_ECCHI

IWARA = "iwara"
ORENO3D = "oreno3d"  # auxiliary search engine for the Iwara provider
ASMR = asmr.SOURCE
DLSITE = dlsite.SOURCE
AUDIO_WORKS = (ASMR, DLSITE)  # sites of works made of many tracks: they play in the audio player
JELLYFIN = mediaserver.JELLYFIN
EMBY = mediaserver.EMBY
MEDIA_SERVERS = mediaserver.KINDS
ONLINE_ONLY = (DLSITE, *MEDIA_SERVERS)  # nothing from their Home is queued to download
ACCOUNT_ONLY = (DLSITE, *MEDIA_SERVERS)  # nothing to browse there as a guest


@dataclass(frozen=True)
class MediaKeys:
    """Mapping between portable media keys, native IDs and watch links."""

    prefix: str
    native_id: Callable[[str], str]
    key_from_url: Callable[[str], str]
    is_site_url: Callable[[str], bool]
    watch_url: Callable[[str], str]
    cover_url: Callable[[str], str] | None = None
    # The key a link to the item's page resolves to when that page belongs to a larger item
    # (an ASMR.one file → its work, a version of a Hanime1 film → the film); keys that stand alone
    # return themselves.
    parent: Callable[[str], str] = lambda key: key


@dataclass(frozen=True)
class BrowseSite:
    key: str
    label: str
    short: str
    provider: str
    fixed_rating: str = ""
    opt_in: str = ""
    available: Callable[[], bool] | None = None
    active: Callable[[], bool] | None = None
    media_keys: MediaKeys | None = None

    def supported(self) -> bool:
        return self.available is None or self.available()

    def enabled(self) -> bool:
        return self.supported() and (self.active is None or self.active())

    def listed(self) -> bool:
        """In the site menu. Iwara needs no turning on, but either of its hosts can be left out."""
        return self.enabled() and (bool(self.opt_in) or self.key not in _saved_keys("sites_hidden"))


class _AsmrSite(BrowseSite):
    """ASMR.one, or the self-hosted Kikoeru server chosen in its place: the name follows the server."""

    def __getattribute__(self, name: str):
        if name == "label":
            return asmr.site_name()
        return super().__getattribute__(name)


def _media_server(kind: str, short: str) -> BrowseSite:
    """A Jellyfin or Emby server: offered once its address is set; its content filter is the server's own."""
    return BrowseSite(
        kind, mediaserver.label(kind), short, kind, fixed_rating=RATING_ALL, opt_in=f"{kind}_enabled",
        available=lambda: mediaserver.available() and bool(mediaserver.server(kind)),
        active=lambda: mediaserver.enabled(kind),
        media_keys=MediaKeys(f"{kind}-", lambda key: mediaserver.native_id(key) if mediaserver.owns(kind, key) else "",
                             lambda url: mediaserver.key_from_url(kind, url),
                             lambda url: mediaserver.is_site_url(kind, url), mediaserver.watch_url),
    )


# The library's filters keep this order; the site menu and the shortcut start from it (``ordered``).
BROWSE_SITES = {
    **{key: BrowseSite(key, item.label, key.upper(), IWARA) for key, item in site.SITES.items()},
    hanime1.SOURCE: BrowseSite(
        hanime1.SOURCE, "Hanime1", "H1", hanime1.SOURCE, fixed_rating=RATING_ECCHI,
        opt_in="hanime1_enabled", available=lambda: hanime1.available(), active=lambda: hanime1.enabled(),
        media_keys=MediaKeys(hanime1.PREFIX, hanime1.native_id, hanime1.key_from_url,
                             hanime1.is_site_url, hanime1.watch_url, hanime1.media_url, parent=hanime1.film_key),
    ),
    asmr.SOURCE: _AsmrSite(
        asmr.SOURCE, "ASMR.one", "ASMR", asmr.SOURCE, opt_in="asmr_enabled",
        available=lambda: asmr.available(), active=lambda: asmr.enabled(),
        media_keys=MediaKeys(asmr.PREFIX, asmr.native_key, asmr.key_from_url, asmr.is_site_url, asmr.watch_url,
                             asmr.cover_url, parent=asmr.work_of),
    ),
    DLSITE: BrowseSite(
        DLSITE, dlsite.LABEL, "DL", DLSITE, opt_in="dlsite_enabled",
        available=lambda: dlsite.available(), active=lambda: dlsite.enabled(),
        media_keys=MediaKeys(dlsite.PREFIX, dlsite.native_key, dlsite.key_from_url, dlsite.is_site_url,
                             dlsite.watch_url, dlsite.cover_url, parent=dlsite.work_of),
    ),
    JELLYFIN: _media_server(JELLYFIN, "JF"),
    EMBY: _media_server(EMBY, "EMBY"),
}


# A provider is a native source. A third-party index also belongs to that provider,
# but has no separate account, library namespace or destination in the site menu.
MEDIA_SITES = tuple(item for item in BROWSE_SITES.values() if item.media_keys is not None)
NATIVE_PROVIDERS = tuple(dict.fromkeys(item.provider for item in BROWSE_SITES.values()))
_INDEXES = {IWARA: (ORENO3D,)}
SEARCH_SOURCES = tuple(source for provider in NATIVE_PROVIDERS
                       for source in (provider, *_INDEXES.get(provider, ())))


def media_site(video_id: str) -> BrowseSite | None:
    """A namespaced media key identifies its site. Shared Iwara IDs need the record's host."""
    return next((item for item in MEDIA_SITES if item.media_keys.native_id(video_id)), None)


def normalize_search_source(value: object) -> str:
    source = str(value or "").strip().casefold()
    return source if source in SEARCH_SOURCES else IWARA


def multiple_providers() -> bool:
    return len({item.provider for item in choices(enabled_only=True)}) > 1


def for_provider(provider: str, iwara_site: str) -> BrowseSite:
    """Search engines such as Oreno3D share the selected Iwara host."""
    current = BROWSE_SITES[site.normalize(iwara_site)]
    if provider == current.provider:
        return current
    return next((item for item in BROWSE_SITES.values() if item.provider == provider), current)


def search_provider(source: str) -> str:
    item = BROWSE_SITES.get(source)
    if item:
        return item.provider
    return source if source in NATIVE_PROVIDERS else IWARA


def choices(*, enabled_only: bool = False) -> tuple[BrowseSite, ...]:
    return tuple(item for item in BROWSE_SITES.values()
                 if (item.enabled() if enabled_only else item.supported()))


# ── the user's own list (Settings → Manage sites) ────────────────────────────


def _saved_keys(name: str) -> list[str]:
    from ..config import app_config

    return [key for key in str(getattr(app_config, name, "") or "").split(",") if key in BROWSE_SITES]


def ordered(items: Iterable[BrowseSite]) -> tuple[BrowseSite, ...]:
    """In the order the user gave the sites; one added to the app since comes last."""
    place = {key: n for n, key in enumerate(_saved_keys("site_order"))}
    return tuple(sorted(items, key=lambda item: place.get(item.key, len(place))))


def listed(current: str = "") -> tuple[BrowseSite, ...]:
    """The sites in use. ``current``, the site on screen, is among them even when it is left out of the
    menu (a pasted link leads there), and there is always one."""
    found = tuple(item for item in BROWSE_SITES.values()
                  if item.listed() or (item.key == current and item.enabled()))
    return ordered(found) or (BROWSE_SITES[site.SITE_TV],)


def first(iwara_site: str) -> BrowseSite:
    """Where to go when the site on screen leaves the menu: its top one (Iwara: the host used last)."""
    found = listed()
    if found[0].provider == IWARA:
        return next((item for item in found if item.key == iwara_site), found[0])
    return found[0]


def offered() -> tuple[BrowseSite, ...]:
    """Every site this device can use, a media server without an address yet included."""
    return ordered(item for item in BROWSE_SITES.values()
                   if item.supported() or (item.provider in MEDIA_SERVERS and mediaserver.available()))


def set_order(keys: Iterable[str]) -> None:
    from ..config import app_config

    app_config.site_order = ",".join(key for key in keys if key in BROWSE_SITES)


def set_hidden(key: str, hidden: bool) -> None:
    """Leave an Iwara host out of the menu (its links, downloads and subscriptions go on working)."""
    from ..config import app_config

    kept = [item for item in _saved_keys("sites_hidden") if item != key]
    app_config.sites_hidden = ",".join([*kept, key] if hidden else kept)
