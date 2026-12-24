"""Shared settings controls and configuration signals."""
from __future__ import annotations

import os
from pathlib import Path

import flet as ft

from ....config import app_config
from ....core import hanime1, providers
from ....i18n import tr
from ....presentation.home import layout as rows_rules
from ....presentation.media.detail_info import subtitle_names
from ....presentation.settings.texts import stext
from ... import layout
from .rows import dropdown, row


def is_compact(shell) -> bool:
    return shell.state.layout.width_class == layout.WIDTH_COMPACT


def rows_title(shell, name: str) -> str:
    """The row editors' title: they open from Settings for any site, so it says which one."""
    if not providers.multiple_providers():
        return rows_rules.customize_title()
    if is_compact(shell):
        return tr(f"{name} Home", f"{name} 首页", f"{name} ホーム")
    return f"{name} · {rows_rules.customize_title()}"


def use_kept_sign_in(shell, session) -> None:
    """A site's page shows who is signed in there, whether the site was opened in this window yet or not."""
    ft.use_effect(lambda: shell.page.run_task(session.restore) if session.allowed else None, [session.allowed])


def kept_text(name: str) -> str:
    return tr(f"The sign-in is saved; {name} takes it up when you open it.", f"登录已保存，打开 {name} 时自动登录。",
              f"ログインを保存済みです。{name} を開くと自動でログインします。")


def emit_setting(name: str, *args) -> None:
    from ....signal_bus import signal_bus

    getattr(signal_bus, name).emit(*args)


async def open_folder(path: str) -> None:
    if path and os.path.isdir(path):
        await ft.UrlLauncher().launch_url(Path(path).resolve().as_uri())


def hanime_subtitles(shell, *, refresh) -> ft.Control:
    choices = [("", tr("As the interface language", "跟随界面语言", "表示言語に合わせる")), *subtitle_names().items()]
    chosen = str(app_config.hanime1_subtitles or "")
    return row(shell.page, tr("Chinese subtitles", "中文字幕", "中国語字幕"),
               dropdown(chosen if chosen in hanime1.SUBTITLES else "", choices,
                        lambda v: (setattr(app_config, "hanime1_subtitles", v), refresh()), width=200),
               help=tr("Some films have a file for either. Simplified with the interface in Chinese, traditional otherwise.",
                       "部分影片的两种字幕各有一份文件。界面为中文时取简体，否则取繁体。",
                       "動画によっては字幕ごとにファイルがあります。表示言語が中国語なら簡体字、それ以外は繁体字です。"),
               compact=is_compact(shell))


def hanime_quality(shell, *, streaming: bool, refresh) -> ft.Control:
    key = "hanime1_preview_quality" if streaming else "hanime1_download_quality"
    label = stext("streaming_quality" if streaming else "preferred_quality")
    choices = [("Source", tr("Highest available", "站点最高画质", "利用可能な最高画質")),
               *((v, f"{v}p") for v in hanime1.QUALITY_CAPS)]
    return row(shell.page, label,
               dropdown(hanime1.preferred_quality(streaming=streaming), choices,
                        lambda v: (setattr(app_config, key, v), refresh()), width=200), compact=is_compact(shell))
