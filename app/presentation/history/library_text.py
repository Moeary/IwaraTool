"""Labels, prompts and notices for library browsing and record actions."""
from __future__ import annotations

from typing import Any

from ...i18n import tr


def column_labels() -> dict[str, str]:
    return {
        "state": tr("State", "状态", "状態"),
        "title": tr("Title", "标题", "タイトル"),
        "author": tr("Author", "作者", "作者"),
        "quality": tr("Quality", "画质", "画質"),
        "published": tr("Published", "发布日期", "公開日"),
        "likes": tr("Likes", "点赞", "いいね"),
        "views": tr("Views", "播放", "再生"),
        "downloaded": tr("Downloaded At", "下载时间", "保存日時"),
        "id": "ID",
        "path": tr("File Path", "文件路径", "ファイルパス"),
        "source_url": tr("Source URL", "来源URL", "元URL"),
    }


def empty_text(filtered: bool) -> str:
    if filtered:
        return tr("No records match the filters.", "没有符合筛选条件的记录。", "条件に合う履歴はありません。")
    return tr("Nothing downloaded yet. Finished downloads appear here.", "还没有下载记录，下载完成的作品会出现在这里。",
              "まだ保存した動画はありません。保存が終わるとここに表示されます。")


def search_placeholder() -> str:
    return tr("Search records…", "搜索记录…", "履歴を検索…")


def reload_tooltip() -> str:
    return tr("Reload DB and refresh file states; no records are deleted", "重新读取数据库并刷新文件状态；不会删除任何记录",
              "DBを再読み込みし状態を更新します。履歴は削除しません")


def export_csv_text() -> str:
    return tr("Export CSV", "导出 CSV", "CSV を書き出す")


def view_choices() -> list[tuple[str, str]]:
    return [("list", tr("List", "列表", "リスト")), ("cover", tr("Covers", "封面", "カバー"))]


def export_title() -> str:
    return tr("Export history", "导出历史记录", "履歴を書き出す")


def nothing_to_export_text() -> str:
    return tr("Nothing to export", "没有可导出的记录", "書き出す履歴がありません")


def export_failed_title() -> str:
    return tr("Export failed", "导出失败", "書き出しに失敗")


def exported_notice(count: int, path: str) -> tuple[str, str]:
    return tr("Exported", "已导出", "書き出しました"), tr(
        f"{count} records → {path}", f"{count} 条记录 → {path}", f"{count} 件 → {path}")


# ── record actions: texts ────────────────────────────────────────────────────


def missing_record_text() -> str:
    return tr("History record does not exist", "历史记录不存在", "履歴が存在しません")


def missing_file_text() -> str:
    return tr("File does not exist", "文件不存在", "ファイルが存在しません")


def operation_failed_title() -> str:
    return tr("Operation Failed", "操作失败", "操作失敗")


def rename_texts() -> tuple[str, str, str]:
    """``(title, label, button)`` of the rename dialog."""
    return (tr("Rename File", "重命名文件", "ファイル名を変更"), tr("New file name:", "新的文件名：", "新しいファイル名:"),
            tr("Rename", "重命名", "名前を変更"))


def renamed_title() -> str:
    return tr("Renamed", "已重命名", "名前変更完了")


def remove_title() -> str:
    return tr("Remove Record", "删除记录", "履歴を削除")


def remove_button() -> str:
    return tr("Delete record", "删除记录", "履歴を削除")


def remove_prompt(titles: list[str]) -> str:
    if len(titles) == 1:
        return tr(f"Remove this DB record?\n{titles[0]}", f"删除这条数据库记录？\n{titles[0]}",
                  f"このDB履歴を削除しますか？\n{titles[0]}")
    preview = "\n".join(f"• {title}" for title in titles[:5])
    if len(titles) > 5:
        preview += "\n…"
    return tr(f"Remove {len(titles)} selected DB records?\n{preview}", f"删除选中的 {len(titles)} 条数据库记录？\n{preview}",
              f"選択したDB履歴 {len(titles)} 件を削除しますか？\n{preview}")


