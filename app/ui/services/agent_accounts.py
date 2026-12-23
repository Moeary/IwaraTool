"""The desktop window's site sign-ins, for agents (``app/mcp/host.py``).

ASMR.one, Hanime1, DLsite Play, Jellyfin and Emby accounts belong to the window and live on
its event loop; a tool runs on a thread of its own and waits for the answer.
"""
from __future__ import annotations

from typing import Any

from ...core import asmr, dlsite, hanime1, mediaserver
from ...core.diagnostics import redact
from ...mcp.schema import ToolError
from ..stores.app_state import mounted_shell

WAIT_SECONDS = 60
_OWN_PAGE = {hanime1.SOURCE: "Hanime1", dlsite.SOURCE: "DLsite Play"}  # signed in to on the site's own page


class WindowAccounts:
    @staticmethod
    def _shell() -> Any:
        shell = mounted_shell()
        if shell is None:
            raise ToolError("The window is not ready yet. Try again in a moment.")
        return shell

    @staticmethod
    def _sessions(shell) -> dict[str, Any]:
        found = {}
        if hanime1.enabled():
            found[hanime1.SOURCE] = shell.hanime_account
        if asmr.enabled():
            found[asmr.SOURCE] = shell.asmr_account
        if dlsite.enabled():
            found[dlsite.SOURCE] = shell.dlsite_account
        for kind in mediaserver.KINDS:
            if mediaserver.enabled(kind) and mediaserver.server(kind):
                found[kind] = shell.media_accounts[kind]
        return found

    def describe(self) -> list[dict[str, Any]]:
        shell = mounted_shell()
        if shell is None:
            return []
        return [{"site": site, "signed_in": session.signed_in} for site, session in self._sessions(shell).items()]

    def sign_in(self, site: str, username: str, password: str) -> dict[str, Any]:
        shell = self._shell()
        session = self._sessions(shell).get(site)
        if session is None:
            raise ToolError(f"{site} is turned off in Settings, or its server address is missing.")
        if session.signed_in and not username:
            return {"site": site, "signed_in": True, "note": "Was signed in already."}
        if username and site in _OWN_PAGE:
            raise ToolError(f"{_OWN_PAGE[site]} has no password sign-in here: the user signs in once in "
                            f"Settings → {_OWN_PAGE[site]}.")
        if site == hanime1.SOURCE and not shell.state.hanime:
            raise ToolError("The saved Hanime1 sign-in is used when the window shows that site. Ask the user to switch to it.")
        future = shell.page.run_task(self._sign_in, session, site, username, password)
        try:
            done = future.result(WAIT_SECONDS)
        except TimeoutError as exc:
            raise ToolError(f"{site} did not answer in time.") from exc
        if not (done and session.signed_in):  # a refused password leaves the last account signed in
            reason = redact(session.state.error)
            raise ToolError(f"Not signed in to {site}" + (f": {reason}" if reason else
                            ". Try again in a moment, or check the user name and password." if username else
                            ". No sign-in is saved; ask the user to sign in once in Settings."))
        return {"site": site, "signed_in": True}

    @staticmethod
    async def _sign_in(session, site: str, username: str, password: str) -> bool:
        if username:
            # Kept like a sign-in made by hand: only when the last one was.
            return bool(await session.sign_in(username, password, bool(session.state.remembered)))
        if site == hanime1.SOURCE:
            await session.restore(retry=True)
        else:
            session._tried = False
            await session.restore()
        return True
