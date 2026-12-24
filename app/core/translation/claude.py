"""The requests to Claude, through Anthropic's own SDK, with the listener's API key.

The SDK is large: it is imported on the worker thread that checks a key or sends lines, never before.
"""
from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass

from ...i18n import tr
from ...logging_setup import get_logger
from ..cancellation import CancelToken
from ..hanime1.network import connection_hint, page_proxies
from . import MODELS, Language, Model, TranslationError
from .lines import Answer, instructions, question, tokens

logger = get_logger(__name__)

API = "https://api.anthropic.com"
MAX_TOKENS = 16_000  # thinking included; a request's lines take about a third of it
SILENCE = 120  # seconds without a sign of life: the API sends one every 30 at most
FALLBACK_BETA = "server-side-fallback-2026-07-01"

STOPPED, REFUSED = "stopped", "refusal"  # why an answer ended
KEY, CONNECTION = "key", "connection"  # what is wrong (``TranslationError.kind``)

# What the chosen model declines may be answered by another of Anthropic's, at that one's price.
_OTHER_PRICES = (("claude-opus-5-5", 4, 20), ("claude-opus", 5, 25), ("claude-sonnet-5", 2, 10), ("claude-sonnet", 3, 15))


@dataclass
class Usage:
    """What the requests so far took."""

    tokens_in: int = 0
    tokens_out: int = 0
    dollars: float = 0.0

    def add(self, model: Model, tokens_in: int, tokens_out: int, by: str = "") -> None:
        """``by``: the model that answered, when it may be another."""
        price_in, price_out = model.price_in, model.price_out
        if by and not by.startswith(model.id):
            price_in, price_out = next(
                ((item.price_in, item.price_out) for item in MODELS if by.startswith(item.id)),
                next((prices for name, *prices in _OTHER_PRICES if by.startswith(name)), (price_in, price_out)))
        self.tokens_in += tokens_in
        self.tokens_out += tokens_out
        self.dollars += (tokens_in * price_in + tokens_out * price_out) / 1_000_000


def _client(key: str):
    try:
        import anthropic
    except Exception:
        logger.warning("The Anthropic SDK did not load", exc_info=True)
        raise TranslationError(tr("This build cannot translate: a part of it did not load.",
                                  "此版本无法翻译：所需组件未能载入。",
                                  "このビルドでは翻訳できません。必要な部品を読み込めませんでした。")) from None
    import ssl

    from requests.certs import where

    proxy = page_proxies(API).get("https") or None
    if proxy and "://" not in proxy:
        proxy = "http://" + proxy
    timeout = anthropic.Timeout(SILENCE, connect=15)
    # The certificates every other request of the app trusts: an Android package has no system file with them.
    http = anthropic.DefaultHttpxClient(proxy=proxy, trust_env=False, timeout=timeout,
                                        verify=ssl.create_default_context(cafile=where()))
    # All given here: nothing is taken from variables another program set (ANTHROPIC_BASE_URL and the like).
    return anthropic.Anthropic(api_key=key, base_url=API, open_telemetry=False, http_client=http, timeout=timeout)


@contextmanager
def _explaining(key: str) -> Iterator[None]:
    """What goes wrong in the block is raised as a ``TranslationError``."""
    try:
        yield
    except TranslationError:
        raise
    except Exception as exc:
        logger.info("A request to Claude failed: %s %s %s", type(exc).__name__, getattr(exc, "status_code", ""),
                    getattr(exc, "request_id", None) or "")
        raise _explained(exc, key) from None  # (the original's request holds the key)


@contextmanager
def connected(key: str) -> Iterator:
    """A client for the block."""
    with _explaining(key):
        client = _client(key)
    try:
        yield client
    finally:
        client.close()


def check_key(key: str) -> None:
    """Raise unless the API takes the key.  Costs nothing and sends no text."""
    with connected(key) as client, _explaining(key):
        client.models.list(limit=1)


def _explained(exc: Exception, key: str) -> TranslationError:
    status = int(getattr(exc, "status_code", 0) or 0)
    said = str(getattr(exc, "api_message", "") or "").replace(key, "…").strip()[:300]
    said = f" ({said})" if said else ""
    if status == 401:
        return TranslationError(tr("Anthropic does not accept this API key.", "Anthropic 不接受这个 API 密钥。",
                                   "この API キーは Anthropic に受け付けられませんでした。") + said, KEY)
    if status == 403:
        return TranslationError(tr(
            "Anthropic refused access: the key may lack the permission, or the service is not offered where this "
            "connection comes from.", "Anthropic 拒绝访问：密钥可能没有权限，或当前网络所在地区不提供此服务。",
            "Anthropic にアクセスを拒否されました。キーに権限がないか、接続元の地域では提供されていません。") + said)
    if status == 404:
        return TranslationError(tr("This key cannot use the model chosen. Choose another one.",
                                   "这个密钥不能使用所选模型，请换一个。",
                                   "このキーでは選択したモデルを使えません。別のモデルを選んでください。") + said)
    if status == 429:
        return TranslationError(tr("Too many requests for this key right now. Continue in a few minutes.",
                                   "这个密钥当前的请求过多，请过几分钟再继续。",
                                   "このキーのリクエストが多すぎます。数分後に続けてください。") + said)
    if status >= 500:
        return TranslationError(tr("Anthropic's service is busy or has a problem. Continue later.",
                                   "Anthropic 的服务繁忙或出现故障，请稍后再继续。",
                                   "Anthropic のサービスが混雑しているか、問題が起きています。後で続けてください。") + said)
    if status:
        return TranslationError(tr("Anthropic did not take the request.", "Anthropic 未接受这次请求。",
                                   "Anthropic がリクエストを受け付けませんでした。") + said)
    return TranslationError(tr("Could not reach Anthropic.", "无法连接 Anthropic。", "Anthropic に接続できませんでした。")
                            + " " + connection_hint(), CONNECTION)


def translate(client, model: Model, language: Language, texts: Sequence[str], batch: Sequence[int],
              done: Mapping[int, str], answer: Answer, usage: Usage, token: CancelToken) -> str:
    """Send ``batch`` and read the lines into ``answer`` as they come; returns why the answer ended."""
    options = {"fallbacks": "default", "betas": [FALLBACK_BETA]} if model.fallback else {}
    asked, said = 0, ""
    with _explaining(client.api_key), client.beta.messages.stream(
            model=model.id, max_tokens=MAX_TOKENS, system=instructions(language), output_config={"effort": "low"},
            messages=[{"role": "user", "content": question(texts, batch, done)}], **options) as stream:
        for event in stream:
            if event.type == "message_start":
                asked = event.message.usage.input_tokens
            elif event.type == "content_block_delta" and event.delta.type == "text_delta":
                said += event.delta.text
                answer.feed(event.delta.text)
            if token.cancelled:
                usage.add(model, asked, round(tokens(said)))  # the bill's own numbers come at the end only
                return STOPPED
        message = stream.get_final_message()
    attempts = [item for item in message.usage.iterations or () if item.type in ("message", "fallback_message")]
    for item in attempts or [message.usage]:  # each at the price of the model that made it
        usage.add(model, item.input_tokens, item.output_tokens, str(getattr(item, "model", "") or ""))
    if message.stop_reason == REFUSED:
        answer.found.clear()  # no model answered: what came before is not to be used
    elif message.stop_reason == "end_turn":
        answer.end()
    return str(message.stop_reason or "")
