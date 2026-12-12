"""Author status: subscribed in this app? followed on Iwara?

Two buttons that show the state and change it, shared by the author page and
the post detail page: "Subscribe" (in this app; once subscribed, a menu opens
or removes the subscription) and "Follow" (on Iwara, signed in).  Texts and the
profile parsing come from ``presentation.author.status``.
"""
from __future__ import annotations

import asyncio

import flet as ft

from ...core.home.loading import call_with_client
from ...presentation.author import status as author_text
from .. import routes
from ..icons import AppIcon, StateIcon
from ..services.dialogs import confirm
from ..services.notify import notice
from ..stores.app_state import subscribe, use_shell
from ..theme import palette_for, text_style
from ..tokens import TYPE, Radius, Size, Space


def _tonal_face(page: ft.Page, icon, text: str, *, icon_only: bool) -> ft.Control:
    """A filled-tonal button look for the popup menu's anchor (a menu cannot wrap a real button)."""
    palette = palette_for(page)
    return ft.Container(
        height=Size.TOUCH_TARGET - 8, border_radius=Radius.FULL, bgcolor=palette.primary_container,
        padding=ft.Padding.symmetric(horizontal=Space.SM if icon_only else Space.LG),
        alignment=ft.Alignment.CENTER,
        content=ft.Row(tight=True, spacing=Space.SM, controls=[
            ft.Icon(icon, size=Size.ICON_SM + 2, color=palette.on_primary_container),
            *([] if icon_only else [ft.Text(text, style=text_style(TYPE.label, color=palette.on_primary_container))]),
        ]),
    )


class AuthorStatusModel:
    """One author's two states and their actions (``use_author_status``), drawn by ``author_status_buttons``."""

    def __init__(self, shell, username: str, status: dict, add, remove, follow):
        self.shell, self.username, self.status = shell, username, status
        self.add_subscription, self.remove_subscription, self.toggle_follow = add, remove, follow


def use_author_status(username: str, name: str = "", user_id: str = "", avatar: str = "") -> AuthorStatusModel:
    """The state behind the buttons: one per author view, shared by every place that draws them."""
    shell = use_shell()
    page = shell.page
    manager = shell.home.manager
    username = author_text.clean_username(username)
    status, set_status = ft.use_state(lambda: {
        "source": None, "web": author_text.WEB_LOADING, "following": False, "user_id": user_id, "busy": False, "error": "",
    })
    logged_in = shell.state.logged_in
    subscribe(shell.subscriptions.state)
    revision = shell.subscriptions.state.revision  # subscribed or removed elsewhere

    async def load() -> None:
        source = None
        try:
            source = await asyncio.to_thread(manager.find_author_subscription, username) if username else None
        except Exception:
            source = None
        if not username or not logged_in:
            set_status({**status, "source": source, "web": author_text.WEB_SIGNED_OUT, "following": False})
            return
        set_status({**status, "source": source, "web": author_text.WEB_LOADING})
        result, error = await asyncio.to_thread(call_with_client, manager, lambda client: client.get_user_profile(username))
        user, problem = author_text.profile_follow(result, error)
        if user is None:
            set_status({**status, "source": source, "web": author_text.WEB_ERROR, "error": problem})
            return
        set_status({**status, "source": source, "web": author_text.WEB_READY, "following": bool(user.get("following")),
                    "user_id": str(user.get("id") or user_id), "error": ""})

    ft.use_effect(load, [username, logged_in, revision])

    async def add_subscription() -> None:
        try:
            await asyncio.to_thread(lambda: manager.add_author_subscription(
                username, title=name or username, remote_id=status["user_id"], avatar_url=avatar))
        except Exception as exc:
            notice(page, "error", author_text.subscribe_failed_title(), str(exc))
            return
        notice(page, "success", *author_text.subscribed_notice(username))
        await load()
        page.run_task(shell.subscriptions.load)

    async def remove_subscription() -> None:
        source = status["source"]
        if source is None:
            return
        title, message = author_text.unsubscribe_confirmation(username)
        if not await confirm(page, title, message, confirm_label=author_text.subscribe_button_text(True), danger=True):
            return
        try:
            await asyncio.to_thread(manager.remove_subscription_source, int(source.get("id", 0) or 0))
        except Exception as exc:
            notice(page, "error", author_text.remove_failed_title(), str(exc))
            return
        await load()
        page.run_task(shell.subscriptions.load)

    async def toggle_follow() -> None:
        target = status["user_id"]
        if not target or status["web"] != author_text.WEB_READY:
            return
        wanted = not status["following"]
        set_status({**status, "busy": True})
        result, error = await asyncio.to_thread(call_with_client, manager, lambda client: client.set_following(target, wanted))
        ok, message = result if isinstance(result, tuple) and len(result) == 2 else (False, error)
        if ok:
            notice(page, "success", author_text.follow_done_title(wanted), f"@{username}")
            set_status({**status, "busy": False, "following": wanted})
        else:
            notice(page, "error", author_text.follow_failed_title(), str(message or error))
            set_status({**status, "busy": False})

    return AuthorStatusModel(shell, username, status, add_subscription, remove_subscription, toggle_follow)


