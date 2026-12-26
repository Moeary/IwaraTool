"""Words and numbers on the pages of audio works (ASMR.one, DLsite Play)."""
from __future__ import annotations

from ...core.asmr.models import Node, Work
from ...i18n import tr
from ..formatting import _format_count, _format_duration


def size_text(size: float) -> str:
    size = float(size or 0)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return ""


def age_label(age: str) -> str:
    return {"general": tr("All ages", "全年龄", "全年齢"), "r15": "R-15", "adult": "R-18"}.get(age, age)


def meta_text(work: Work) -> str:
    """``RJ01234567 · 2024-05-01 · 1:23:45 · ★4.52 (120) · 3.4K sold``; DLsite Play: when it was bought."""
    parts = [work.code, work.release[:10]]
    if bought := getattr(work, "bought", ""):
        day = bought[:10]
        parts.append(tr(f"Bought {day}", f"{day} 购入", f"{day} 購入"))
    if work.duration:
        parts.append(_format_duration(work.duration))
    if work.rating:
        parts.append(f"★{work.rating:.2f} ({_format_count(work.rate_count)})")
    if work.downloads:
        count = _format_count(work.downloads)
        parts.append(tr(f"{count} sold", f"销量 {count}", f"販売数 {count}"))
    if work.reviews:
        count = _format_count(work.reviews)
        parts.append(tr(f"{count} reviews", f"{count} 条评论", f"レビュー {count}"))
    return " · ".join(part for part in parts if part)


def _roles() -> dict[str, str]:
    return {"scenario_by": tr("Scenario", "剧本", "シナリオ"), "illust_by": tr("Illustration", "插画", "イラスト"),
            "music_by": tr("Music", "音乐", "音楽"), "created_by": tr("Author", "作者", "作者"),
            "other_by": tr("Others", "其他", "その他")}


def credits_text(work: Work) -> str:
    """``Scenario: A, B · Illustration: C`` (DLsite Play names them; ASMR.one does not)."""
    roles = _roles()
    return " · ".join(f"{roles.get(role, role)}: {', '.join(names)}" for role, names in getattr(work, "credits", ()))


def node_meta(node: Node) -> str:
    parts = []
    if node.duration:
        parts.append(_format_duration(node.duration))
    if node.size:
        parts.append(size_text(node.size))
    return " · ".join(parts)


def hidden_text() -> str:
    return tr("This work is not shown under the SFW rating.", "SFW 分级下不显示该作品。", "SFW ではこの作品を表示しません。")


def heard_text(point, last: bool = False) -> str:
    """Under a track of the file list: where it stopped (``point``, a resume point); ``last``: the work was left there."""
    if point is None:
        return tr("Left off here", "上次听到这里", "前回はここまで") if last else ""
    stamp = _format_duration(point.position_ms / 1000)
    if last:
        return tr(f"Left off at {stamp}", f"上次听到 {stamp}", f"前回は {stamp} まで")
    return tr(f"Heard to {stamp}", f"听至 {stamp}", f"{stamp} まで再生")


def folder_meta(node: Node) -> str:
    from ...core.asmr.models import files

    inside = files(node.children)
    audio = sum(1 for item in inside if item.is_audio)
    parts = [tr(f"{len(inside)} files", f"{len(inside)} 个文件", f"{len(inside)} ファイル")]
    if audio:
        parts.append(tr(f"{audio} tracks", f"{audio} 首音轨", f"{audio} トラック"))
    return " · ".join(parts)


def selection_text(count: int, size: int) -> str:
    total = size_text(size) if size else ""
    tail = f" · {total}" if total else ""
    return tr(f"{count} files selected{tail}", f"已选 {count} 个文件{tail}", f"{count} ファイル選択{tail}")


def tracks_title() -> str:
    return tr("Tracks", "音轨与文件", "トラックとファイル")


def similar_title() -> str:
    return tr("Similar works", "相似作品", "似ている作品")


def related_title() -> str:
    return tr("More from your purchases", "已购的相关作品", "購入済みの関連作品")


def series_tooltip() -> str:
    return tr("Works in this series", "该系列的作品", "このシリーズの作品")


def circle_tooltip() -> str:
    return tr("Works by this circle", "该社团的作品", "このサークルの作品")


def va_tooltip() -> str:
    return tr("Works with this voice actor", "该声优的作品", "この声優の作品")
