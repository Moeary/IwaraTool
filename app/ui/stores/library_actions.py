"""Library record changes, export and undo against the originating local or NAS manager."""
from __future__ import annotations

import asyncio
from typing import Any

from ...logging_setup import get_logger
from ...presentation.history import library as lib
from ...presentation.history import library_text

logger = get_logger(__name__)
UNDO_SECONDS = 6.0


class LibraryActions:
    # ── managing records ─────────────────────────────────────────────────────

    async def edit_details(self, video_id: str, fields: dict[str, str]) -> bool:
        return bool(await asyncio.to_thread(self.manager.update_history_details, video_id, fields))

    async def relocate(self, video_id: str, path: str) -> tuple[bool, str]:
        ok, message = await asyncio.to_thread(self.manager.relocate_history_file, video_id, path)
        return bool(ok), str(message or "")

    async def set_watched(self, video_ids: list[str], watched: bool) -> int:
        return int(await asyncio.to_thread(self.manager.set_videos_watched, self.file_ids(video_ids), watched) or 0)

    # ── removing (undoable) ──────────────────────────────────────────────────

    def remove(self, video_ids: list[str]) -> None:
        from ..services.notify import notice

        ids = [i for i in dict.fromkeys(video_ids) if i in self.by_id]
        if not ids:
            return
        self.flush()  # an earlier removal is final once a new one starts
        self._pending_manager = self.manager  # deleted from this library even if the backend changes meanwhile
        for video_id in ids:
            self._pending[video_id] = self.by_id.pop(video_id)
        self.records = [r for r in self.records if str(r.get("video_id", "") or "") not in self._pending]
        if self.state.focused in self._pending:
            self.state.focused = ""
        self._rebuild_sources()
        self.apply()
        title, content = library_text.removed_notice(len(ids))
        notice(self.shell.page, "success", title, content, action=library_text.undo_text(), on_action=self.undo,
               duration_ms=int(UNDO_SECONDS * 1000))
        self._pending_handle = asyncio.get_running_loop().call_later(UNDO_SECONDS + 0.5, self._commit_later)

    def undo(self) -> None:
        if self._pending_handle is not None:
            self._pending_handle.cancel()
            self._pending_handle = None
        restored, self._pending = self._pending, {}
        made_in, self._pending_manager = self._pending_manager, None
        if not restored or (made_in is not None and made_in is not self.manager):
            return  # removed from the library shown before a switch: nothing was deleted, nothing to show
        self.records.extend(restored.values())
        self.by_id.update(restored)
        self._rebuild_sources()
        self.apply()

    def _take_pending(self) -> tuple[list[str], Any]:
        if self._pending_handle is not None:
            self._pending_handle.cancel()
            self._pending_handle = None
        ids, self._pending = self.file_ids(list(self._pending), self._pending), {}
        manager, self._pending_manager = self._pending_manager or self.manager, None
        return ids, manager

    def _commit_later(self) -> None:
        self._pending_handle = None
        ids, manager = self._take_pending()
        if ids:
            self.shell.page.run_task(asyncio.to_thread, manager.remove_history_records, ids)

    def flush(self) -> None:
        """Delete what is waiting for undo now (a new removal, or the window closing)."""
        ids, manager = self._take_pending()
        if ids:
            try:
                manager.remove_history_records(ids)
            except Exception:
                logger.exception("Removing history records failed")

    def close(self) -> None:
        """The window closes."""
        self.audio_folders.close()
        self.flush()

    async def commit_pending(self, timeout: float | None = None) -> bool:
        """Delete what waits for Undo now, off the loop (before leaving a NAS, whose token then stops
        working); False when it failed or did not finish within ``timeout`` seconds."""
        if self._pending_manager is not None and self._pending_manager is not self.manager:
            return True  # made in another library: its own Undo timer still runs
        ids, manager = self._take_pending()
        if not ids:
            return True
        try:
            await asyncio.wait_for(asyncio.to_thread(manager.remove_history_records, ids), timeout)
        except Exception:
            logger.warning("Removing %d history records did not finish", len(ids), exc_info=True)
            return False
        return True

    # ── other actions ────────────────────────────────────────────────────────

    async def clean_moved(self, video_ids: list[str] | None = None) -> dict[str, Any]:
        """Selected moved records, or (``None``) every moved record via the download-folder sync."""
        self.state.busy = True
        try:
            if video_ids is None:
                result = await asyncio.to_thread(self.manager.sync_history_with_download_folder)
            else:
                result = {"removed": await asyncio.to_thread(self.manager.remove_history_records,
                                                             self.file_ids(video_ids))}
        finally:
            self.state.busy = False
        self.clear_selection()
        await self.load()
        return result or {}

    async def rename(self, video_id: str, new_name: str) -> tuple[bool, str]:
        ok, message = await asyncio.to_thread(self.manager.rename_history_file, video_id, new_name)
        if ok:
            await self.load()
        return bool(ok), str(message or "")

    async def export(self, path: str) -> int:
        records = list(self.visible)
        await asyncio.to_thread(lib.write_history_csv, path, records)
        return len(records)
