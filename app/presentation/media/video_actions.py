"""The one action list every video's menu shows, in the old unified order (both interfaces).

1. View details
2. Play (labelled by where the copy is) · Open containing folder · Copy file path
3. Download
4. Open in browser · Copy link
5. Author entries
6. Page management entries

``video_actions`` returns the entries; each interface draws them (a context
menu on desktop, an action sheet on phones) and runs them by ``id``.
"""
from __future__ import annotations

from dataclasses import dataclass

from ...core import hanime1, works
from ...core.download.locations import FileLocation, record_is_remote, resolve_record_location
from ...i18n import tr

DETAIL = "detail"
PLAY = "play"  # the player chosen in Settings
PLAY_BUILTIN = "play_builtin"  # a downloaded file in the app's own player, whatever the setting
PLAY_EXTERNAL = "play_external"  # a downloaded file in the system (or custom) player
OPEN_FOLDER = "open_folder"
COPY_PATH = "copy_path"
SAVE_TO_DEVICE = "save_to_device"  # server mode: the browser downloads the server's file
NAS_FOLDER = "nas_folder"
COPY_NAS_PATH = "copy_nas_path"
DOWNLOAD = "download"
WATCH_LATER = "watch_later"
REMOVE_LATER = "remove_later"
BOOKMARK = "bookmark"
UNBOOKMARK = "unbookmark"
OPEN_BROWSER = "open_browser"
COPY_LINK = "copy_link"
AUTHOR_PAGE = "author_page"
SELECT = "select"
UPGRADE = "upgrade_quality"  # download again at a higher quality, replacing the file (library)

GROUP_DETAIL, GROUP_PLAY, GROUP_DOWNLOAD, GROUP_LINK, GROUP_AUTHOR, GROUP_PAGE = range(6)


@dataclass(frozen=True, slots=True)
class VideoAction:
    id: str
    label: str
    group: int
    value: str = ""  # the path / url / username the action works on


def record_location(manager, video_id: str) -> FileLocation:
    """Where the downloaded copy of ``video_id`` is (empty when unknown or on error)."""
    if not video_id or not works.may_be_downloaded(video_id):
        return FileLocation()
    try:
        record = manager.history.get_record(video_id)
        if record and getattr(manager, "remote", False) and not record_is_remote(record):
            # A server's absolute path may happen to exist on the client as a different file.
            return FileLocation(file_path=str(record.get("file_path") or ""),
                                stream_url=manager.downloaded_media(video_id))
        return resolve_record_location(record)
    except Exception:
        return FileLocation()


def play_label(location: FileLocation, *, can_stream: bool = True) -> str:
    if location.local_path and location.is_remote:
        return tr("Play NAS copy (mounted)", "播放远端文件（挂载）", "リモートのファイルを再生（マウント）")
    if location.local_path:
        return tr("Play local file", "播放本地文件", "ローカルファイルを再生")
    if location.stream_url:
        return tr("Play NAS copy", "播放远端文件", "リモートのファイルを再生")
    if can_stream:
        return tr("Play online", "在线播放", "オンライン再生")
    return ""


def play_builtin_label(*, default: bool = False) -> str:
    label = tr("Play in the app", "在应用内播放", "アプリ内で再生")
    return f"{label}{default_mark()}" if default else label


def play_external_label(*, default: bool = False) -> str:
    label = tr("Play in external player", "用外部播放器播放", "外部プレイヤーで再生")
    return f"{label}{default_mark()}" if default else label


def default_mark() -> str:
    return tr(" (default)", "（默认）", "（既定）")


def player_choices(location: FileLocation, *, external_default: bool) -> list[VideoAction]:
    """Both ways to play a downloaded file, the default (Settings → player) first; empty without one."""
    if not location.local_path:
        return []
    builtin = VideoAction(PLAY_BUILTIN, play_builtin_label(default=not external_default), GROUP_PLAY,
                          location.playable_target)
    external = VideoAction(PLAY_EXTERNAL, play_external_label(default=external_default), GROUP_PLAY,
                           location.local_path)
    return [external, builtin] if external_default else [builtin, external]


def detail_label() -> str:
    return tr("View details", "查看详情", "詳細を表示")


def open_folder_label(*, remote: bool = False) -> str:
    if remote:
        return tr("Open containing folder (NAS)", "打开所在文件夹（远端）", "保存先フォルダーを開く（リモート）")
    return tr("Open containing folder", "打开所在文件夹", "保存先フォルダーを開く")


def copy_path_label(*, remote: bool = False) -> str:
    if remote:
        return tr("Copy NAS path", "复制远端路径", "リモートのパスをコピー")
    return tr("Copy file path", "复制文件路径", "ファイルパスをコピー")


def save_to_device_label() -> str:
    return tr("Save to this device", "保存到本机", "この端末に保存")


def open_browser_label() -> str:
    return tr("Open in browser", "在浏览器打开", "ブラウザーで開く")


def copy_link_label() -> str:
    return tr("Copy link", "复制链接", "リンクをコピー")


def download_label() -> str:
    return tr("Download", "下载", "ダウンロード")


def author_page_label() -> str:
    return tr("Author page", "作者主页", "作者ページ")


