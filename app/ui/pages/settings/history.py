"""Settings → History and privacy: the local play history and privacy mode."""
from __future__ import annotations

import flet as ft

from ....config import app_config
from ....core import asmr, dlsite, providers
from ....i18n import tr
from ... import routes
from ...icons import AppIcon
from ...platform import privacy
from ...services.dialogs import confirm
from ...services.notify import notice
from ...stores.app_state import use_shell
from ...stores.play_history import IWARA, off_sites, set_site_recorded, site_label
from ...tokens import Space
from .rows import card, hint, switch_row, use_refresh


def history_sites() -> list[str]:
    """The sites to choose between: Iwara (its links always play), those in use, and any switched off here before."""
    off = off_sites()
    found = [IWARA, *(site.provider for site in providers.listed())]
    found += [site.provider for site in providers.offered() if site.provider in off]
    return list(dict.fromkeys(found))


@ft.component
def PlayHistoryCard():
    shell = use_shell()
    page = shell.page
    _tick, refresh = use_refresh()
    on = bool(app_config.play_history_enabled)

    def changed() -> None:
        shell.play_history.state.revision += 1  # the history page and the "Continue" rows follow
        shell.dlsite_home.sync_layout()  # its row of works not played yet comes and goes with the history
        refresh()

    def put(name: str, value) -> None:
        setattr(app_config, name, value)
        changed()

    def toggle_site(site: str) -> None:
        set_site_recorded(site, site in off_sites())
        changed()

    async def clear() -> None:
        if not await confirm(page, tr("Clear the play history", "清空播放历史", "再生履歴を消去"),
                             tr("Remove everything from this device's play history? Resume points of single videos stay.",
                                "删除本机的全部播放历史？单个视频的续播位置不受影响。",
                                "この端末の再生履歴をすべて消去しますか？各動画の再開位置は残ります。"),
                             confirm_label=tr("Clear", "清空", "消去"), danger=True):
            return
        removed = await shell.play_history.clear()
        notice(page, "success", tr(f"Removed {removed}", f"已删除 {removed} 条", f"{removed} 件消去しました"))

    chips = [ft.Chip(label=site_label(site), selected=site not in off_sites(), disabled=not on,
                     on_select=lambda _e, site=site: toggle_site(site)) for site in history_sites()]
    return card(page, tr("Play history", "播放历史", "再生履歴"), [
        switch_row(page, tr("Keep a play history", "记录播放历史", "再生履歴を記録"), on,
                   lambda value: put("play_history_enabled", value),
                   help=tr("What you play, where it stopped and which track of a work: kept on this device only (and in "
                           "its backups), never sent anywhere.",
                           "播放过什么、停在哪里、作品听到第几轨：只保存在本机（及其备份）中，不会上传。",
                           "再生したもの・止めた位置・作品のトラック：この端末（とそのバックアップ）だけに保存し、送信しません。")),
        switch_row(page, tr("“Continue” row on Home", "首页显示“继续观看”", "ホームに「続きから」を表示"),
                   bool(app_config.play_history_continue_row), lambda value: put("play_history_continue_row", value),
                   disabled=not on,
                   help=tr("What you left part-way on the site you browse, at the top of its Home. Jellyfin and Emby "
                           "use the server's own “Continue watching”.",
                           "当前站点没看完 / 没听完的内容排在首页最上方。Jellyfin 和 Emby 使用服务器自己的“继续观看”。",
                           "表示中のサイトで途中のものをホームの先頭に。Jellyfin と Emby はサーバーの「続きを見る」を使います。")),
        *([switch_row(page, tr("Put the last audio work back at start-up", "启动时恢复上次的音声队列",
                               "起動時に前回の音声作品を戻す"),
                      bool(app_config.audio_restore_queue), lambda value: put("audio_restore_queue", value),
                      disabled=not on,
                      help=tr("An audio work (ASMR.one, DLsite Play) left part-way in the last two weeks waits in the "
                              "player bar, paused at its track; nothing plays until you press play.",
                              "两周内没听完的音声作品（ASMR.one、DLsite Play）会停在播放条上，位于上次那一轨，暂停状态；按播放才会出声。",
                              "2 週間以内に途中だった音声作品（ASMR.one・DLsite Play）が、そのトラックで一時停止したまま"
                              "プレーヤーバーに戻ります。"))]
          if asmr.enabled() or dlsite.enabled() else []),
        ft.Column(spacing=Space.XS, controls=[
            hint(page, tr("Record these sites", "记录这些站点", "記録するサイト")),
            ft.Row(wrap=True, spacing=Space.SM, run_spacing=Space.SM, controls=chips),
        ]),
        ft.Row(wrap=True, spacing=Space.SM, controls=[
            ft.OutlinedButton(content=tr("Open the play history", "打开播放历史", "再生履歴を開く"), icon=AppIcon.HISTORY,
                              on_click=lambda _e: shell.open(routes.route(routes.LIBRARY, "played"))),
            ft.TextButton(content=tr("Clear all", "全部清空", "すべて消去"), icon=AppIcon.DELETE,
                          on_click=lambda _e: page.run_task(clear)),
        ]),
    ])


@ft.component
def PrivacyCard():
    shell = use_shell()
    page = shell.page
    _tick, refresh = use_refresh()

    async def change(value: bool) -> None:
        await privacy.set_enabled(value)
        refresh()

    help_text = tr(
        "The notification, the lock screen and the system's media controls show only “IwaraTool”, with no title, work "
        "or cover. On Android the app leaves no preview in recent apps (before Android 13 this also blocks "
        "screenshots). Switch it off to see the cover, title and subtitle line of what plays there. On a computer, "
        "what is already playing changes with the next one.",
        "通知栏、锁屏和系统媒体控件只显示“IwaraTool”，不显示标题、作品名和封面。安卓上最近任务不显示应用预览"
        "（Android 13 以下会同时禁止截屏）。关闭后，这些地方会显示正在播放的封面、标题和当前字幕。"
        "电脑上，正在播放的内容从下一个开始生效。",
        "通知・ロック画面・システムのメディア操作には「IwaraTool」だけを表示し、タイトル・作品名・カバーを出しません。"
        "Android では最近のアプリにプレビューを残しません（Android 13 未満ではスクリーンショットも不可）。"
        "オフにすると、再生中のカバー・タイトル・字幕がそこに表示されます。パソコンでは再生中のものは次から反映されます。")
    return card(page, tr("Privacy mode", "隐私模式", "プライバシーモード"), [
        switch_row(page, tr("Hide what plays from the system", "对系统隐藏正在播放的内容", "再生中の内容をシステムに見せない"),
                   privacy.enabled(), lambda value: page.run_task(change, value), help=help_text),
    ])
