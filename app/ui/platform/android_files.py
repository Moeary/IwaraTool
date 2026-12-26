"""A work's files that Android shows or hands on (packaged app only; ``scripts/tools/android/WorkFiles.kt``)."""
from __future__ import annotations

from itertools import count

from flet.controls.base_control import control
from flet.controls.services.service import Service

LOCKED = -1  # the PDF asks for a password
_viewers = count(1)


@control("AndroidFiles")
class AndroidFiles(Service):
    """One PDF per instance: Android draws its pages in a process of its own."""

    def init(self) -> None:
        super().init()
        self._viewer = next(_viewers)

    async def open_pdf(self, path: str) -> int:
        """How many pages the file has; 0 when it cannot be read, ``LOCKED``."""
        return int(await self._invoke_method("open_pdf", {"viewer": self._viewer, "path": path}, timeout=60) or 0)

    async def pdf_page(self, index: int) -> bytes:
        """The page as a JPEG; empty when it cannot be drawn."""
        return bytes(await self._invoke_method("pdf_page", {"viewer": self._viewer, "index": index}, timeout=60) or b"")

    async def close_pdf(self) -> None:
        await self._invoke_method("close_pdf", {"viewer": self._viewer})

    async def open_with(self, path: str, name: str, mime: str) -> bool:
        """Open the file in another app; False when none takes this type."""
        return bool(await self._invoke_method("open_with", {"path": path, "name": name, "type": mime}, timeout=120))
