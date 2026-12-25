"""App-wide state the shell and every page read.

An observable dataclass: assigning a field re-renders the components that
read it.  Only the event loop writes it (``services/events.py`` hops
signal_bus events over first).
"""
from __future__ import annotations

from dataclasses import dataclass, field

import flet as ft

from ...core import hanime1, providers
from ..layout import LayoutState
from ..routes import HOME, route


@ft.observable
@dataclass
class AppState:
    layout: LayoutState = field(default_factory=lambda: LayoutState(1280, 800))
    destination: str = HOME
    path: str = field(default_factory=lambda: route(HOME))
    can_back: bool = False
    home_revision: int = 0
    download_rules_revision: int = 0
    download_marks_revision: int = 0
    sites_revision: int = 0  # a site was turned on or off, hidden or moved (Settings → Manage sites)
    language: str = "zh"
    theme_mode: str = "auto"
    rating: str = "all"
    site: str = "tv"  # last Iwara X-Site, also while browsing Hanime1
    provider: str = providers.IWARA
    hanime_name: str = ""
    asmr_name: str = ""  # the signed-in ASMR.one account ("" for the guest)
    server_names: dict = field(default_factory=dict)  # Jellyfin / Emby kind -> the signed-in account there
    dlsite_signed_in: bool = False  # DLsite Play (its sign-in names no user)
    logged_in: bool = False
    iwara_login_epoch: int = 0
    active_downloads: int = 0
    staged_downloads: int = 0
    account_open: bool = False
    drawer_open: bool = False  # phones: the navigation drawer (components/nav_drawer.py)
    profile: dict = field(default_factory=dict)  # the signed-in account (core/account.current_profile)
    cover_size: int = 224  # the shared cover width (presentation/media/card_size.py)
    mini: dict = field(default_factory=dict)  # the video playing on in the corner: {video_id, title, site}
    nas: str = ""  # the IwaraTool server downloads go to (core/remote), "" when they stay here

    @property
    def browse_site(self) -> providers.BrowseSite:
        return providers.for_provider(self.provider, self.site)

    @property
    def hanime(self) -> bool:
        return self.provider == hanime1.SOURCE

    @property
    def asmr(self) -> bool:
        return self.provider == providers.ASMR

    @property
    def works(self) -> str:
        """The site of audio works being browsed (ASMR.one or DLsite Play), ``""`` on any other site."""
        return self.provider if self.provider in providers.AUDIO_WORKS else ""

    @property
    def media_server(self) -> str:
        """The Jellyfin or Emby kind being browsed, ``""`` on any other site."""
        return self.provider if self.provider in providers.MEDIA_SERVERS else ""


# Provides the ``Shell`` controller (state + actions) to every component below the root.
ShellContext = ft.create_context(None)


def subscribe(state: AppState) -> None:
    """Re-render the calling component when ``state`` changes.

    The context carries the ``Shell`` (state plus actions), which is not
    observable itself, so components subscribe to its state explicitly.
    """

    ft.use_state(state)


_MOUNTED: dict[int, object] = {}  # id(page) → its shell: one per window, one per browser tab in server mode


def register_shell(shell) -> None:
    """Called by ``app.mount``: the fallback for ``use_shell`` below."""
    _MOUNTED[id(shell.page)] = shell


def unregister_shell(shell) -> None:
    """A browser tab's session ended (server mode)."""
    if _MOUNTED.get(id(shell.page)) is shell:
        del _MOUNTED[id(shell.page)]


def _current_page():
    try:
        return ft.context.page
    except Exception:  # outside a session (a worker thread, tests)
        return None


def mounted_shell():
    """The shell of the current session outside a component (shutdown), None before ``app.mount``.

    Desktop and phone apps have exactly one; in server mode each browser tab
    has its own and the Flet session context tells them apart.
    """
    page = _current_page()
    if page is not None and id(page) in _MOUNTED:
        return _MOUNTED[id(page)]
    if len(_MOUNTED) == 1:
        return next(iter(_MOUNTED.values()))
    return None


def use_shell():
    """The ``Shell`` of the window this component renders in (and subscribe to its state).

    Flet (seen with 1.1.3) loses the context for a component that re-renders on its own
    inside a memoized parent that was skipped (the parent component object is
    replaced and its contexts cleared; ``VideoGrid`` and the library rows are
    memoized), so the session's registered shell stands in.
    """

    shell = ft.use_context(ShellContext)
    if shell is None:
        shell = mounted_shell()
    if shell is not None:
        subscribe(shell.state)
    return shell
