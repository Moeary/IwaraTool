"""Signing in for the user."""
from __future__ import annotations

from typing import Any

from ...core import account
from ...core.diagnostics import redact
from .. import host
from ..registry import tool
from ..schema import ToolError, text

SITES = ("iwara", "hanime1", "asmr", "dlsite", "jellyfin", "emby")


@tool("Sign in", """Sign in to a site. Leave username and password out to use what the app has saved: that is the
      normal way. Pass them only when the user gave them to you for this. The answer never contains a password
      or token. On a NAS server only iwara can be signed in from here.""", online=True,
      site=text("Which site.", choices=SITES, default="iwara"),
      username=text("User name (or e-mail for Iwara)."), password=text("Password."))
def sign_in(site: str, username: str | None, password: str | None) -> dict[str, Any]:
    if bool(username) != bool(password):
        raise ToolError("Give both username and password, or neither to use the saved sign-in.")
    if site != "iwara":
        others = host.accounts()
        if others is None:
            raise ToolError(f"{site} sign-ins belong to each browser tab on a server; only iwara can be signed in here.")
        return others.sign_in(site, username or "", password or "")
    manager = host.local_manager()
    if username and password:
        ok, message = account.login(manager, username, password)
    else:
        if account.is_logged_in(manager) and manager._api_call("validate_auth"):
            return {"site": site, "signed_in": True, "note": "Was signed in already."}
        if account.saved_credentials() is None and not account.is_logged_in(manager):
            raise ToolError("No Iwara sign-in is saved. Ask the user to sign in once in Settings → Iwara.")
        ok, message = account.restore_login(manager), ""
    if not ok:
        raise ToolError("Iwara refused the sign-in" + (f": {redact(message)}" if message else
                        ". The saved password may have changed; ask the user to sign in again."))
    return {"site": site, "signed_in": True}
