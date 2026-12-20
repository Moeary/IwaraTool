"""What every Jellyfin / Emby page shares: opening an item, its card menu, the sign-in prompt and
a paged grid with its loading, empty and error states."""
from __future__ import annotations

import flet as ft

from ...core import mediaserver
from ...core.mediaserver import client
from ...i18n import tr
from ...presentation.media import video_actions as va
from ...presentation.media.cards import CardView
from .. import routes
from ..icons import AppIcon, NavIcon
from ..services.notify import notice
from ..stores.app_state import subscribe, use_shell
from ..stores.media_browse import ItemList
from ..theme import palette_for, text_style
from ..tokens import TYPE, Size, Space
from .media_server_account import open_login, setup_text, sign_in_label
from .video_grid import VideoGrid

SCOPE = "mediaserver"
MARK_PLAYED, HIDE_RESUME = "mark_played", "hide_resume"


def open_item(shell, key: str) -> None:
    if key:
        shell.open(routes.route(routes.DETAIL, "video", key))


def open_card(shell, card: CardView) -> None:
    open_item(shell, card.cover_key)


def play_item(shell, key: str) -> None:
    """Open a playable item and start it; anything else just opens."""
    if key:
        shell.open(routes.route(routes.DETAIL, "video", key, "play"))


class MediaMenu:
    """A card's menu: open it, open it in the server's web client, copy that link."""

    def __init__(self, shell, scope: str = SCOPE, *, resume: bool = False, on_change=None):
        self.shell = shell
        self.scope = scope  # "search" makes the cards follow Settings' click and double-click actions
        self.resume = resume  # the cards of "Continue watching": they can leave it
        self.on_change = on_change  # after a mark changed on the server (the row reads itself again)

    def _link(self, key: str) -> str:
        kind = mediaserver.kind_of(key)
        signed = client.account(kind) if kind else None
        return mediaserver.watch_url(key, signed.server_id if signed else "")

    async def actions(self, card: CardView, *, touch: bool = False) -> list[va.VideoAction]:
        key = card.cover_key
        found = [va.VideoAction(va.DETAIL, tr("Open", "打开", "開く"), va.GROUP_DETAIL)]
        if card.duration:  # what plays shows its length
            found.append(va.VideoAction(va.PLAY, tr("Play", "播放", "再生"), va.GROUP_PLAY))
            found.append(va.VideoAction(MARK_PLAYED, tr("Mark watched", "标为已看", "視聴済みにする"), va.GROUP_PLAY))
            if self.resume:
                found.append(va.VideoAction(HIDE_RESUME, tr("Remove from Continue watching", "从继续观看中移除",
                                                            "「続きを見る」から外す"), va.GROUP_PLAY))
        link = self._link(key)
        if link:
            found += [va.VideoAction(va.OPEN_BROWSER, tr("Open in the web client", "在网页端打开", "Web クライアントで開く"),
                                     va.GROUP_LINK, link),
                      va.VideoAction(va.COPY_LINK, tr("Copy link", "复制链接", "リンクをコピー"), va.GROUP_LINK, link)]
        return found

    async def run(self, card: CardView, action: va.VideoAction) -> None:
        if action.id == va.DETAIL:
            open_card(self.shell, card)
        elif action.id == va.PLAY:
            play_item(self.shell, card.cover_key)
        elif action.id in (MARK_PLAYED, HIDE_RESUME):
            await self._change(card.cover_key, action.id)
        elif action.id == va.OPEN_BROWSER and action.value:
            await ft.UrlLauncher().launch_url(action.value)
        elif action.id == va.COPY_LINK and action.value:
            await ft.Clipboard().set(action.value)
            notice(self.shell.page, "success", tr("Link copied", "链接已复制", "リンクをコピーしました"))

    async def _change(self, key: str, what: str) -> None:
        from ...core.mediaserver import playback

        kind = mediaserver.kind_of(key)
        session = self.shell.media_accounts.get(kind) if kind else None
        if session is None:
            return
        try:
            if what == MARK_PLAYED:
                await session.call(playback.set_played, key, True)
            else:
                await session.call(playback.hide_from_resume, key)
        except Exception as exc:
            notice(self.shell.page, "error", tr("The server did not take the change", "服务器未接受此更改",
                                                "サーバーが変更を受け付けませんでした"), str(exc))
            return
        if self.on_change is not None:
            self.on_change()

    async def play(self, card: CardView) -> None:
        if card.duration:
            play_item(self.shell, card.cover_key)
        else:
            open_card(self.shell, card)

    async def choose_player(self, card: CardView) -> bool:
        return False


def card_menu(shell, scope: str = SCOPE, *, resume: bool = False, on_change=None) -> MediaMenu:
    return MediaMenu(shell, scope, resume=resume, on_change=on_change)