def upgrade_label(quality: str = "") -> str:
    current = f" ({quality})" if quality else ""
    return tr(f"Download again in higher quality{current}", f"以更高画质重新下载{current}",
              f"高画質で再ダウンロード{current}")


def upgrade_notice(summary: dict) -> tuple[str, str, str]:
    """``(kind, title, content)`` after queueing higher-quality downloads."""
    queued, best = int(summary.get("queued", 0) or 0), int(summary.get("best", 0) or 0)
    busy, missing = int(summary.get("busy", 0) or 0), int(summary.get("missing", 0) or 0)
    parts = []
    if best:
        parts.append(tr(f"{best} already in source quality", f"{best} 个已是原画", f"{best} 件は元画質"))
    if busy:
        parts.append(tr(f"{busy} already in the queue", f"{busy} 个已在下载队列中", f"{busy} 件はキューにあります"))
    if missing:
        parts.append(tr(f"{missing} without a local file", f"{missing} 个没有本地文件", f"{missing} 件はローカルファイルなし"))
    if disabled := int(summary.get("disabled", 0) or 0):
        parts.append(tr(f"Hanime1 is disabled, {disabled} skipped", f"Hanime1 未启用，已跳过 {disabled} 个",
                        f"Hanime1 が無効のため {disabled} 件をスキップしました"))
    content = "；".join(parts) if parts else tr(
        "The old file is replaced only when a higher quality arrives.",
        "只有拿到更高画质时才会替换原文件，否则保留原文件。",
        "より高い画質が得られた場合のみ元のファイルを置き換えます。")
    if not queued:
        return "info", tr("Nothing to download again", "没有需要重新下载的视频", "再ダウンロードするものはありません"), content
    return "success", tr(f"{queued} queued in higher quality", f"已加入 {queued} 个更高画质下载",
                         f"{queued} 件を高画質でキューに追加"), content


def select_label() -> str:
    return tr("Select", "选择", "選択")


def copied_title() -> str:
    return tr("Copied", "已复制", "コピーしました")


def cannot_open_title() -> str:
    return tr("Cannot open", "无法打开", "開けません")


def video_actions(
    location: FileLocation,
    *,
    url: str = "",
    detail: bool = True,
    can_stream: bool = True,
    download: bool = True,
    download_text: str = "",
    author: str = "",
    select: bool = False,
    open_folder: bool = True,
    external_default: bool | None = None,
    save_to_device: bool = False,
    save_action: VideoAction | None = None,
) -> list[VideoAction]:
    """The entries for one video, in menu order (``group`` marks the separators).

    ``open_folder`` is False where no file manager can be opened (phones).
    ``save_to_device``: server mode, where the viewer can download the server's file.
    ``external_default``: where Settings plays a downloaded file (None: no
    choice offered); the other way is added after Play.
    """

    actions: list[VideoAction] = []
    if detail:
        actions.append(VideoAction(DETAIL, detail_label(), GROUP_DETAIL))
    label = play_label(location, can_stream=can_stream)
    if label:
        actions.append(VideoAction(PLAY, label, GROUP_PLAY, location.playable_target))
        if external_default is not None:
            actions.extend(player_choices(location, external_default=external_default)[1:])
    if location.local_path:
        if open_folder:
            actions.append(VideoAction(OPEN_FOLDER, open_folder_label(), GROUP_PLAY))
        if save_to_device:
            actions.append(VideoAction(SAVE_TO_DEVICE, save_to_device_label(), GROUP_PLAY, location.local_path))
        actions.append(VideoAction(COPY_PATH, copy_path_label(), GROUP_PLAY, location.local_path))
    elif location.is_remote and location.remote_path:
        if open_folder:
            actions.append(VideoAction(NAS_FOLDER, open_folder_label(remote=True), GROUP_PLAY))
        actions.append(VideoAction(COPY_NAS_PATH, copy_path_label(remote=True), GROUP_PLAY, location.remote_path))
    elif location.file_path and location.stream_url:
        # Save via a signed URL, but only ever copy the server's file path.
        if save_to_device:
            actions.append(VideoAction(SAVE_TO_DEVICE, save_to_device_label(), GROUP_PLAY, location.file_path))
        actions.append(VideoAction(COPY_NAS_PATH, copy_path_label(remote=True), GROUP_PLAY, location.file_path))
    if download:
        actions.append(VideoAction(DOWNLOAD, download_text or download_label(), GROUP_DOWNLOAD))
    if save_action is not None:
        actions.append(save_action)
    url = str(url or "").strip()
    if url:
        actions.append(VideoAction(OPEN_BROWSER, open_browser_label(), GROUP_LINK, url))
        actions.append(VideoAction(COPY_LINK, copy_link_label(), GROUP_LINK, url))
    if author:
        if hanime1.key_from_url(url):
            if hanime1.enabled():
                label = tr("Find this creator on Hanime1", "在 Hanime1 搜索此作者", "Hanime1 でこの作者を検索")
                actions.append(VideoAction(AUTHOR_PAGE, label, GROUP_AUTHOR, author))
        else:
            actions.append(VideoAction(AUTHOR_PAGE, author_page_label(), GROUP_AUTHOR, author))
    if select:
        actions.append(VideoAction(SELECT, select_label(), GROUP_PAGE))
    return actions
