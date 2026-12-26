"""When Cloudflare answers in a site's place.

It does so in two ways: with a check that only a browser passes, or by turning the address away.  Either depends on
where the request comes from (the proxy node) and says nothing about the video, the account or the login.  So the
sentence for it holds no status code and none of the words that ``retry_policy`` and the subscriptions take for
"private", or for a network that will be back in a moment.
"""
from __future__ import annotations

import re
from typing import Any

from ..i18n import tr
from ..logging_setup import get_logger

logger = get_logger(__name__)

CHECK, BLOCKED = "check", "blocked"
# Its page for a refusal names it in the title; to a client it takes for a program it sends one line.
_BLOCK_PAGE = re.compile(r"<title>[^<]*\bCloudflare\b|\A\s*error code: 1\d{3}\b", re.I)


def refusal_kind(response: Any) -> str:
    """``CHECK``, ``BLOCKED``, or "" for an answer of the site itself."""
    headers = getattr(response, "headers", None) or {}
    if str(headers.get("cf-mitigated") or "").lower() == "challenge":
        return CHECK
    if response.status_code == 403 and str(headers.get("server") or "").lower() == "cloudflare":
        if _BLOCK_PAGE.search(str(getattr(response, "text", "") or "")[:4000]):
            return BLOCKED
    return ""


def refusal(response: Any, name: str) -> str:
    """What to tell when Cloudflare refused, else "".  ``name``: the site, as the user knows it.

    Reads the body of a 403, so not for a file that is being streamed.
    """
    found = refusal_kind(response)
    if not found:
        return ""
    logger.warning("Cloudflare answered for %s: %s (HTTP %s)", name, found, response.status_code)
    if found == CHECK:
        return tr(f"{name} asks for a check in a browser (Cloudflare), which the app cannot pass. "
                  "Try another proxy node, or try again later.",
                  f"{name} 要求人机验证（Cloudflare），应用内无法通过。请换一个代理节点，或稍后再试。",
                  f"{name} がブラウザーでの確認（Cloudflare）を求めており、アプリ内では通過できません。"
                  "プロキシのノードを変えるか、時間をおいて再試行してください。")
    return tr(f"{name} turns away visits from this IP address (blocked by Cloudflare). Try another proxy node.",
              f"{name} 不接受来自当前 IP 的访问（被 Cloudflare 拦截）。请换一个代理节点。",
              f"{name} は現在の IP アドレスからのアクセスを受け付けていません（Cloudflare による遮断）。"
              "プロキシのノードを変えてください。")
