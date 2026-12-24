"""Keep the app usable when a part of it fails, and leave a trace in the log.

Flet's own answers are hard ones.  An exception in an event handler or an effect covers the window with its error
screen until the app is started again.  One while a component is drawn ends the task that draws, without a word: what
waited there is lost, and at a bad moment nothing is ever drawn again.  Here the failing part keeps what it showed (or
shows a note in its place), everything else goes on, and the details go to the log that a report includes.

What Flutter itself cannot build is a grey block on the screen: the client tells of it (``client_failed``).
"""
from __future__ import annotations

import asyncio
import re
import time
import weakref
from collections import deque
from contextlib import suppress

import flet as ft
from flet.components.component import Component
from flet.components.hooks.use_effect import EffectHook

from ...core.diagnostics import redact
from ...i18n import tr
from ...logging_setup import get_logger
from .. import routes
from ..icons import AppIcon
from ..stores.app_state import mounted_shell
from ..theme import palette_for, text_style
from ..tokens import TYPE, Size, Space
from .notify import notice

AGAIN = 20.0  # seconds in which the same failure is told once: a part may be drawn five times a second
CLIENT_AGAIN = 600.0  # the same for the client's, which come with every frame, or with every picture while offline
_LIBRARY_PAGES = ("played", "temp", "folders")  # any other part of a library route is a work's
logger = get_logger(__name__)
recent: deque[str] = deque(maxlen=20)  # what failed, and what the client told, for the build's self-check
client_told: deque[str] = deque(maxlen=20)
_told: dict[str, float] = {}  # a failure -> until when it is not told again
_draw, _redraw = Component.before_update, Component.update


def install() -> None:
    """Every component of this process is drawn with the net below (doing this again changes nothing)."""
    Component.before_update, Component.update = _before_update, _update


def watch(page: ft.Page) -> None:
    """From here on a failing handler or effect of this window gives a notice instead of Flet's error screen."""
    page.session.error = _action_failed


def client_failed(event: ft.ControlEvent) -> None:
    """``Page.on_error``: something Flutter could not build, a picture it could not load…  For the log alone, since
    much of it shows nowhere.  The log gets attached to public reports: it names the kind of page and the server, not
    the work or the picture."""
    text = " ".join(str(event.data or "").split())
    client_told.append(text)
    kind = _kind_of_page()
    if _news(f"{kind} {re.sub('[0-9]+', '0', text)}", CLIENT_AGAIN):
        logger.warning("The client reports an error (%s): %s", kind,
                       redact(re.sub(r"(https?://[^/\s]+)/\S*", r"\1/…", text))[:500])


def _kind_of_page() -> str:
    """The page that is open, without whose or which work's it is."""
    shell = mounted_shell()
    place = routes.parse(shell.state.path if shell is not None else "")
    part = place.parts[0] if place.parts else ""
    named = place.destination in (routes.DETAIL, routes.SETTINGS, routes.HOME) or part in _LIBRARY_PAGES
    return f"{place.destination}/{part}" if part and named else place.destination


def _news(what: str, again: float = AGAIN) -> bool:
    now = time.monotonic()
    for key in [key for key, until in _told.items() if until <= now]:
        del _told[key]
    if what in _told:
        return False
    _told[what] = now + again
    return True


def _lines(shell, detail: str) -> list[str]:
    """Where to find the details (a browser page has no log to export), and the error itself in short."""
    hint = tr("The details are in the log (Settings → About → Export logs).",
              "详情已写入日志（设置 → 关于 → 导出日志包）。",
              "詳細はログに記録しました（設定 → 情報 → ログを書き出す）。")
    return [*([hint] if shell is not None and shell.caps.logs else []), redact(" ".join(detail.split()))[:200]]


def _tell(title: str, detail: str) -> None:
    """A notice, once what runs now is done: it may be drawing."""
    shell = mounted_shell()

    def show() -> None:
        try:
            notice(shell.page, "error", title, "\n".join(_lines(shell, detail)), duration_ms=8000)
        except Exception:  # the window is closing
            logger.debug("A failure could not be shown", exc_info=True)

    if shell is not None:
        with suppress(RuntimeError):  # not on the event loop: the log has it
            asyncio.get_running_loop().call_soon(show)


