"""The Android build registers this service in scripts/tools/flet_build.py."""
from flet.controls.base_control import control
from flet.controls.services.service import Service

from ...i18n import current_language


@control("HanimeLogin")
class HanimeLogin(Service):
    async def open(self) -> str:
        return await self._invoke_method("open", {"lang": current_language()}, timeout=900) or ""
