"""What the library shows and how: search, filters, sorting and view (scope, order of the authors and view are remembered)."""
from __future__ import annotations

from ...config import app_config
from ...presentation.history import library as lib

VIEW_KEY = "history_view_mode_v1"  # same keys as the old page (separate data folders)
SCOPE_KEY = "history_scope_v1"
AUTHOR_SORT_KEY = "history_author_sort_v1"


class LibraryFilters:
    @property
    def filtered(self) -> bool:
        state = self.state
        return (bool(state.query.strip()) or state.state_filter != lib.STATE_ALL or state.scope != lib.SCOPE_ALL
                or bool(state.tags) or bool(state.source_site))

    def set_query(self, value: str) -> None:
        self.state.query = str(value or "")
        self.apply()

    def set_field(self, value: str) -> None:
        self.state.search_field = lib.SEARCH_FIELDS.index(value) if value in lib.SEARCH_FIELDS else 0
        self.apply()

    def set_state_filter(self, value: int) -> None:
        self.state.state_filter = int(value)
        self.apply()

    def set_scope(self, scope: str) -> None:
        if scope in lib.SCOPES:
            self.state.scope = scope
            app_config.set_ui_value(SCOPE_KEY, scope)
            self.apply()

    def toggle_tag(self, tag: str) -> None:
        chosen = {t.casefold(): t for t in self.state.tags}
        if tag.casefold() in chosen:
            chosen.pop(tag.casefold())
        else:
            chosen[tag.casefold()] = tag
        self.state.tags = frozenset(chosen.values())
        self.apply()

    def clear_tags(self) -> None:
        if self.state.tags:
            self.state.tags = frozenset()
            self.apply()

    def set_author(self, author: str) -> None:
        self.state.author = str(author or "")
        self.apply()

    def set_author_sort(self, order: str) -> None:
        self.state.author_sort = order
        app_config.set_ui_value(AUTHOR_SORT_KEY, order)
        self._rebuild_authors()
        self.state.revision += 1

    def set_sort(self, column: str) -> None:
        """A new column starts in its natural direction; the same column again flips it."""
        state = self.state
        if column == state.sort:
            state.reverse = not state.reverse
        else:
            state.sort, state.reverse = column, column in lib.DESCENDING_FIRST
        self.apply()

    def set_view(self, view: str) -> None:
        self.state.view = view
        app_config.set_ui_value(VIEW_KEY, view)
