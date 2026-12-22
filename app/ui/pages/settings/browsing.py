"""Site and content filters, Home layout, click actions and playback."""
from __future__ import annotations

import asyncio

import flet as ft

from ....config import app_config
from ....core.home import feed
from ....core.home.cache import DEFAULT_CACHE_MINUTES, HOME_CACHE_MINUTES_KEY, shared_cache
from ....core.playback import video_player
from ....core.rating import RATINGS, rating_label
from ....i18n import tr
from ....presentation.click_actions import ACTIONS as CLICK_ACTIONS
from ....presentation.click_actions import action_label
from ....presentation.home import hanime as hanime_layout
from ....presentation.settings import groups
from ....presentation.settings import values as sv
from ....presentation.settings.texts import stext
from ... import routes
from ...components.site_switcher import site_button
from ...icons import AppIcon
from ...platform.storage import notification_access
from ...services import pickers
from ...services.dialogs import confirm
from ...services.notify import notice
from ...stores.app_state import subscribe, use_shell
from .common import emit_setting, is_compact
from .rows import buttons, card, dropdown, hint, number_field, row, switch_row, text_field, use_refresh


@ft.component
def ContentSourceCard():
    """Which site every list shows (its rating sits beside it in the same card)."""
    shell = use_shell()
    page = shell.page
    return card(page, "", [row(page, stext("site"), site_button(shell, width=200, stay=True), compact=is_compact(shell),
                               help=tr("Each site's account, quality and download folder are on its own page under "
                                       "Sites. Appearance, proxies, the download folder and the NAS are shared.",
                                       "各站点的账号、画质和下载文件夹在下方“站点”中各自的页面里设置；外观、代理、下载目录和 NAS 为通用设置。",
                                       "各サイトのアカウント・画質・保存フォルダーは「サイト」の各ページにあります。外観・プロキシ・保存先・NAS は共通です。"))])


@ft.component
def SiteCard():
    shell = use_shell()
    page = shell.page
    return card(page, stext("site"), [
        row(page, stext("site"), site_button(shell, width=200, stay=True), compact=is_compact(shell)),
    ])


@ft.component
def RatingCard():
    shell = use_shell()
    page = shell.page
    texts = groups.about_texts()
    if shell.state.hanime:
        return card(page, texts["rating_title"], [hint(page, "Hanime1 · 18+")])
    options = [(value, rating_label(value)) for value in RATINGS]
    return card(page, texts["rating_title"], [
        row(page, texts["rating_title"], dropdown(shell.state.rating, options, shell.set_rating, width=200),
            help=texts["rating_help"], compact=is_compact(shell)),
    ])


@ft.component
def HomeLayoutCard():
    shell = use_shell()
    page = shell.page
    storage = hanime_layout if shell.state.hanime else feed
    shown = [spec.display_title() for spec in storage.load_specs() if spec.enabled]

    async def reset() -> None:
        if await confirm(page, stext("reset_home"), stext("replace_your_home_rows_with_the"), confirm_label=stext("reset_to_default")):
            storage.save_specs(storage.default_specs())
            emit_setting("home_layout_changed")

    return card(page, stext("home_rows"), [
        hint(page, stext("showing") + (" · ".join(shown) if shown else stext("nothing"))),
        buttons(
            ft.FilledButton(content=stext("customize_rows"), icon=AppIcon.EDIT,
                            on_click=lambda _e: shell.open(routes.route(routes.SETTINGS, "home", "rows"))),
            ft.OutlinedButton(content=stext("reset_to_default"), on_click=lambda _e: page.run_task(reset)),
        ),
    ], description=hanime_layout.customize_hint() if shell.state.hanime else stext("rows_can_be_the_newest_uploads"))


@ft.component
def HomeCacheCard():
    shell = use_shell()
    page = shell.page
    tick, refresh = use_refresh()
    minutes = sv.ui_int(HOME_CACHE_MINUTES_KEY, DEFAULT_CACHE_MINUTES, 0, 24 * 60)

    def set_minutes(text: str) -> None:
        app_config.set_ui_value(HOME_CACHE_MINUTES_KEY, sv.parse_int(text, current=minutes, low=0, high=24 * 60))
        refresh()

    async def clear() -> None:
        removed = await asyncio.to_thread(shared_cache().clear)
        emit_setting("home_layout_changed")  # rows reload from the site
        notice(page, "success", stext("home_cache_cleared"), sv.home_cache_cleared_text(removed))

    return card(page, stext("home_cache"), [
        row(page, stext("re_check_a_row_after_minutes"), number_field(minutes, set_minutes, key=f"minutes:{tick}"),
            compact=is_compact(shell)),
        buttons(ft.OutlinedButton(content=stext("clear_home_cache"), icon=AppIcon.DELETE, on_click=lambda _e: page.run_task(clear))),
    ], description=stext("rows_are_kept_on_disk_and"))


