"""Diagnostics and bug reports."""
from __future__ import annotations

import os
from typing import Any

from ...core import account, diagnostics
from ...logging_setup import log_file_path
from .. import host, issues
from ..registry import tool
from ..schema import flag, number, text


def facts() -> dict[str, Any]:
    return {"interface": "server" if os.environ.get("IWARATOOL_HOST") == "server" else "desktop",
            "signed_in": account.is_logged_in(host.local_manager()), "nas": host.on_nas()}


@tool("Diagnostics", """Version, settings that change behaviour, and the last warnings and errors from the log. Accounts,
      tokens and user names are already taken out.""", read_only=True,
      problems=number("How many warnings and errors.", high=100, default=20))
def get_diagnostics(problems: int) -> dict[str, Any]:
    try:
        with open(log_file_path(), encoding="utf-8", errors="replace") as handle:
            recent = diagnostics.recent_problems(handle.read(), problems) if problems else []
    except OSError:
        recent = []
    return {"summary": diagnostics.summary(**facts()).splitlines(), "recent_problems": recent}


@tool("Report a bug", """Report a bug of IwaraTool itself on its public GitHub page. First make sure it is one:
      get_diagnostics, and explain_not_downloaded for a download. Site outages, rate limits (429), private or deleted
      videos and wrong passwords are not bugs. Call it with publish=false first: it answers with the exact text and with
      similar open reports. Then publish=true posts it, if the user allowed that in Settings; otherwise give the user the
      link. Everyone can read it: describe the fault without video titles, file names or anything about the user.
      Write in English or Chinese.""", online=True, required=("title", "what_happened", "steps"),
      title=text("One line naming the fault."), what_happened=text("What was seen and what was expected."),
      steps=text("How to make it happen again, or that it happens only sometimes."),
      log_lines=text("The lines from get_diagnostics that belong to it."),
      publish=flag("Post it. false only shows the draft."),
      not_a_duplicate=flag("You read the similar reports and this one is different."))
def report_bug(title: str, what_happened: str, steps: str, log_lines: str | None, publish: bool,
               not_a_duplicate: bool) -> dict[str, Any]:
    draft = issues.draft(title, what_happened, steps, log_lines or "", facts())
    return issues.submit(draft, not_a_duplicate=not_a_duplicate) if publish else issues.show(draft)
