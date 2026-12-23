"""The Android build registers these services in scripts/tools/flet_build.py (site_login.dart)."""
from flet.controls.base_control import control
from flet.controls.services.service import Service

from ...i18n import current_language


@control("SiteLogin")
class SiteLogin(Service):
    async def open(self, site: str) -> str:
        return await self._invoke_method("open", {"lang": current_language(), "site": site}, timeout=900) or ""


@control("AppWindow")
class AppWindow(Service):
    async def set_private(self, on: bool) -> bool:
        """Privacy mode: no picture of the app in Android's recent apps (older Android: no screenshots either)."""
        return bool(await self._invoke_method("set_private", {"on": bool(on)}))