def remove_informative() -> str:
    return tr(
        "The local file will not be deleted. Removing this record lets the video be queued again.",
        "不会删除本地文件；删除记录后，该视频之后可以再次入队下载。",
        "ローカルファイルは削除されません。履歴を削除すると再度キューに追加できます。",
    )


def removed_notice(removed: int) -> tuple[str, str]:
    return tr("History records removed", "历史记录已删除", "履歴を削除しました"), tr(
        f"Removed {removed} DB record(s); local files were left untouched.",
        f"已删除 {removed} 条数据库记录；本地文件未被删除。",
        f"DB履歴を {removed} 件削除しました。ローカルファイルは削除していません。",
    )


def undo_text() -> str:
    return tr("Undo", "撤销", "元に戻す")


def clean_selected_texts(count: int) -> tuple[str, str, str, str]:
    """``(title, question, informative, button)`` for cleaning the selected moved records."""
    return (
        tr("Clean Selected Records", "清理选中记录", "選択した履歴を整理"),
        tr(f"Remove {count} selected records whose files are missing or outside the download folder?",
           f"删除选中 {count} 条文件缺失或已移出下载目录的记录？",
           f"ファイル不明または保存先外の選択履歴 {count} 件を削除しますか？"),
        tr("Local files will not be deleted.", "不会删除本地文件。", "ローカルファイルは削除されません。"),
        tr("Clean records", "清理记录", "履歴を整理"),
    )


def cleaned_selected_notice(removed: int) -> tuple[str, str]:
    return tr("Cleanup Finished", "清理完成", "整理完了"), tr(
        f"Removed {removed} selected moved record(s).", f"已清理 {removed} 条选中的失效记录。",
        f"選択した移動済み履歴を {removed} 件整理しました。")


def clean_moved_text() -> str:
    return tr("Clean Moved", "清理已移走记录", "移動済みを削除")


def clean_moved_tooltip() -> str:
    return tr(
        "Delete DB records whose files are missing or outside the download folder",
        "删除数据库中已移走/不在下载文件夹的记录；不会删除本地文件",
        "ファイル不明または保存先外のDB履歴を削除します",
    )


def nothing_to_clean_notice() -> tuple[str, str]:
    return tr("Nothing To Clean", "无需清理", "削除対象なし"), tr(
        "No moved records found", "没有发现已移走记录", "移動済み履歴はありません")


def sync_texts(count: int) -> tuple[str, str, str, str]:
    """``(title, question, informative, button)`` for cleaning every moved record."""
    return (
        tr("Clean Moved Records", "清理已移走记录", "移動済み履歴を削除"),
        tr(f"This will delete {count} DB records for files that are missing or outside the current download folder.",
           f"将删除 {count} 条文件缺失或不在当前下载文件夹内的数据库记录。",
           f"不明または保存先外のDB履歴 {count} 件を削除します。"),
        tr("Local files will not be deleted, but these videos will no longer count as previously saved in history.",
           "不会删除本地文件，但这些视频之后不再被历史库视为已保存；后续可能会重新入队。",
           "ローカルファイルは削除されませんが、履歴上は保存済み扱いではなくなります。"),
        tr("Clean records", "清理记录", "履歴を整理"),
    )


def synced_notice(stats: dict[str, Any]) -> tuple[str, str]:
    kept, removed = stats.get("kept", 0), stats.get("removed", 0)
    return tr("Cleanup Finished", "清理完成", "整理完了"), tr(
        f"Kept {kept}, removed {removed}", f"保留 {kept} 条，删除数据库记录 {removed} 条", f"保持 {kept} 件、DB履歴を {removed} 件削除")


def tags_title() -> str:
    return tr("Tags", "标签", "タグ")


