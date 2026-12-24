"""Where the Flet shell is, and how Back gets out of it.

No Flet import.  Every shell destination has a ``Destination`` handle that
remembers the route it shows (detail and author routes open *over* the
destination they were reached from) plus, optionally, the state its page
store hands over.  The back stacks are ``presentation.navigation``'s, the same
rules as the PySide6 window: switching destinations is not a step, each
destination goes back through its own steps, and a link into another
destination is recorded there so Back returns to the caller.
"""
from __future__ import annotations

from typing import Any, Callable

from ..presentation.navigation import NavigationController
from . import routes


class Destination:
    """One shell destination; its snapshot is its route plus its page's state."""

    def __init__(self, name: str):
        self.name = name
        self.path = routes.route(name)
        self.snapshot_state: Callable[[], Any] | None = None
        self.restore_state: Callable[[Any], None] | None = None

    def nav_snapshot(self) -> tuple[str, Any]:
        return self.path, self.snapshot_state() if self.snapshot_state else None

    def nav_restore(self, state: tuple) -> None:
        path, page_state, *other = state
        self.path = path
        self._restore(page_state)
        if other:  # what the link changed on the destination it opened (``ShellNavigator.open``)
            target, before = other
            target._restore(before)

    def _restore(self, page_state: Any) -> None:
        if self.restore_state is not None and page_state is not None:
            self.restore_state(page_state)

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"Destination({self.path})"


class ShellNavigator:
    """Destination switching, route opening and Back for one window.

    ``on_change(destination, path)`` runs after every move so the store (and
    so the interface) follows.
    """

    def __init__(self, on_change: Callable[[str, str], None], *, start: str = routes.HOME):
        self._on_change = on_change
        self.destinations = {name: Destination(name) for name in routes.DESTINATIONS}
        self.current = self.destinations.get(start, self.destinations[routes.HOME])
        self.history = NavigationController(
            resolve_page=lambda page: page,
            current_page=lambda: self.current,
            switch_to=self._show,
        )

    # ── state ────────────────────────────────────────────────────────────────

    @property
    def path(self) -> str:
        return self.current.path

    def can_go_back(self) -> bool:
        return self.history.can_go_back() or not routes.parse(self.current.path).is_root

    def _show(self, destination: Destination) -> None:
        self.current = destination

    def _changed(self) -> None:
        self._on_change(self.current.name, self.current.path)

    # ── moves ────────────────────────────────────────────────────────────────

    def reset_browsing(self) -> None:
        """Keep shared pages, including the library record beneath a site-specific overlay."""
        def overlay(path: str) -> bool:
            return routes.parse(path).destination in (routes.DETAIL, routes.AUTHOR)

        stacks = self.history.stacks()
        for name, page in self.destinations.items():
            if name in routes.BROWSING:
                page.path = routes.route(name)
                stacks.pop(page, None)
                continue
            steps = [s for s in stacks.get(page, ())
                     if s.page.name not in routes.BROWSING and s.state and not overlay(s.state[0])]
            if overlay(page.path):
                if steps and steps[-1].page is page:
                    page.nav_restore(steps.pop().state)
                else:
                    page.path = routes.route(name)
            stacks[page] = steps
        self.history.replace(stacks)
        self._changed()

    def switch(self, name: str) -> None:
        """Rail / bottom bar / Ctrl+1…: show a destination as the user left it."""

        target = self.destinations.get(name)
        if target is None or target is self.current:
            return
        self.current = target
        self._changed()

    def go_root(self, name: str) -> None:
        """Re-selecting the current destination returns it to its top (not a step).

        The steps taken since it was there go too: Back from the top does not lead into them again."""

        target = self.destinations.get(name)
        if target is None:
            return
        self.current = target
        root = routes.route(name)
        if target.path != root:
            stacks = self.history.stacks()
            steps = stacks.get(target, [])
            top = next((i for i in range(len(steps) - 1, -1, -1)
                        if steps[i].page is target and steps[i].state and steps[i].state[0] == root), None)
            if top is not None:
                del steps[top:]
                self.history.replace(stacks)
        target.path = root
        self._changed()

    def open(self, path: str, *, before: Any = None) -> None:
        """Follow a link; the place left behind is a step Back returns to.

        ``before``: the state of the destination it opens as it was before the link changed it (a new
        search replaces the Search page's).  Back puts it back, also when only that state changed.
        """

        route = routes.parse(path, fallback=self.current.name)
        if route.destination in (routes.DETAIL, routes.AUTHOR):
            target = self.current  # opens over the destination it came from
        else:
            target = self.destinations[route.destination]
        if route.path == target.path and target is self.current and before is None:
            return
        self._record(target, before)
        self.current = target
        target.path = route.path
        self._changed()

    def _record(self, target: Destination, before: Any) -> None:
        if before is None:
            self.history.record(self.current, into=target)
        elif target is self.current:
            self.history.record(self.current, into=target, state=(self.current.path, before))
        else:
            top = self.history.entries(target)[-1:]
            if top and top[0].page is self.current and top[0].state[0] == self.current.path:
                return  # the same link again: Back undoes both
            path, own = self.current.nav_snapshot()
            self.history.record(self.current, into=target, state=(path, own, target, before))

    def show(self, path: str) -> None:
        """Change the current destination's sub-route without a Back step (a list beside its detail, another
        version of the film whose page is open)."""

        route = routes.parse(path, fallback=self.current.name)
        over = route.destination in (routes.DETAIL, routes.AUTHOR)  # these open over the destination in view
        target = self.current if over else self.destinations.get(route.destination)
        if target is None or target is not self.current or route.path == target.path:
            return
        target.path = route.path
        self._changed()

    def back(self) -> bool:
        if self.history.back():
            self._changed()
            return True
        route = routes.parse(self.current.path)
        if not route.is_root:  # reached a sub-route without steps (a deep link)
            self.current.path = routes.route(self.current.name)
            self._changed()
            return True
        return False
