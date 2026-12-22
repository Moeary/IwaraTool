"""Bug reports on the project's public GitHub page, written by an agent.

A draft goes through ``diagnostics.redact`` first and is only posted when the
user allowed it in Settings: with the GitHub token saved there, else with the
``gh`` program the user signed in to.  Without either, the draft comes with a
link that opens GitHub's form filled in.  A few posts a day at most, never the
same fault twice, and similar reports are shown before anything is posted.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import threading
import time
import unicodedata
from dataclasses import dataclass
from typing import Any

import requests

from ..config import app_config
from ..core import diagnostics
from ..core.tools import ffmpeg
from ..logging_setup import get_logger
from ..presentation.settings import groups
from ..version import __version__
from . import access
from .schema import ToolError

logger = get_logger(__name__)

REPOSITORY = groups.REPOSITORY_URL.removeprefix("https://github.com/")
API = f"https://api.github.com/repos/{REPOSITORY}/issues"
PER_DAY = 3
DAY = 24 * 3600
KEPT = 50
TITLE_LIMIT, TEXT_LIMIT, LOG_LIMIT = 120, 4000, 4000
LINK_LIMIT = 6000  # longer addresses are refused by GitHub or cut by browsers
SIMILAR = 0.4

_posting = threading.Lock()


@dataclass(frozen=True)
class Draft:
    title: str
    what: str
    steps: str
    logs: str
    summary: str
    platform: str

    @property
    def body(self) -> str:
        parts = [f"### 版本 / Version\n\n{__version__}", f"### 平台 / Platform\n\n{self.platform}",
                 f"### 发生了什么 / What happened\n\n{self.what}",
                 f"### 复现步骤 / Steps to reproduce\n\n{self.steps}",
                 f"### 诊断信息 / Diagnostics\n\n{_fenced(self.summary)}"]
        if self.logs:
            parts.append(f"### 日志 / Logs\n\n{_fenced(self.logs)}")
        parts.append("<sub>由用户允许的 AI 助手通过 IwaraTool 的 MCP 接口提交 · "
                     "Sent by an AI agent the user allowed, through IwaraTool's MCP interface</sub>")
        return "\n\n".join(parts)

    @property
    def key(self) -> str:
        return hashlib.sha256(" ".join(sorted(_words(self.title))).encode("utf-8")).hexdigest()[:16]

    @property
    def link(self) -> str:
        """GitHub's own form, filled in (without the parts that do not fit an address)."""
        fields = {"title": self.title, "version": __version__, "platform": self.platform, "what": self.what,
                  "steps": self.steps, "diagnostics": self.summary, "logs": self.logs}
        for dropped in ("", "logs", "diagnostics", "steps", "what"):
            fields.pop(dropped, None)
            url = groups.new_issue_url("bug_report.yml", **fields)
            if len(url) <= LINK_LIMIT:
                break
        return url


def _fenced(value: str) -> str:
    return "```text\n" + value.replace("```", "'''") + "\n```"


def _clean(value: str, limit: int) -> str:
    value = diagnostics.redact(str(value or "")).strip()
    value = re.sub(r"(?<![\w`])@(?=\w)", "@\u200b", value)  # never notify somebody by accident
    return value if len(value) <= limit else value[:limit - 1] + "…"


def _words(value: str) -> set[str]:
    """Words, and pairs of characters for Chinese and Japanese."""
    found: set[str] = set()
    for word in re.findall(r"\w+", unicodedata.normalize("NFKC", value).casefold()):
        if word.isascii():
            found.add(word) if len(word) > 1 else None
        else:
            found.update(word[i:i + 2] for i in range(max(1, len(word) - 1)))
    return found


def draft(title: str, what: str, steps: str, logs: str, facts: dict[str, Any]) -> Draft:
    title = _clean(" ".join(title.split()), TITLE_LIMIT)
    what, steps = _clean(what, TEXT_LIMIT), _clean(steps, TEXT_LIMIT)
    if len(_words(title)) < 2 or not what or not steps:
        raise ToolError("Give a title that names the fault, what happened, and the steps.")
    summary = diagnostics.summary(**facts)
    os_line = next((line[4:] for line in summary.splitlines() if line.startswith("OS: ")), "")
    return Draft(title, what, steps, _clean(logs, LOG_LIMIT), summary, f"{facts.get('interface', '')} · {os_line}".strip(" ·"))


def _proxies() -> dict[str, str] | None:
    if app_config.api_proxy_enabled and app_config.api_proxy_url:
        return {"http": app_config.api_proxy_url, "https": app_config.api_proxy_url}
    return None


