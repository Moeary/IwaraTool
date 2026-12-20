"""What the built-in player adds for a Jellyfin or Emby item, the way dedicated clients do:

* a "Skip intro" / "Skip credits" button while a segment plays (or skipping it on its own),
  and "Next episode" in place of "Skip credits" when there is one;
* the next episode after a countdown at the end, with "Still watching?" after a few in a row;
* the series' subtitle language, chosen again for its next episodes;
* the chapters, to jump between.

Settings → Jellyfin / Emby → Playback holds the choices (``app_config.media_*``).
"""
from __future__ import annotations

import asyncio
import json

import flet as ft

from ...config import app_config
from ...core.mediaserver.segments import OUTRO, Segment, skip_label
from ...i18n import tr
from ..icons import AppIcon
from ..stores.app_state import use_shell
from ..theme import palette_for, text_style
from ..tokens import TYPE, Radius, Space

SKIP_BUTTON, SKIP_AUTO, SKIP_OFF = "button", "auto", "off"
_MEMORY = "media_subtitle_memory_v1"
_MEMORY_KEEP = 300


def skip_mode() -> str:
    mode = str(app_config.media_skip_segments or SKIP_BUTTON)
    return mode if mode in (SKIP_BUTTON, SKIP_AUTO, SKIP_OFF) else SKIP_BUTTON


def countdown_seconds() -> int:
    return max(0, min(60, int(app_config.media_next_countdown or 0)))


def still_watching_after() -> int:
    return max(0, int(app_config.media_still_watching or 0))


# ── "Still watching?" ───────────────────────────────────────────────────────

def auto_run(shell) -> int:
    return int(getattr(shell, "media_auto_next_run", 0))


def count_run(shell, auto: bool) -> None:
    """An episode started on its own counts; one the viewer asked for starts the count again."""
    shell.media_auto_next_run = auto_run(shell) + 1 if auto else 0


def next_mode(shell) -> str:
    """At the end: "ask" (still watching?), "countdown", or "manual" (a button only)."""
    limit = still_watching_after()
    if limit and auto_run(shell) >= limit:
        return "ask"
    return "countdown" if countdown_seconds() else "manual"


# ── a series' subtitle language ─────────────────────────────────────────────

def _memory() -> dict[str, str]:
    try:
        data = json.loads(app_config.get_ui_value(_MEMORY, "") or "{}")
    except (TypeError, ValueError):
        return {}
    return {str(k): str(v) for k, v in data.items()} if isinstance(data, dict) else {}


def remembered_subtitle(key: str) -> str | None:
    """The label last chosen for ``key`` ("" = turned off), None when nothing was chosen."""
    if not key or not app_config.media_subtitle_memory:
        return None
    return _memory().get(key)


def remember_subtitle(key: str, label: str) -> None:
    if not key or not app_config.media_subtitle_memory:
        return
    memory = _memory()
    memory.pop(key, None)
    memory[key] = label
    while len(memory) > _MEMORY_KEEP:
        memory.pop(next(iter(memory)))
    app_config.set_ui_value(_MEMORY, json.dumps(memory, ensure_ascii=False))


def matching_subtitle(choices, wanted: str) -> str:
    """The stream to choose for a remembered label: the same label, else one that holds it."""
    if not wanted:
        return ""
    wanted_cf = wanted.casefold()
    exact = next((ident for ident, label in choices if label.casefold() == wanted_cf), "")
    if exact:
        return exact
    return next((ident for ident, label in choices if wanted_cf in label.casefold() or label.casefold() in wanted_cf), "")


# ── the controls ────────────────────────────────────────────────────────────

def skip_button(page: ft.Page, segment: Segment, on_skip, on_next=None) -> ft.Control:
    """Above the player's own controls, at the right."""
    palette = palette_for(page)
    to_next = segment.kind == OUTRO and on_next is not None
    return ft.Container(
        right=Space.MD, bottom=64, key=f"skip:{segment.kind}:{segment.start_ms}",
        content=ft.FilledButton(
            content=tr("Next episode", "下一集", "次のエピソード") if to_next else skip_label(segment.kind),
            icon=AppIcon.SKIP_NEXT, bgcolor=ft.Colors.with_opacity(0.85, palette.surface), color=palette.on_surface,
            on_click=lambda _e: on_next() if to_next else on_skip(segment)),
    )


def chapter_menu(page: ft.Page, chapters, on_jump) -> ft.Control:
    from ...presentation.play_history import clock

    palette = palette_for(page)
    return ft.PopupMenuButton(
        icon=AppIcon.CHAPTERS, icon_color=palette.on_cover_scrim, tooltip=tr("Chapters", "章节", "チャプター"),
        items=[ft.PopupMenuItem(content=f"{clock(start)}  {name}", on_click=lambda _e, start=start: on_jump(start))
               for start, name in chapters])


@ft.component
def UpNext(title: str, mode: str, on_play, on_cancel):
    """The end of an episode: the next one, after a countdown (``mode`` "countdown"), on a tap
    ("manual"), or after "Still watching?" ("ask")."""
    page = use_shell().page
    palette = palette_for(page)
    seconds = countdown_seconds()
    left, set_left = ft.use_state(seconds)
    alive = ft.use_ref(True)

    def start():
        alive.current = True

        async def tick() -> None:
            remaining = seconds
            while alive.current and remaining > 0:
                await asyncio.sleep(1)
                if not alive.current:
                    return
                remaining -= 1
                set_left(remaining)
            if alive.current:
                alive.current = False
                on_play(True)

        if mode == "countdown" and seconds:
            page.run_task(tick)

        def stop():
            alive.current = False

        return stop

    ft.use_effect(start, [])

    def play_now(_e=None) -> None:
        alive.current = False
        on_play(False)

    def cancel(_e=None) -> None:
        alive.current = False
        on_cancel()

    if mode == "ask":
        heading = tr("Still watching?", "还在看吗？", "まだ見ていますか？")
        go = tr("Play the next episode", "继续播放下一集", "次のエピソードを再生")
    else:
        heading = tr("Next episode", "下一集", "次のエピソード")
        go = (tr(f"Playing in {left} s", f"{left} 秒后播放", f"{left} 秒後に再生") if mode == "countdown"
              else tr("Play now", "立即播放", "今すぐ再生"))
    return ft.Container(
        right=Space.MD, bottom=64, width=320, padding=Space.MD, border_radius=Radius.CARD,
        bgcolor=ft.Colors.with_opacity(0.92, palette.surface),
        content=ft.Column(tight=True, spacing=Space.SM, controls=[
            ft.Text(heading, style=text_style(TYPE.meta, color=palette.on_surface_variant)),
            ft.Text(title, style=text_style(TYPE.subtitle), max_lines=2, overflow=ft.TextOverflow.ELLIPSIS),
            ft.Row(spacing=Space.SM, controls=[
                ft.FilledButton(content=go, icon=AppIcon.SKIP_NEXT, on_click=play_now),
                ft.TextButton(content=tr("Cancel", "取消", "キャンセル") if mode != "ask" else tr("Stop", "不了", "やめる"),
                              on_click=cancel),
            ]),
        ]),
    )