@ft.component
def CardClicksCard():
    shell = use_shell()
    page = shell.page
    _tick, refresh = use_refresh()
    options = [(action, action_label(action)) for action in CLICK_ACTIONS]

    def put(name: str, value: str) -> None:
        setattr(app_config, name, value)
        refresh()

    rows = [row(page, stext("click"), dropdown(app_config.media_click_action, options, lambda v: put("media_click_action", v)),
                compact=is_compact(shell))]
    if app_config.hanime1_enabled:
        rows.append(row(page, stext("hanime1_click"), dropdown(app_config.hanime1_media_click_action, options,
                                                               lambda v: put("hanime1_media_click_action", v)),
                        compact=is_compact(shell)))
    return card(page, stext("clicking_results"), [
        *rows,
        row(page, stext("double_click"), dropdown(app_config.media_double_click_action, options,
                                                  lambda v: put("media_double_click_action", v)), compact=is_compact(shell)),
    ], description=stext("for_the_search_page_subscriptions_and"))


def _resume_rows(shell):
    page, progress = shell.page, shell.progress
    info = (tr("Show progress on covers and save it on this device.", "在封面显示进度，并保存在本机。",
               "再生位置を端末に保存し、サムネイルに表示します。") if progress.persistent else
            tr("Progress on covers lasts only for this session.", "封面进度只在本次会话中保留。",
               "再生位置は今回のセッションのみ保持し、サムネイルに表示します。"))
    rows = [switch_row(page, stext("resume_where_playback_stopped"), progress.enabled, progress.set_enabled, help=info)]

    async def clear():
        if not await confirm(page, tr("Clear playback progress?", "清空播放进度？", "再生位置を消去しますか？"),
                             tr("Remove saved positions for all sites. Your saves, downloads and watched marks stay.",
                                "将清空所有站点的续播位置。收藏、下载和已看标记会保留。",
                                "すべてのサイトの再生位置を消去します。保存リスト、ダウンロード、視聴済みの印は残ります。"),
                             confirm_label=tr("Clear", "清空", "消去")):
            return
        if progress.clear():
            notice(page, "success", tr("Playback progress cleared", "已清空播放进度", "再生位置を消去しました"))
        else:
            notice(page, "warning", tr("Could not clear playback progress.", "未能清空播放进度。", "再生位置を消去できませんでした。"))

    if count := progress.count:
        text = tr(f"Clear playback progress ({count})", f"清空播放进度（{count}）", f"再生位置を消去（{count}）")
        rows.append(buttons(ft.OutlinedButton(content=text, icon=AppIcon.DELETE, on_click=lambda _e: page.run_task(clear))))
    return rows


@ft.component
def PlaybackCard():
    shell = use_shell()
    page = shell.page
    tick, refresh = use_refresh()
    subscribe(shell.progress.state)

    async def read_positions():
        await shell.progress.prepare(include_hidden=True)

    ft.use_effect(read_positions, [])

    def put(name: str, value) -> None:
        setattr(app_config, name, value)
        refresh()

    async def browse() -> None:
        path = await pickers.pick_file(stext("choose_a_player"))
        if path:
            put("preview_player_command", sv.player_command_for(path))

    mode = app_config.preview_player_mode
    rows: list[ft.Control | None] = [
        row(page, stext("player_for_downloaded_videos"), dropdown(
            mode, [(k, t) for k, t in sv.player_modes() if shell.caps.player_command or k != video_player.MODE_CUSTOM],
            lambda v: put("preview_player_mode", v)), compact=is_compact(shell)),
    ] if shell.caps.external_player else []  # phones always use the built-in player
    if mode == video_player.MODE_CUSTOM and shell.caps.player_command:
        rows += [
            ft.Row(controls=[
                text_field(app_config.preview_player_command, lambda t: put("preview_player_command", t.strip()),
                           hint_text='"mpv" --fs "{file}"', key=f"cmd:{tick}"),
                ft.OutlinedButton(content=stext("browse"), icon=AppIcon.FOLDER, on_click=lambda _e: page.run_task(browse)),
            ]),
            hint(page, stext("file_is_replaced_by_the_video")),
        ]
    rows += [
        *_resume_rows(shell),
        switch_row(page, stext("mini_player_on_leaving"), app_config.playback_mini_player_enabled,
                   lambda v: put("playback_mini_player_enabled", v), help=stext("mini_player_on_leaving_help")),
    ]

    async def background(value: bool) -> None:
        put("playback_background_enabled", value)
        if value and shell.caps.picture_in_picture:
            await notification_access()  # the pause / stop notification (Android 13+ asks)

    rows.append(switch_row(
        page, stext("keep_playing_in_the_background"), app_config.playback_background_enabled,
        lambda v: page.run_task(background, v),
        help=stext("keep_playing_in_the_background_help" if shell.caps.picture_in_picture
                   else "keep_playing_in_the_background_desktop_help")))

    async def listen(value: bool) -> None:
        put("playback_listen_mode", value)
        if value and shell.caps.picture_in_picture:
            await notification_access()

    rows.append(switch_row(page, stext("listen_mode"), app_config.playback_listen_mode,
                           lambda v: page.run_task(listen, v), help=stext("listen_mode_help")))
    if shell.caps.picture_in_picture:
        rows += [
            switch_row(page, stext("picture_in_picture_on_leaving"), app_config.playback_auto_pip_enabled,
                       lambda v: put("playback_auto_pip_enabled", v), help=stext("picture_in_picture_on_leaving_help")),
        ]
    return card(page, stext("video_playback"), rows, description=stext("when_a_video_is_played_in"))
