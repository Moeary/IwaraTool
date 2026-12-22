"""Site changes coordinate search, navigation and the saved Iwara content filter."""
from __future__ import annotations

from collections.abc import Callable

from ..config import app_config
from ..core import hanime1, providers
from ..core.rating import RATING_GENERAL
from ..presentation import clipboard_links, preferences
from . import routes
from .stores.search_context import SearchPlace


def startup_site() -> providers.BrowseSite:
    source = str(app_config.get_ui_value("browse_source", app_config.search_default_source))
    saved = providers.for_provider(source, preferences.current_site())
    return saved if saved.enabled() else providers.for_provider(providers.IWARA, preferences.current_site())


class BrowsingActions:
    def set_rating(self, rating: str) -> None:
        if not self.state.browse_site.fixed_rating:
            self.state.rating = preferences.set_rating(rating)
        self.state.drawer_open = self.state.account_open = False

    def cycle_rating(self) -> None:
        if not self.state.browse_site.fixed_rating:
            self.state.rating = preferences.cycle_rating()

    def _on_rating_changed(self, _rating: str) -> None:
        # A second tab can change the Iwara filter while this one is on another provider.
        rating = preferences.current_rating()
        self.state.rating = self.state.browse_site.fixed_rating or rating
        if self.state.rating == RATING_GENERAL:
            self._hide_hanime()
        self.likes.clear()
        self.page.run_task(self.search.rerun)
        self.home.set_rating(rating)
        self.asmr_home.set_rating(rating)
        self.asmr_works.set_rating(rating)
        self.audio.rating_changed(rating)

    def _sync_iwara_site(self) -> None:
        """Do this before opening a pasted link. A later site_changed must not close the new video."""
        key = preferences.current_site()
        if key == self.state.site:
            return
        self.state.site = key
        self.details.clear_site(hanime=False)
        self.likes.clear()
        if self.state.provider == providers.IWARA:
            self.search.switch_site(self.state.browse_site)
            self.navigator.reset_browsing()

    def _on_site_changed(self, _key: str) -> None:
        self._sync_iwara_site()
        self.page.run_task(self.home.reload_all)
        self._reload_subscriptions()

    def browsing_changed(self, provider: str) -> None:
        """Search, history, creator links and the site picker share a browsing context."""
        if self.state.provider == provider:
            return
        if self.state.hanime:
            self.hanime_home.pause()
        if self.state.asmr:
            self.asmr_home.pause()
        if self.state.media_server:
            self.media_homes[self.state.media_server].pause()
        self.state.provider = provider
        self.state.rating = self.state.browse_site.fixed_rating or preferences.current_rating()
        app_config.set_ui_value("browse_source", provider)
        if self._return_to in routes.BROWSING:
            self._return_to = routes.HOME
        self.navigator.reset_browsing()
        if self.state.hanime:
            self.page.run_task(self.hanime_account.restore)
        elif self.state.asmr:
            self.page.run_task(self.asmr_account.restore)
        elif self.state.media_server:
            self.page.run_task(self.media_accounts[self.state.media_server].restore)
        if not self.state.hanime and self.state.rating == RATING_GENERAL:
            self._hide_hanime()

    def _hide_hanime(self) -> None:
        if hanime1.native_id(self.state.mini.get("video_id", "")):
            self.stop_mini()
        self.details.clear_site(hanime=True)

    def disable_hanime(self) -> None:
        self._hide_hanime()
        self.search.disable_hanime()
        self.hanime_home.close()
        self.hanime_account.close()
        app_config.set_ui_value("browse_source", providers.IWARA)

    def set_site(self, key: str) -> None:
        """Only a direct site choice can enable a provider. A pasted URL never can."""
        target = providers.BROWSE_SITES.get(key)
        if not target or not target.supported():
            return
        target.activate()
        if target.provider == providers.IWARA:
            preferences.set_site(key)
            self._sync_iwara_site()
        self.search.switch_site(target)
        self.state.drawer_open = self.state.account_open = False

    def pick_site(self, key: str) -> None:
        """A site chosen to browse it: from a page every site shares (Downloads, the library, Settings…)
        that is its Home, or nothing on screen would answer the choice."""
        self.set_site(key)
        if self.state.browse_site.key == key and self.state.destination not in routes.BROWSING:
            self.navigator.switch(routes.HOME)
        self.leave_player()

    def open_search(self, run: Callable[[], None], *, options_open: bool | None = None) -> None:
        """Run a search from a link and show it.  What the Search page showed before is part of the step
        Back returns over: a circle opened from a work leads back to the work, then to the search it came from."""
        site, before = self.search.site_key, self.search.place()
        run()
        if options_open is not None:
            self.search.set_options_open(options_open)
        if self.search.site_key != site:
            self.open(routes.route(routes.SEARCH))  # another site keeps its own Search page
        elif self.state.path == routes.route(routes.SEARCH) and before.request is None:
            return  # already here, and nothing was found yet to go back to
        else:
            self.open(routes.route(routes.SEARCH), before=before)

    def search_step(self, before: SearchPlace) -> None:
        """A keyword typed on the Search page replaced the results of another one."""
        path = routes.route(routes.SEARCH)
        if self.state.path == path:
            self.open(path, before=before)

    def open_link(self, link: clipboard_links.BrowseLink, *, from_clipboard: bool = False) -> None:
        """A pasted link never enables a site. Recheck availability when the user acts."""
        site = providers.BROWSE_SITES.get(link.site)
        if not site or not site.enabled():
            return
        if from_clipboard and site.fixed_rating and self.state.rating == RATING_GENERAL:
            return
        if site.key != self.state.browse_site.key:
            self.set_site(site.key)
        if self.state.browse_site.key != site.key:
            return
        if link.filters:
            filters = link.filters
            self.open_search(lambda: self.search.browse_hanime(
                keyword=filters.keyword, genre=filters.genre, sort=filters.sort, filters=filters.hanime),
                options_open=True)
        elif link.kind == "playlist":
            self.open_search(lambda: self.search.search_for(providers.IWARA, link.url, "playlists"), options_open=True)
        elif link.kind == "profile":
            self.open(routes.route(routes.AUTHOR, link.key))
        else:
            self.open(routes.route(routes.DETAIL, link.kind, link.key))

    def toggle_site(self) -> None:
        # The shortcut cycles only through sites already enabled by the user.
        keys = [choice.key for choice in providers.choices(enabled_only=True)]
        current = self.state.browse_site.key
        if keys:
            self.pick_site(keys[(keys.index(current) + 1) % len(keys)] if current in keys else keys[0])
