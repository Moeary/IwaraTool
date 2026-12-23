"""The Search page on a site that needs an account: a server's libraries and grid filters, and the sign-in's
coming and going."""
from __future__ import annotations

from ...core import providers


class MediaSearch:
    """Mixed into ``SearchStore``."""

    def media_libraries(self) -> tuple[tuple[str, str], ...]:
        """The server's libraries as ``(id, name)``, once read (``load_media_libraries``)."""
        return self._libraries.get(self.state.source, ())

    async def load_media_libraries(self) -> None:
        from ...core.mediaserver import browse

        kind = self.state.source
        session = getattr(self.shell, "media_accounts", {}).get(kind)
        if session is None or not session.signed_in:
            return
        epoch = session.state.epoch
        try:
            found = await session.call(browse.libraries, kind)
        except Exception:
            return  # the page searches every library without the chips
        named = tuple((item.id, item.name) for item in found if item.collection_type not in ("playlists", "boxsets"))
        if epoch != session.state.epoch:
            return
        if self._libraries.get(kind) != named:
            self._libraries[kind] = named
            if self.state.library and self.state.library not in dict(named):
                self.state.library = ""  # a library this account no longer sees
            self.state.revision += 1

    def set_library(self, library: str) -> None:
        if library == self.state.library:
            return
        self.state.library = library
        self.state.media_filter = None  # genres, tags and years differ from one library to the next
        self.auto_search()

    def set_media_filter(self, query) -> None:
        self.state.media_filter = query
        self.auto_search()

    def await_account(self, keyword: str) -> None:
        """Nothing to search before the sign-in (the page asks for it; a kept one may be on its way back)."""
        self._forget_results()
        self._awaiting = keyword

    def account_changed(self, provider: str) -> None:
        """Signed out of a site that shows nothing to guests (Jellyfin, Emby, DLsite Play), or into another
        account: what the last one found (results, saved drafts' results, its libraries) is gone, and a search
        still running is dropped. One that waited for the sign-in runs now, unless something else was typed."""
        self.invalidate_results(providers.search_provider(provider))
        self._libraries.pop(provider, None)
        for saved in self._snapshots.values():  # a library or filters the last account chose
            if saved.source == provider:
                saved.library, saved.media_filter = "", None
        state, awaiting = self.state, self._awaiting
        if state.source != provider:
            return
        self._restart()
        self._forget_results()
        state.library, state.media_filter = "", None
        if awaiting is not None and awaiting == state.keyword.strip() and not self._signed_out():
            self.shell.page.run_task(self._auto_search, bool(awaiting), self._generation)
