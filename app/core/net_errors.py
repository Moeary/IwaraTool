"""Why a site or a server could not be reached, in a sentence.

What ``requests`` (or curl, under it) says of a failed connection names pools, sockets and retries, and the address
with its query (which may be signed).  Nobody should have to read that: only the kind of failure is told, and what
to look at.  The error's own words belong in the log.
"""
from __future__ import annotations

import re

from requests import exceptions as failed

from ..i18n import tr

PROXY, NO_ADDRESS, REFUSED, NO_WAY, TIMEOUT, CUT_OFF, CERTIFICATE, INSECURE = (
    "proxy", "address", "refused", "way", "timeout", "cut", "certificate", "tls")

# What the error says, in lower case → its kind.  The first that fits counts: a refused proxy is the proxy's failure.
# (Windows words its errors in the system's language, after the number.)
_SIGNS = (
    (PROXY, ("proxyerror", "to proxy", "proxy url", "tunnel connection", "socks proxy", "socks support",
             "over proxy", "resolve proxy", "proxy connect")),
    (NO_ADDRESS, ("nameresolution", "failed to resolve", "getaddrinfo", "gaierror", "name resolution", "nodename nor",
                  "name or service", "no address associated", "could not resolve host")),
    (REFUSED, ("connection refused", "connectionrefused", "actively refused", "winerror 10061",
               "not connect to server", "couldn't connect to server")),
    (NO_WAY, ("network is unreachable", "network is down", "no route to host", "host is down", "requested address",
              "winerror 10049", "winerror 10050", "winerror 10051", "winerror 10065")),
    (TIMEOUT, ("timed out", "timeout", "winerror 10060")),
    (CUT_OFF, ("connection reset", "connectionreset", "reset by peer", "connection aborted", "connectionaborted",
               "remotedisconnected", "closed connection", "connection broken", "broken pipe", "brokenpipe",
               "incompleteread", "incomplete read", "eof occurred", "unexpected_eof", "winerror 10053",
               "winerror 10054", "empty reply from server", "closed abruptly", "recv failure", "send failure",
               "not closed cleanly", "transfer closed")),
    (CERTIFICATE, ("certificate verify failed", "certificate_verify_failed", "sslcert", "certificateerror",
                   "ssl certificate", "certificate subject name")),
    (INSECURE, ("sslerror", "ssl:")),
)
# "HTTP 504: gateway timeout", "504 Server Error: Gateway Timeout for url": it was reached, and said no.
_ANSWERED = re.compile(r"\bhttp \d{3}\b|\b\d{3} (?:client|server) error\b")


def _said(error: BaseException | str | None) -> str:
    """An exception with its causes: a library's own error may say no more than "Connection error."."""
    if not isinstance(error, BaseException):
        return str(error or "")
    chain: list[BaseException] = []
    while error is not None and error not in chain and len(chain) < 5:
        chain.append(error)
        error = error.__cause__
    return " ".join(f"{type(one).__name__}: {one}" for one in chain)


def kind(error: BaseException | str | None) -> str:
    """What went wrong with the connection; ``""`` when the error does not say, or is about something else."""
    text = re.sub(r"with url: \S+", "", _said(error)).lower()  # a path may hold any of the words above
    if _ANSWERED.search(text):
        return ""
    return next((found for found, signs in _SIGNS if any(sign in text for sign in signs)), "")


def failed_connection(error: BaseException | str | None) -> bool:
    """The error is about the connection, not an answer that says no."""
    return bool(kind(error)) or isinstance(error, (failed.ConnectionError, failed.Timeout, failed.ChunkedEncodingError,
                                                   ConnectionError))


def _reason(found: str) -> str:
    return {
        PROXY: tr("the proxy did not get through", "代理未能连通", "プロキシを通れませんでした"),
        NO_ADDRESS: tr("no network, or its address is unknown", "没有网络，或域名解析失败",
                       "ネットワークがないか、アドレスが見つかりません"),
        REFUSED: tr("nothing answers at this address", "该地址没有服务响应", "このアドレスで応答するものがありません"),
        NO_WAY: tr("this network does not lead there", "当前网络到不了那里", "このネットワークからは届きません"),
        TIMEOUT: tr("no answer in time", "等待超时", "時間内に応答がありません"),
        CUT_OFF: tr("the connection was cut off", "连接中途断开", "接続が途中で切れました"),
        CERTIFICATE: tr("its certificate is not trusted", "证书不受信任", "証明書を信頼できません"),
        INSECURE: tr("no secure connection", "无法建立安全连接", "安全な接続を確立できません"),
    }.get(found, "")


def network_hint() -> str:
    return tr("Check your network or proxy settings.", "请检查网络或代理设置。",
              "ネットワークまたはプロキシ設定を確認してください。")


def server_hint() -> str:
    """For a server of the user's own, whose address they entered."""
    return tr("Check the address, your network or the proxy settings.", "请检查地址、网络或代理设置。",
              "アドレス、ネットワーク、プロキシ設定を確認してください。")


def _opening(name: str) -> str:
    return tr(f"Could not reach {name}", f"无法连接 {name}", f"{name} に接続できません")


def says_unreachable(text: str, name: str) -> bool:
    """``text`` is what ``unreachable(name)`` says (in the language in use), not another error."""
    return text.startswith(_opening(name))


def unreachable(name: str, error: BaseException | str | None = None, *, hint: str = "") -> str:
    """``name``: the site or server, as the user knows it.  ``hint``: what to look at, when not the network."""
    why = _reason(kind(error))
    if not why and isinstance(error, (failed.InvalidURL, failed.InvalidSchema, failed.MissingSchema)):
        return tr(f"The address of {name} is not valid.", f"{name} 的地址格式不正确。", f"{name} のアドレスの形式が正しくありません。")
    if not why and isinstance(error, BaseException):
        why = type(error).__name__  # it does not say: this much for whoever reads a report
    why = tr(f" ({why})", f"（{why}）", f"（{why}）") if why else ""
    return _opening(name) + why + tr(". ", "。", "。") + (hint or network_hint())


def plain(name: str, error: BaseException | str) -> str:
    """The sentence for a failed connection; any other error in its own words."""
    return unreachable(name, error) if failed_connection(error) else str(error)
