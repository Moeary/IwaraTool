"""A service with OpenAI's API, at an address of the user's choice: its models, and answers through a tool.

Whatever has ``GET /models`` and ``POST /responses`` (the Responses API with function tools) below that address will do:
OpenAI itself, a gateway, a server at home.  Plain requests, no SDK.  The key goes to that address and nowhere else, and
never into the log or a message.
"""
from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

import requests

from ..i18n import tr
from ..logging_setup import get_logger
from .cancellation import token_cancelled
from .mediaserver.client import proxies_for
from .net_errors import server_hint, unreachable

logger = get_logger(__name__)

OPENAI = "https://api.openai.com/v1"
CONNECT, LISTED, ANSWERED = 15, 30, 180  # seconds to wait; a model on a machine at home takes its time

AGAIN, REFUSED = "again", "refused"  # what is wrong (``ServiceError.kind``): it may pass by itself; the key may not do this

_ENDPOINT = re.compile(r"/(?:responses|models|chat/completions)$")
# Models by their names that do something else than answer in text, and those pinned to a date.
_OTHER = re.compile(r"(?:^|[-_/.:])(?:audio|dall-e|diarize|embed\w*|image|live|moderation|realtime|rerank\w*|search|sora|"
                    r"speech|transcribe|tts|whisper)(?:$|[-_/.:\d])", re.I)
_DATED = re.compile(r"(.+)-\d{4}-\d{2}-\d{2}")
_plain: set[tuple[str, str]] = set()  # address and model that take none of the optional fields


class ServiceError(Exception):
    """Ready to show; never holds the key."""

    def __init__(self, message: str, kind: str = ""):
        super().__init__(message)
        self.kind = kind


@dataclass(frozen=True, slots=True)
class Service:
    address: str
    key: str = field(default="", repr=False)  # "": it asks for none

    @property
    def name(self) -> str:
        return urlsplit(self.address).netloc


def address_of(text: object) -> str:
    """The address the endpoints are below (``https://host/v1``), or ``""``; one of an endpoint gives it as well."""
    text = str(text or "").strip()
    if any(char.isspace() or char == "\\" for char in text) or not text.startswith(("http://", "https://")):
        return ""
    try:
        parts = urlsplit(text)
        port = parts.port
    except ValueError:
        return ""
    if not parts.hostname or "@" in parts.netloc:
        return ""
    host = f"[{parts.hostname}]" if ":" in parts.hostname else parts.hostname
    if port and port != {"http": 80, "https": 443}[parts.scheme]:
        host += f":{port}"
    return f"{parts.scheme}://{host}" + (_ENDPOINT.sub("", parts.path.rstrip("/")) or "/v1")


def server_of(text: object) -> str:
    """``https://host[:port]`` of an address, or ``""``."""
    return "/".join(address_of(text).split("/")[:3])


def _send(service: Service, method: str, path: str, timeout: float, body: dict | None = None) -> requests.Response:
    if token_cancelled():
        raise ServiceError("stopped")  # (nobody waits for the answer)
    headers = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
    if service.key:
        headers["Authorization"] = f"Bearer {service.key}"
    try:
        with requests.Session() as session:
            session.trust_env = False  # no credentials from .netrc, no proxy by surprise
            return session.request(method, service.address + path, headers=headers, json=body, allow_redirects=False,
                                   timeout=(CONNECT, timeout), proxies=proxies_for(service.address))
    except Exception as exc:
        logger.info("A request to the AI service failed: %s", type(exc).__name__)
        raise ServiceError(unreachable(service.name, exc, hint=server_hint()), AGAIN) from None


def _answer(service: Service, response: requests.Response) -> Any:
    """What it answered, unless that says no."""
    try:
        data = response.json()
    except ValueError:
        data = None
    if response.status_code < 300 and data and not (isinstance(data, dict) and data.get("error")):
        return data
    logger.info("The AI service answered HTTP %s to %s", response.status_code, urlsplit(response.url).path)
    raise _refused(service, response.status_code, data)


def _words(service: Service, data: Any) -> tuple[str, str]:
    """The service's own words for what is wrong, without the key, and its code for it."""
    error = data.get("error") or data if isinstance(data, dict) else {}
    if not isinstance(error, dict):
        error = {"message": error}
    said = " ".join(str(error.get("message") or error.get("detail") or "").split())
    if service.key:
        said = said.replace(service.key, "…")
    return re.sub(r"\bsk-[\w*.\-]{4,}", "sk-…", said)[:300], str(error.get("code") or error.get("type") or "")


def quoted(said: str) -> str:
    """The other side's words, after a sentence of ours."""
    return tr(f" It says: {said}", f"对方说明：{said}", f"応答：{said}") if said else ""


