"""What a window keeps for each site: its sign-in and its Home (one of ``Shell``'s parts)."""
from __future__ import annotations

from ..core import hanime1, providers
from .stores.asmr_account import AsmrSession
from .stores.dlsite_account import DlsiteSession
from .stores.hanime import HanimeSession
from .stores.hanime_home import HanimeHomeStore
from .stores.home import HomeStore
from .stores.media_home import MediaHomeStore
from .stores.media_playback import MediaReports
from .stores.media_server import MediaServerSessions
from .stores.media_views import MediaViews
from .stores.works_home import AsmrHomeStore, DlsiteHomeStore


class SiteStores:
    def open_sites(self, manager) -> None:
        """Every site's stores; Iwara's account is the program's (``core/account``), not a window's."""
        self.hanime_account = HanimeSession(self)
        self.asmr_account = AsmrSession(self, manager)
        self.dlsite_account = DlsiteSession(self)
        self.media_accounts = MediaServerSessions(self)
        self.media_views = MediaViews()  # how each Jellyfin / Emby container page was left
        self.media_reports = MediaReports(self)
        self.home = HomeStore(self, manager)
        self.hanime_home = HanimeHomeStore(self, manager)
        self.asmr_home = AsmrHomeStore(self, manager)
        self.dlsite_home = DlsiteHomeStore(self, manager)
        self.media_homes = {kind: MediaHomeStore(self, manager, kind) for kind in providers.MEDIA_SERVERS}
        self.homes = {providers.IWARA: self.home, hanime1.SOURCE: self.hanime_home, providers.ASMR: self.asmr_home,
                      providers.DLSITE: self.dlsite_home, **self.media_homes}

    def site_session(self, provider: str):
        """The window's sign-in on a site; None on Iwara."""
        return {hanime1.SOURCE: self.hanime_account, providers.ASMR: self.asmr_account,
                providers.DLSITE: self.dlsite_account, **self.media_accounts}.get(provider)

    def can_browse(self, site: providers.BrowseSite) -> bool:
        """The site shows something now: to a guest, or to an account signed in there (a kept sign-in counts)."""
        session = self.site_session(site.provider)
        return site.provider not in providers.ACCOUNT_ONLY or session.signed_in or session.saved_login

    def restore_site(self) -> None:
        """The kept sign-in of the site being browsed (each session tries once per window)."""
        session = self.site_session(self.state.provider)
        if session is not None:
            self.page.run_task(session.restore)

    def pause_site(self) -> None:
        """Another site takes over: what the Home of this one was loading is dropped."""
        store = self.homes[self.state.provider]
        if store is not self.home:
            store.pause()

    def close_sites(self) -> None:
        for store in self.homes.values():
            if store is not self.home:
                store.close()
        self.hanime_account.close()
        self.asmr_account.close()
        self.dlsite_account.close()
        self.media_reports.close()
        self.media_accounts.close()