def author_status_buttons(model: AuthorStatusModel, *, show_open: bool = True, icon_only: bool = False) -> ft.Control:
    shell, page, status, username = model.shell, model.shell.page, model.status, model.username
    add_subscription, remove_subscription, toggle_follow = (model.add_subscription, model.remove_subscription,
                                                            model.toggle_follow)
    source = status["source"]
    following = bool(status["following"])
    usable = status["web"] == author_text.WEB_READY and bool(status["user_id"])
    sub_text = author_text.subscribe_short_text(source)
    follow_text = author_text.follow_short_text(following)
    follow_tip = author_text.follow_tooltip(status["web"], following, status["error"])

    if source is not None:
        items = []
        if show_open:
            source_id = int(source.get("id", 0) or 0)
            items.append(ft.PopupMenuItem(content=author_text.open_subscription_text(), icon=AppIcon.OPEN_IN_NEW,
                                          on_click=lambda _e: shell.open(routes.route(routes.SUBSCRIPTIONS, source_id))))
        items.append(ft.PopupMenuItem(content=author_text.subscribe_button_text(True), icon=AppIcon.REMOVE,
                                      on_click=lambda _e: page.run_task(remove_subscription)))
        sub_button: ft.Control = ft.PopupMenuButton(
            content=_tonal_face(page, StateIcon.SUBSCRIBE.active, sub_text, icon_only=icon_only),
            tooltip=author_text.subscribe_tooltip(True), items=items)
    elif icon_only:
        sub_button = ft.IconButton(icon=StateIcon.SUBSCRIBE.rest, tooltip=author_text.subscribe_tooltip(False),
                                   disabled=not username, on_click=lambda _e: page.run_task(add_subscription))
    else:
        sub_button = ft.OutlinedButton(content=sub_text, icon=StateIcon.SUBSCRIBE.rest, disabled=not username,
                                       tooltip=author_text.subscribe_tooltip(False),
                                       on_click=lambda _e: page.run_task(add_subscription))

    if not shell.state.logged_in:
        return sub_button

    follow_icon = StateIcon.FOLLOW.active if following else StateIcon.FOLLOW.rest
    follow_disabled = not usable or status["busy"]
    if icon_only:
        follow_button: ft.Control = ft.IconButton(
            icon=follow_icon, tooltip=follow_tip, disabled=follow_disabled, selected=following,
            style=ft.ButtonStyle(bgcolor=palette_for(page).primary_container) if following else None,
            on_click=lambda _e: page.run_task(toggle_follow))
    elif following:
        follow_button = ft.FilledTonalButton(content=follow_text, icon=follow_icon, tooltip=follow_tip,
                                             disabled=follow_disabled, on_click=lambda _e: page.run_task(toggle_follow))
    else:
        follow_button = ft.OutlinedButton(content=follow_text, icon=follow_icon, tooltip=follow_tip,
                                          disabled=follow_disabled, on_click=lambda _e: page.run_task(toggle_follow))
    return ft.Row(tight=True, spacing=Space.XS if icon_only else Space.SM,
                  vertical_alignment=ft.CrossAxisAlignment.CENTER, controls=[sub_button, follow_button])


@ft.component
def AuthorStatus(username: str, name: str = "", user_id: str = "", avatar: str = "", *, show_open: bool = True,
                 icon_only: bool = False):
    return author_status_buttons(use_author_status(username, name, user_id, avatar), show_open=show_open,
                                 icon_only=icon_only)