def tags_hint() -> str:
    return tr("From the NFO beside each video, else the tags saved with the download.",
              "取自视频旁的 NFO 文件，没有时用下载时保存的标签。",
              "各動画の NFO、無ければダウンロード時に保存したタグから。")


def no_tags_text() -> str:
    return tr("No tags yet: turn on NFO files in Settings > Downloads, or download again.",
              "暂无标签：可在「设置 > 下载」开启 NFO，或重新下载。",
              "タグがありません：設定 > ダウンロードで NFO を有効にしてください。")


def filter_tags_placeholder() -> str:
    return tr("Find a tag", "查找标签", "タグを検索")


def clear_tags_text() -> str:
    return tr("Clear tags", "清除标签", "タグを解除")


def filters_title() -> str:
    return tr("Filter and sort", "筛选与排序", "絞り込みと並び替え")


def plot_label() -> str:
    return tr("Description", "简介", "説明")


def people_label() -> str:
    return tr("People", "人物", "人物")


# ── browsing and playing ─────────────────────────────────────────────────────


def position_text(index: int, total: int) -> str:
    return f"{index + 1} / {total}" if 0 <= index < total else ""


def previous_text() -> str:
    return tr("Previous", "上一个", "前へ")


def next_text() -> str:
    return tr("Next", "下一个", "次へ")


def autoplay_text() -> str:
    return tr("Play next automatically", "自动连播", "自動で次を再生")


def enlarge_text() -> str:
    return tr("View cover", "查看大图", "カバーを拡大")


def play_here_text() -> str:
    return tr("Play here", "在此播放", "ここで再生")


def cannot_play_text() -> str:
    return tr("No playable copy: the file was moved or is on an unreachable aria2 host.",
              "没有可播放的副本：文件已移动，或位于无法访问的 aria2 主机。",
              "再生できるファイルがありません（移動済み、または aria2 ホストに接続できません）。")


# ── managing records ─────────────────────────────────────────────────────────


def edit_details_texts() -> tuple[str, str]:
    """(menu entry / dialog title, save button)."""
    return tr("Edit details", "编辑信息", "情報を編集"), tr("Save", "保存", "保存")


def edit_field_labels() -> dict[str, str]:
    return {
        "title": tr("Title", "标题", "タイトル"),
        "author": tr("Author", "作者", "作者"),
        "quality": tr("Quality", "画质", "画質"),
        "published_at": tr("Published", "发布时间", "公開日"),
    }


def details_saved_text() -> str:
    return tr("Details saved", "信息已保存", "情報を保存しました")


def relocate_text() -> str:
    return tr("Locate file…", "重新定位文件…", "ファイルの場所を指定…")


def relocated_title() -> str:
    return tr("File located", "已重新定位", "ファイルの場所を更新しました")


def watched_texts(watched: bool) -> str:
    return (tr("Mark as unwatched", "标记为未看", "未視聴にする") if watched
            else tr("Mark as watched", "标记为已看", "視聴済みにする"))


def marked_notice(count: int, watched: bool) -> str:
    return (tr(f"{count} marked as watched", f"已将 {count} 项标记为已看", f"{count} 件を視聴済みにしました") if watched
            else tr(f"{count} marked as unwatched", f"已将 {count} 项标记为未看", f"{count} 件を未視聴にしました"))


def cancel_text() -> str:
    return tr("Cancel", "取消", "キャンセル")


def close_text() -> str:
    return tr("Close", "关闭", "閉じる")


def manage_text() -> str:
    return tr("Manage record", "管理记录", "履歴を管理")


def search_field_title() -> str:
    return tr("Search in", "搜索范围", "検索対象")


def state_title() -> str:
    return tr("File state", "文件状态", "ファイルの状態")


def sort_title() -> str:
    return tr("Sort by", "排序方式", "並び替え")


def sort_direction_text(descending: bool) -> str:
    return tr("Descending", "降序", "降順") if descending else tr("Ascending", "升序", "昇順")
