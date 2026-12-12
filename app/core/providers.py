"""Browsing sites and their capabilities. Only Iwara hosts belong in the X-Site table."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from . import hanime1, site
from .rating import RATING_ECCHI

IWARA = "iwara"


@dataclass(frozen=True)
class BrowseSite:
    key: str
    label: str
    short: str
    provider: str
    fixed_rating: str = ""
    opt_in: str = ""
    available: Callable[[], bool] | None = None

    def supported(self) -> bool:
        return self.available is None or self.available()

    def enabled(self) -> bool:
        from ..config import app_config

        return self.supported() and (not self.opt_in or bool(getattr(app_config, self.opt_in)))

    def activate(self) -> None:
        from ..config import app_config

        if self.opt_in and self.supported() and not getattr(app_config, self.opt_in):
            setattr(app_config, self.opt_in, True)


# Keep insertion order for the site menu, keyboard shortcut and library filters.
BROWSE_SITES = {
    **{key: BrowseSite(key, item.label, key.upper(), IWARA) for key, item in site.SITES.items()},
    hanime1.SOURCE: BrowseSite(hanime1.SOURCE, "Hanime1", "H1", hanime1.SOURCE,
                               RATING_ECCHI, "hanime1_enabled", lambda: hanime1.available()),
}


def for_provider(provider: str, iwara_site: str) -> BrowseSite:
    """Search engines such as Oreno3D share the selected Iwara host."""
    current = BROWSE_SITES[site.normalize(iwara_site)]
    if provider == current.provider:
        return current
    return next((item for item in BROWSE_SITES.values() if item.provider == provider), current)


def search_provider(source: str) -> str:
    item = BROWSE_SITES.get(source)
    return item.provider if item else IWARA


def choices(*, enabled_only: bool = False) -> tuple[BrowseSite, ...]:
    return tuple(item for item in BROWSE_SITES.values()
                 if (item.enabled() if enabled_only else item.supported()))