def _headers(token: str = "") -> dict[str, str]:
    return {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": f"IwaraTool/{__version__}", **({"Authorization": f"Bearer {token}"} if token else {})}


def recent_reports() -> list[dict[str, Any]]:
    """The project's latest reports; read whole and compared here, so nothing is sent before posting."""
    answer = requests.get(API, params={"state": "all", "sort": "updated", "per_page": 60}, headers=_headers(),
                          proxies=_proxies(), timeout=20)
    answer.raise_for_status()
    return [{"number": i["number"], "title": i["title"], "state": i["state"], "url": i["html_url"]}
            for i in answer.json() if "pull_request" not in i]


def similar(title: str, reports: list[dict[str, Any]]) -> list[dict[str, Any]]:
    words = _words(title)

    def score(report: dict[str, Any]) -> float:
        other = _words(report["title"])
        return len(words & other) / max(1, min(len(words), len(other))) if other else 0.0

    ranked = sorted(((score(r), r) for r in reports), key=lambda pair: -pair[0])
    return [report for value, report in ranked if value >= SIMILAR][:5]


def show(found: Draft) -> dict[str, Any]:
    out: dict[str, Any] = {"published": False, "title": found.title, "body": found.body, "link": found.link}
    try:
        reports = recent_reports()
        out["similar"] = similar(found.title, reports)
        out["open_reports"] = [{"number": r["number"], "title": r["title"]} for r in reports if r["state"] == "open"][:30]
    except Exception as exc:
        out["similar_error"] = diagnostics.redact(str(exc))
    out["next"] = ("Read it once more, then call again with publish=true." if app_config.mcp_issue_reports else
                   "The user has not allowed posting (Settings → System → AI agents). Give them the link: "
                   "it opens the report filled in.")
    return out


def _sent() -> list[dict[str, Any]]:
    return [r for r in access.load("reports", []) or [] if isinstance(r, dict)]


def submit(found: Draft, *, not_a_duplicate: bool) -> dict[str, Any]:
    if not app_config.mcp_issue_reports:
        return show(found)
    with _posting:
        sent = _sent()
        same = next((r for r in sent if r.get("key") == found.key), None)
        if same is not None:
            return {"published": False, "already_reported": same.get("url"), "note": "This fault was reported from here before."}
        if sum(1 for r in sent if float(r.get("time", 0)) > time.time() - DAY) >= PER_DAY:
            raise ToolError(f"{PER_DAY} reports were posted in the last 24 hours. Keep the others for later, or give the "
                            "user the link from publish=false.")
        if not not_a_duplicate:
            try:
                alike = similar(found.title, recent_reports())
            except Exception as exc:
                raise ToolError(f"Could not read the existing reports, so nothing was posted: {diagnostics.redact(str(exc))}") from exc
            if alike:
                return {"published": False, "similar": alike,
                        "next": "Read these. If yours is another fault, call again with not_a_duplicate=true."}
        if not (access.enabled() and app_config.mcp_issue_reports):  # turned off while this waited
            return {"published": False, "link": found.link, "next": "The user has just turned posting off. Give them the link."}
        url = _post(found)
        access.save("reports", [*sent, {"time": int(time.time()), "key": found.key, "url": url}][-KEPT:])
        logger.info("An agent posted a bug report: %s", url)
        return {"published": True, "url": url}


def find_gh() -> str:
    """The ``gh`` program; a window started from the desktop does not have the terminal's PATH."""
    found = shutil.which("gh")
    if found:
        return found
    places = [*ffmpeg.candidate_locations(), r"C:\Program Files\GitHub CLI"]
    return next((str(p) for p in (ffmpeg.program_at(place, "gh") for place in places) if p), "")


def _post(found: Draft) -> str:
    payload = {"title": found.title, "body": found.body, "labels": ["bug"]}  # GitHub drops labels others may not set
    token = access.github_token()
    if token:
        answer = requests.post(API, json=payload, headers=_headers(token), proxies=_proxies(), timeout=30)
        if answer.status_code in (401, 403, 404):
            raise ToolError("GitHub refused the token saved in Settings. It must be allowed to open issues in public "
                            f"repositories. Give the user this link instead: {found.link}")
        answer.raise_for_status()
        return str(answer.json()["html_url"])
    program = find_gh()
    if not program:
        raise ToolError("No GitHub access: the user can save a GitHub token in Settings → System → AI agents, or install "
                        f"and sign in to gh. Until then give them this link: {found.link}")
    environment = dict(os.environ, GH_PROMPT_DISABLED="1", GH_NO_UPDATE_NOTIFIER="1")
    if _proxies():
        environment["HTTPS_PROXY"] = app_config.api_proxy_url
    done = subprocess.run([program, "api", f"repos/{REPOSITORY}/issues", "--method", "POST", "--input", "-"],
                          input=json.dumps(payload), capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=60, env=environment, **ffmpeg.subprocess_flags())
    if done.returncode:
        raise ToolError(f"gh could not post the report: {diagnostics.redact(done.stderr.strip())[:300]}. "
                        f"Give the user this link instead: {found.link}")
    return str(json.loads(done.stdout)["html_url"])