def _action_failed(message: str) -> None:
    """In place of ``Session.error``: ``message`` is the exception's text and its traceback."""
    lines = str(message).strip().splitlines() or [""]
    if _news(lines[-1]):
        recent.append(lines[-1])
        logger.error("A part of the app failed: %s", message)
        _tell(tr("Something went wrong", "出了点问题", "問題が発生しました"), lines[-1])


def _before_update(self: Component) -> None:
    """The first drawing, and those its parent asks for."""
    try:
        _draw(self)
    except Exception as error:
        _drawing_failed(self, error)
        shown = self._state.last_b
        if shown is None:
            shown = _note(self, error)
            object.__setattr__(shown, "_frozen", True)
        else:
            for item in shown if isinstance(shown, list) else [shown]:
                object.__setattr__(item, "_parent", weakref.ref(self))  # as Flet does for a memoized part
        self._b = shown
    else:
        _drawn(self)


def _update(self: Component) -> None:
    """The drawings its own state asks for."""
    if self._stale or not self._state.mounted:
        return _redraw(self)  # does nothing
    try:
        _redraw(self)
    except Exception as error:
        _drawing_failed(self, error)  # what is on the screen stays
    else:
        _drawn(self)


def _drawn(component: Component) -> None:
    state = component._state
    if component._b is not None:
        state.last_b = component._b  # for a later drawing that fails; Flet drops it when the part goes
    reached = state.__dict__.pop("reached", None)
    if reached is not None and state.mounted:
        for hook in state.hooks[reached:]:  # effects of the start, which the failed drawing did not get to
            if isinstance(hook, EffectHook) and hook.deps == []:
                component._schedule_effect(hook)


def _drawing_failed(component: Component, error: Exception) -> None:
    state, name = component._state, f"{component.fn.__module__}.{component.fn.__qualname__}".removeprefix("app.ui.")
    if state.last_b is None:
        state.__dict__.setdefault("reached", len(state.hooks))
    if _news(f"{name} {type(error).__name__}"):
        recent.append(f"{name}: {error!r}")
        logger.error("Could not draw %s", name, exc_info=error)
        if state.last_b is not None:
            _tell(tr("A part of the page could not be updated", "界面有一处没能更新", "画面の一部を更新できませんでした"),
                  f"{type(error).__name__}: {error}")


def _note(component: Component, error: Exception) -> ft.Control:
    """In the place of a part that was never drawn."""
    shell, part = mounted_shell(), weakref.ref(component)
    palette = palette_for(shell.page if shell is not None else ft.context.page)

    def again(_e) -> None:
        if part() is not None:
            part()._schedule_update()

    buttons: list[ft.Control] = [
        ft.OutlinedButton(content=tr("Try again", "重试", "再試行"), icon=AppIcon.REFRESH, on_click=again)]
    if shell is not None and (shell.state.can_back or shell.secondary_page()):  # a page's own Back is not there
        buttons.append(ft.TextButton(content=tr("Back", "返回", "戻る"), on_click=lambda _e: shell.back()))
    return ft.Container(padding=Space.LG, alignment=ft.Alignment.CENTER, content=ft.Column(
        tight=True, spacing=Space.SM, horizontal_alignment=ft.CrossAxisAlignment.CENTER, controls=[
            ft.Icon(AppIcon.ERROR, size=Size.ICON_LG, color=palette.danger.fg),
            ft.Text(tr("This part could not be shown", "这一部分没能显示", "この部分を表示できませんでした"),
                    style=text_style(TYPE.body), text_align=ft.TextAlign.CENTER),
            ft.Text("\n".join(reversed(_lines(shell, f"{type(error).__name__}: {error}"))), selectable=True,
                    style=text_style(TYPE.meta, color=palette.on_surface_variant), text_align=ft.TextAlign.CENTER),
            ft.Row(tight=True, wrap=True, spacing=Space.SM, alignment=ft.MainAxisAlignment.CENTER, controls=buttons),
        ]))