def _refused(service: Service, status: int, data: Any) -> ServiceError:
    name, kind = service.name, ""
    said, code = _words(service, data)
    if status == 403 or "missing scope" in said.lower():  # (OpenAI answers 401 to a key limited to other things)
        kind = REFUSED
        text = tr(f"{name} refused access.", f"{name} 拒绝了访问。", f"{name} にアクセスを拒否されました。")
    elif status == 401:
        text = tr(f"{name} does not accept this API key.", f"{name} 不接受这个 API 密钥。",
                  f"この API キーは {name} に受け付けられませんでした。") if service.key else tr(
            f"{name} asks for an API key.", f"{name} 需要 API 密钥。", f"{name} には API キーが必要です。")
    elif status == 404 and "model" in f"{code} {said}".lower():
        text = tr(f"{name} does not have this model.", f"{name} 没有这个模型。", f"{name} にこのモデルはありません。")
    elif status == 404:
        text = tr(f"Nothing answers at this address of {name}. It usually ends in /v1.",
                  f"{name} 的这个地址上没有接口，地址通常以 /v1 结尾。",
                  f"{name} のこのアドレスに API がありません。通常は /v1 で終わります。")
    elif status == 429 and code == "insufficient_quota":
        text = tr(f"The account at {name} has no credit left.", f"{name} 的账号额度已用完。",
                  f"{name} のアカウントの残高がありません。")
    elif status == 429:
        kind = AGAIN
        text = tr(f"Too many requests to {name} right now. Continue in a few minutes.",
                  f"对 {name} 的请求过多，请过几分钟再继续。", f"{name} へのリクエストが多すぎます。数分後に続けてください。")
    elif status >= 500:
        kind = AGAIN
        text = tr(f"{name} is busy or has a problem. Continue later.", f"{name} 繁忙或出现故障，请稍后再继续。",
                  f"{name} が混雑しているか、問題が起きています。後で続けてください。")
    elif 300 <= status < 400:
        text = tr("The server redirected the request; check its address (http or https?).",
                  "服务器重定向了请求，请检查地址（http 还是 https？）。",
                  "サーバーがリダイレクトしました。アドレス（http か https か）を確認してください。")
    elif status < 300 and not said:
        text = tr(f"{name} does not answer the way OpenAI's API does. Check the address.",
                  f"{name} 的回答不是 OpenAI 接口的格式，请检查地址。",
                  f"{name} の応答は OpenAI の API の形式ではありません。アドレスを確認してください。")
    else:
        text = tr(f"{name} did not take the request.", f"{name} 未接受这次请求。", f"{name} がリクエストを受け付けませんでした。")
    return ServiceError(text + quoted(said), kind)


def _writes(row: Mapping) -> bool:
    """Whether a listed model answers in text and takes tools, as far as the list tells (OpenRouter's does)."""
    kinds, takes = row.get("architecture"), row.get("supported_parameters")
    outputs = kinds.get("output_modalities") if isinstance(kinds, dict) else None
    return (not isinstance(outputs, list) or "text" in outputs) and (not isinstance(takes, list) or "tools" in takes)


def models(service: Service) -> list[str]:
    """The names of its models, without those that plainly do something else (speech, pictures …); none when the service
    offers no list.  Raises ``ServiceError``."""
    response = _send(service, "GET", "/models", LISTED)
    if response.status_code in (404, 405, 501):
        return []
    data = _answer(service, response)
    rows = (data.get("data") or data.get("models")) if isinstance(data, dict) else data
    names = {str(row["id"]) for row in rows if isinstance(row, dict) and row.get("id") and _writes(row)} \
        if isinstance(rows, list) else set()
    fitting = {name for name in names if not _OTHER.search(name)} or names
    dated = {name for name in fitting if (match := _DATED.fullmatch(name)) and match[1] in fitting}
    return sorted(fitting - dated, key=str.lower)


def ask(service: Service, model: str, instructions: str, text: str, tool: Mapping[str, Any]) -> tuple[list[dict], str]:
    """Have ``model`` hand its answer to ``tool`` (``name``, ``description``, ``parameters``).

    Returns the arguments of its calls, and what it said beside them.  Raises ``ServiceError``.
    """
    target = (service.address, model)
    openai = f".{urlsplit(service.address).hostname}".endswith(".api.openai.com")

    def send(plain: bool) -> requests.Response:
        function = {"type": "function", **tool, **({} if plain else {"strict": True})}
        return _send(service, "POST", "/responses", ANSWERED, {
            "model": model, "instructions": instructions, "tools": [function],
            "input": [{"type": "message", "role": "user", "content": [{"type": "input_text", "text": text}]}],
            **({} if plain else {"tool_choice": "required"}),
            # OpenAI would keep the text for a while otherwise.
            **({} if plain and not openai else {"store": False})})

    response = send(target in _plain)
    if response.status_code in (400, 422) and target not in _plain:
        plain = send(True)  # not every service knows the optional fields
        if plain.ok:
            _plain.add(target)
            response = plain
    data = _answer(service, response)
    calls: list[dict] = []
    said: list[str] = []
    for item in (data.get("output") if isinstance(data, dict) else None) or ():
        if not isinstance(item, dict):
            continue
        if item.get("type") == "function_call":
            calls += _arguments(item.get("arguments"))
        elif item.get("type") == "message":
            said += [str(part.get("text") or part.get("refusal") or "") for part in item.get("content") or ()
                     if isinstance(part, dict)]
    return calls, " ".join(" ".join(said).split())[:300]


def _arguments(value: Any) -> list[dict]:
    """The arguments of one call; none when they were cut off."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return []
    return [value] if isinstance(value, dict) else []
