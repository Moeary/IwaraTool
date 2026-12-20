"""Settings → Jellyfin / Emby → Playback: skipping intros, the next episode, subtitles kept per series.

One set of choices for both servers (the card shows on each one's page).
"""
from __future__ import annotations

import flet as ft

from ....config import app_config
from ....i18n import tr
from ...components import player_extras as extras
from ...stores.app_state import use_shell
from .common import is_compact
from .rows import card, dropdown, row, switch_row, use_refresh


@ft.component
def MediaPlaybackCard():
    shell = use_shell()
    page = shell.page
    _tick, refresh = use_refresh()
    compact = is_compact(shell)

    def put(name: str, value) -> None:
        setattr(app_config, name, value)
        refresh()

    skip_choices = [
        (extras.SKIP_BUTTON, tr("Show a skip button", "显示跳过按钮", "スキップボタンを表示")),
        (extras.SKIP_AUTO, tr("Skip on its own", "自动跳过", "自動でスキップ")),
        (extras.SKIP_OFF, tr("Leave them", "不处理", "何もしない")),
    ]
    countdown_choices = [("0", tr("Wait for a tap", "不自动播放，等我点", "タップを待つ")),
                         *((str(n), tr(f"After {n} s", f"{n} 秒后", f"{n} 秒後")) for n in (5, 10, 15, 30))]
    still_choices = [("0", tr("Never ask", "从不询问", "確認しない")),
                     *((str(n), tr(f"After {n} episodes", f"连续 {n} 集后", f"{n} 話連続のあと")) for n in (2, 3, 5))]
    return card(page, tr("Playback", "播放", "再生"), [
        row(page, tr("Intros, recaps and credits", "片头、前情提要与片尾", "イントロ・あらすじ・エンディング"),
            dropdown(extras.skip_mode(), skip_choices, lambda v: put("media_skip_segments", v), width=200),
            help=tr("From the server's media segments (Jellyfin 10.10+, the Intro Skipper plugin), Emby's intro "
                    "detection, or chapters named OP / ED / Intro / Credits.",
                    "来自服务器的媒体分段（Jellyfin 10.10+ 或 Intro Skipper 插件）、Emby 的片头检测，"
                    "或名为 OP / ED / 片头 / 片尾 的章节。",
                    "サーバーのメディアセグメント（Jellyfin 10.10+、Intro Skipper プラグイン）、Emby のイントロ検出、"
                    "または OP / ED などの名前のチャプターから。"), compact=compact),
        row(page, tr("Next episode", "自动播放下一集", "次のエピソード"),
            dropdown(str(extras.countdown_seconds()), countdown_choices,
                     lambda v: put("media_next_countdown", int(v or 0)), width=200),
            help=tr("At the end of an episode, a card shows the next one.", "一集结束时显示下一集卡片。",
                    "エピソードの終わりに次のエピソードを表示します。"), compact=compact),
        row(page, tr("“Still watching?”", "“还在看吗？”", "「まだ見ていますか？」"),
            dropdown(str(extras.still_watching_after()), still_choices,
                     lambda v: put("media_still_watching", int(v or 0)), width=200),
            help=tr("Stops playing on its own after that many episodes in a row without a tap, so a series does not "
                    "run all night.",
                    "连续自动播放这么多集且没有操作后，先停下来问一句，免得睡着后一直播下去。",
                    "操作のないまま続けて再生したあと、一度止めて確認します。"), compact=compact),
        switch_row(page, tr("Keep a series' subtitles", "按剧记住字幕", "シリーズごとに字幕を記憶"),
                   bool(app_config.media_subtitle_memory), lambda v: put("media_subtitle_memory", v),
                   help=tr("The subtitle chosen (or turned off) on one episode is chosen again on the next ones.",
                           "在某一集选择（或关闭）的字幕，之后各集会自动沿用。",
                           "あるエピソードで選んだ（またはオフにした）字幕を次のエピソードでも使います。")),
    ])
