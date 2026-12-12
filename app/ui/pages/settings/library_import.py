"""Choose the sources to send to a specific, paired NAS."""
from __future__ import annotations

import asyncio
from collections import Counter
from typing import Any

import flet as ft

from ....core import providers
from ....core.media_identity import SOURCE_SITES, record_site, site_label
from ....core.remote import library_import
from ....i18n import tr
from ...theme import palette_for, text_style
from ...tokens import TYPE, Size, Space


async def choose_records(page: ft.Page, manager, destination: str, records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Select before transmitting any records. A mixed library starts with just Iwara checked."""
    counts = Counter(map(record_site, records))
    supported = await asyncio.to_thread(library_import.supported_sites, manager, counts)
    blocked = [site_label(key) for key in counts if key not in supported]
    answer = asyncio.get_running_loop().create_future()
    palette = palette_for(page)
    body = [
        ft.Text(tr(f"Send records to {destination}", f"发送记录到 {destination}", f"送信先  {destination}"),
                style=text_style(TYPE.label)),
        ft.Text(tr("Copy the videos to the NAS download folder first, keeping their names. Only metadata and watched "
                   "status are sent. The NAS skips missing files.",
                   "请先把视频按原文件名复制到 NAS 下载目录。这里只发送作品信息和已看状态，NAS 会跳过找不到文件的记录。",
                   "動画は先に同じファイル名で NAS の保存先にコピーしてください。作品情報と視聴済みの状態のみを送信し、"
                   "ファイルがない記録はスキップします。"), style=text_style(TYPE.body)),
    ]
    choices: dict[str, ft.Checkbox] = {}
    submit = ft.FilledButton()

    def update(event=None) -> None:
        count = sum(counts[key] for key, box in choices.items() if box.value and not box.disabled)
        submit.content = tr(f"Import {count}", f"导入 {count} 条", f"{count} 件を取り込む")
        submit.disabled = not count
        if event is not None and not answer.done():
            # Checkbox changes don't invalidate the separate actions of a mounted dialog.
            submit.update()

    for site in SOURCE_SITES:
        if counts[site]:
            disabled = site not in supported
            checked = not disabled and (not providers.BROWSE_SITES[site].opt_in or len(counts) == 1)
            box = ft.Checkbox(label=f"{site_label(site)} · {counts[site]}", value=checked,
                              disabled=disabled, on_change=update)
            choices[site] = box
            body.append(box)
    if blocked:
        names = ", ".join(blocked)
        body.append(ft.Text(
            tr(f"Enable {names} on both devices and check that your NAS supports it.",
               f"请在两端启用 {names}，并确认 NAS 支持导入相关记录。",
               f"両方の端末で {names} を有効にし、NAS の対応状況を確認してください。"),
            style=text_style(TYPE.meta, color=palette.on_surface_variant)))
    update()

    def done(accepted: bool) -> None:
        if answer.done():
            return
        selected = {key for key, box in choices.items() if box.value and not box.disabled}
        answer.set_result(selected if accepted else set())
        page.pop_dialog()

    submit.on_click = lambda _e: done(True)
    page.show_dialog(ft.AlertDialog(
        modal=True, scrollable=True,
        title=ft.Text(tr("Import this device's library", "导入本机资料库", "端末のライブラリを取り込む"),
                      style=text_style(TYPE.section_title_compact)),
        content=ft.Container(width=Size.DIALOG_MAX_WIDTH, content=ft.Column(tight=True, spacing=Space.SM, controls=body)),
        actions=[ft.TextButton(content=tr("Cancel", "取消", "キャンセル"), on_click=lambda _e: done(False)), submit],
        on_dismiss=lambda _e: answer.done() or answer.set_result(set()),
    ))
    selected = await answer
    return [row for row in records if record_site(row) in selected] if selected else []
