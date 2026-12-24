"""Pre-checking videos for the waiting list: request payloads, the staging run and its notice.

``stage(manager, job, direct_single=...)`` blocks (lookups, rule checks), so
interfaces call it off the UI thread.  ``staging_notice(result)`` says what
to tell the user; ``None`` means the result needs no notice.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from ...core.download.staging import STAGE_READY, STAGE_SKIP, STAGE_UNAVAILABLE
from ...core.media_sources import source_for
from ...core.search.models import SearchVideo
from ...i18n import tr
from ...logging_setup import get_logger

logger = get_logger(__name__)

NOTICE_INFO = "info"
NOTICE_SUCCESS = "success"
NOTICE_WARNING = "warning"
NOTICE_ERROR = "error"


def video_payload(video: SearchVideo, video_id: str = "") -> dict[str, Any]:
    """An API-shaped dict for the pre-check (rule checks, file-name example)."""

    video_id = video_id or video.download_video_id or video.video_id
    raw = video.raw if isinstance(video.raw, dict) else {}
    if video.source_kind == "iwara" and str(raw.get("id", "") or "") == video_id:
        return raw
    fields = {
        "id": video_id,
        "title": video.title,
        "numLikes": video.like_count,
        "numViews": video.views,
        "numComments": video.comments,
        "createdAt": video.published_at,
        "tags": list(video.tags),
        "slug": video.slug,
        "rating": video.rating,
        "user": {"username": video.author_username, "name": video.author_name},
        # Likes / views / tags of another site say nothing about the Iwara rule.
        "_stats_known": video.source_kind == "iwara",
    }
    source = source_for(video_id)
    if source:
        fields.update(source_url=source.canonical_url(video_id), provider=source.key,
                      file={"duration": int(video.duration)})
        if isinstance(raw.get("mediaserver"), dict):  # a Jellyfin / Emby file's own name and folder
            fields["mediaserver"] = raw["mediaserver"]
    return fields


def stage(manager: Any, job: Callable[[], dict[str, Any]], *, direct_single: bool) -> dict[str, Any]:
    """Run the pre-check ``job`` and put its preview on the workbench; errors land in ``error``."""

    try:
        preview = job()
        return {**manager.stage_preview(preview, direct_single=direct_single), "incomplete": preview.get("incomplete", "")}
    except Exception as exc:  # a failed lookup must still end the busy state
        if not isinstance(exc, RuntimeError):
            logger.exception("Checking videos for the waiting list failed")
        return {"error": str(exc), "staged": 0}


def checking_text() -> tuple[str, str]:
    """``(title, content)`` while a pre-check runs."""

    return (
        tr("Checking", "正在预解析", "確認中"),
        tr(
            "Checking what is already here and what the rule keeps…",
            "正在核对已有项、站点可用性与下载规则…",
            "保存済み・利用可否・ルールを確認しています…",
        ),
    )


def review_label() -> str:
    return tr("Review", "去确认", "確認する")


@dataclass(frozen=True, slots=True)
class StagingNotice:
    kind: str  # NOTICE_*
    title: str
    content: str
    review: bool = False  # offer to open the waiting list


def staging_notice(result: dict[str, Any]) -> StagingNotice:
    if result.get("error"):
        return StagingNotice(NOTICE_ERROR, tr("Failed", "失败", "失敗"), str(result["error"]))
    if result.get("direct"):
        title = (
            tr("Marked as downloaded", "已标记为已下载", "保存済みにしました")
            if result.get("marked")
            else tr("Download started", "已开始下载", "ダウンロードを開始しました")
        )
        return StagingNotice(
            NOTICE_SUCCESS,
            title,
            tr("One video, so it did not wait for confirmation.", "单个可下载视频，未进入待确认。", "1 本のため確認を省略しました。"),
        )
    staged = result.get("staged")
    cut = str(result.get("incomplete") or "")
    more = "\n" + tr(f"The list broke off, there may be more: {cut}", f"列表没有读完，可能还有更多：{cut}",
                     f"一覧を最後まで読み込めませんでした。続きがあるかもしれません: {cut}") if cut else ""
    if not staged:
        return StagingNotice(
            NOTICE_WARNING,
            tr("Nothing new", "没有新内容", "新しい項目なし"),
            tr("These videos are already in the task list.", "这些作品已在任务列表中。", "既にタスク一覧にあります。") + more,
        )
    ready, skip, unavailable = result.get("ready", 0), result.get("skip", 0), result.get("unavailable", 0)
    return StagingNotice(
        NOTICE_WARNING if cut else NOTICE_SUCCESS,
        tr(f"{staged} waiting for confirmation", f"已加入待确认 {staged} 个", f"確認待ちに {staged} 件"),
        tr(
            f"Ready {ready} · skipped {skip} · cannot download {unavailable}",
            f"可下载 {ready} · 跳过 {skip} · 不能下 {unavailable}",
            f"保存可 {ready}・スキップ {skip}・不可 {unavailable}",
        ) + more,
        review=True,
    )


def confirmed_text(result: dict[str, int]) -> tuple[str, str]:
    """``(title, content)`` after confirming waiting videos."""

    queued, marked, dropped = (int(result.get(key, 0) or 0) for key in ("queued", "marked", "dropped"))
    parts = [
        tr(f"{queued} in the queue", f"{queued} 个已加入队列", f"{queued} 件をキューに追加") if queued else "",
        tr(f"{marked} marked as downloaded", f"{marked} 个已标记为已下载", f"{marked} 件を保存済みに記録") if marked else "",
        tr(f"{dropped} left the list", f"{dropped} 个已移出列表", f"{dropped} 件を一覧から削除") if dropped else "",
    ]
    return tr("Confirmed", "已确认", "確認しました"), " · ".join(filter(None, parts))


def picked_notice(result: dict[str, int], wanted: int) -> tuple[str, str, str]:
    """``(kind, title, content)`` after downloading what was ticked in a batch (``wanted`` videos)."""

    title, content = confirmed_text(result)
    left_out = wanted - sum(int(result.get(key, 0) or 0) for key in ("queued", "marked"))
    if left_out <= 0:
        return NOTICE_SUCCESS, title, content
    return NOTICE_WARNING, title, content + "\n" + tr(
        f"{left_out} did not go into the queue: the log says why. A NAS with an older version cannot let videos "
        "through that its rule stops.",
        f"{left_out} 个没有加入队列，原因见运行日志。NAS 上的版本较旧时，不能放行被规则拦下的作品。",
        f"{left_out} 件はキューに入りませんでした。理由はログにあります。NAS のバージョンが古い場合、ルールで止まった作品は通せません。",
    )


def group_label(group: str) -> str:
    """The videos of a waiting batch by what would happen to them."""

    return {
        STAGE_READY: tr("To download", "将下载", "保存する"),
        STAGE_SKIP: tr("Skipped", "跳过", "スキップ"),
        STAGE_UNAVAILABLE: tr("Unavailable", "无法下载", "保存不可"),
    }[group]


def batch_counts_text(batch: dict[str, Any]) -> str:
    ready, skip, unavailable = (int(batch.get(key, 0) or 0) for key in ("ready", "skip", "unavailable"))
    text = tr(f"{ready} to download · {skip} skipped", f"{ready} 个将下载 · {skip} 个跳过", f"{ready} 件を保存 · {skip} 件スキップ")
    if unavailable:
        text += tr(f" · {unavailable} unavailable", f" · {unavailable} 个无法下载", f" · {unavailable} 件は保存不可")
    return text


def example_text(example: dict[str, str]) -> str:
    """How the rule names a file, by one video of a batch: its path in the download folder (here, or on the NAS)."""

    path = str(example.get("relative_path") or "")
    return tr(f"e.g. {path}", f"示例：{path}", f"例: {path}") if path else ""
