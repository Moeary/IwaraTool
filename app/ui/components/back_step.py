"""Something open on a page that the system Back closes before it leaves the page: a selection, a picker."""
from __future__ import annotations

from collections.abc import Callable

import flet as ft


def use_back_step(shell, active: bool, close: Callable[[], None]) -> None:
    """While ``active`` and mounted, the phone's Back calls ``close`` instead of leaving (``Shell.back``)."""
    latest = ft.use_ref(None)
    latest.current = close

    def register():
        if not active:
            return None

        def step() -> None:
            latest.current()

        shell.back_steps.append(step)
        return lambda: step in shell.back_steps and shell.back_steps.remove(step)

    ft.use_effect(register, [active])