@ft.component
def SignInPrompt(kind: str):
    """The whole page, while the server has no account signed in."""
    shell = use_shell()
    session = shell.media_accounts[kind]
    subscribe(session.state)
    palette = palette_for(shell.page)
    state = session.state
    controls: list[ft.Control] = [ft.Icon(AppIcon.LOGIN, size=Size.ICON_LG * 1.5, color=palette.primary)]
    if not session.allowed:
        controls += [
            ft.Text(setup_text(kind), style=text_style(TYPE.body), text_align=ft.TextAlign.CENTER),
            ft.OutlinedButton(content=tr("Open Settings", "打开设置", "設定を開く"), icon=NavIcon.SETTINGS.rest,
                              on_click=lambda _e: shell.open(routes.route(routes.SETTINGS, kind))),
        ]
    elif state.busy:
        controls += [ft.ProgressRing(),
                     ft.Text(tr("Signing in…", "正在登录…", "ログイン中…"), style=text_style(TYPE.body))]
    else:
        controls += [
            ft.Text(mediaserver.server(kind), style=text_style(TYPE.meta, color=palette.on_surface_variant)),
            ft.Text(tr(f"Sign in to browse your {mediaserver.label(kind)} libraries.",
                       f"登录后即可浏览 {mediaserver.label(kind)} 媒体库。",
                       f"ログインすると {mediaserver.label(kind)} のライブラリを閲覧できます。"),
                    style=text_style(TYPE.body), text_align=ft.TextAlign.CENTER),
        ]
        if state.error:
            controls.append(ft.Text(state.error, style=text_style(TYPE.meta, color=palette.danger.fg),
                                    text_align=ft.TextAlign.CENTER))
        buttons = [ft.FilledButton(content=sign_in_label(kind), icon=AppIcon.LOGIN,
                                   on_click=lambda _e: open_login(shell, kind))]
        if state.error:
            buttons.append(ft.OutlinedButton(content=tr("Try again", "重试", "再試行"), icon=AppIcon.REFRESH,
                                             on_click=lambda _e: shell.page.run_task(session.retry)))
        controls.append(ft.Row(tight=True, wrap=True, spacing=Space.SM, alignment=ft.MainAxisAlignment.CENTER,
                               controls=buttons))
    return ft.Container(expand=True, alignment=ft.Alignment.CENTER, padding=Space.XL, content=ft.Column(
        tight=True, spacing=Space.MD, horizontal_alignment=ft.CrossAxisAlignment.CENTER, controls=controls))


def _message(shell, text: str, *, retry=None, loading: bool = False) -> ft.Control:
    palette = palette_for(shell.page)
    controls: list[ft.Control] = []
    if loading:
        controls.append(ft.ProgressRing(width=Size.ICON_LG, height=Size.ICON_LG))
    if text:
        controls.append(ft.Text(text, style=text_style(TYPE.body, color=palette.on_surface_variant),
                                text_align=ft.TextAlign.CENTER))
    if retry is not None:
        controls.append(ft.OutlinedButton(content=tr("Try again", "重试", "再試行"), icon=AppIcon.REFRESH,
                                          on_click=lambda _e: shell.page.run_task(retry)))
    return ft.Container(expand=True, alignment=ft.Alignment.CENTER, padding=Space.XL, content=ft.Column(
        tight=True, spacing=Space.MD, horizontal_alignment=ft.CrossAxisAlignment.CENTER, controls=controls))


@ft.component
def ItemGrid(items: ItemList, *, empty: str = "", scroll_key: str | None = None, on_scroll=None):
    """The list's cards in the shared cover grid; the next page loads near the end."""
    shell = use_shell()
    state = items.state
    subscribe(state)
    if state.loading:
        return _message(shell, tr("Loading…", "加载中…", "読み込み中…"), loading=True)
    if state.error and not state.cards:
        return _message(shell, state.error, retry=items.retry)
    if not state.cards:
        return _message(shell, empty or tr("Nothing here.", "这里什么都没有。", "何もありません。")) if state.loaded else \
            ft.Container(expand=True)
    grid = VideoGrid(state.cards, on_open=lambda card: open_card(shell, card),
                     on_end_reached=lambda: shell.page.run_task(items.load_more), menu=card_menu(shell),
                     scroll_key=scroll_key, on_scroll=on_scroll)
    footer: list[ft.Control] = []
    if state.more:
        footer.append(ft.ProgressBar())
    elif state.error:
        palette = palette_for(shell.page)
        footer.append(ft.Row(spacing=Space.SM, controls=[
            ft.Text(state.error, style=text_style(TYPE.meta, color=palette.danger.fg), expand=True, max_lines=2),
            ft.TextButton(content=tr("Try again", "重试", "再試行"), on_click=lambda _e: shell.page.run_task(items.retry)),
        ]))
    return ft.Column(expand=True, spacing=Space.SM, controls=[grid, *footer]) if footer else grid
