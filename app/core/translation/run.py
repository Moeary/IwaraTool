"""Translating a subtitle: request after request, each handed over as soon as it is answered (blocking)."""
from __future__ import annotations

import queue
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from ...i18n import tr
from .. import openai_api
from ..cancellation import CancelToken, cancel_scope
from ..openai_api import AGAIN, Service, ServiceError
from . import Language, language
from .lines import TOOL, batches, instructions, question, translated, wanted

GIVE_UP = 2  # requests without one translated line, one after the other: the rest is likely to end the same way
AGAIN_AFTER = 3.0  # seconds to wait after a failure that may pass (a phone changing networks, a busy service)
SAMPLE = ("おはようございます。今日もいい天気ですね。",)


@dataclass
class Outcome:
    missing: int = 0  # lines with words that have no translation yet
    gave_up: bool = False  # nothing came back for one request after the other: the rest was not sent
    said: str = ""  # what the model wrote instead
    empty: int = 0  # requests in a row, up to now, without one translated line


def _unless_stopped(work: Callable[[], tuple[list[dict], str]], token: CancelToken) -> tuple[list[dict], str]:
    """``work()`` on a thread of its own: neither a stop nor the window that closes waits for a slow answer."""
    if token.cancelled:
        return [], ""
    answered: queue.Queue = queue.Queue()

    def answer() -> None:
        try:
            with cancel_scope(token):  # (after a stop it sends nothing more)
                answered.put((work(), None))
        except Exception as error:
            answered.put((None, error))

    threading.Thread(target=answer, name="translate", daemon=True).start()
    while not token.cancelled:
        try:
            result, error = answered.get(timeout=0.1)
        except queue.Empty:
            continue
        if error is not None:
            raise error
        return result
    return [], ""


def check(service: Service, model: str) -> None:
    """Raise ``ServiceError`` unless ``model`` hands the translation of a made-up line to the tool."""
    calls, said = openai_api.ask(service, model, instructions(language("")), question(SAMPLE, [0], {}), TOOL)
    if not translated(calls, [0]):
        raise ServiceError(tr(f"{model} does not hand over a translation: it may not support tool calls. Choose another one.",
                              f"{model} 没有交回译文，可能不支持工具调用，请换一个模型。",
                              f"{model} から翻訳が返りません。ツール呼び出しに対応していない可能性があります。別のモデルを選んでください。")
                           + openai_api.quoted(said))


def translate_all(service: Service, model: str, language: Language, texts: Sequence[str], done: Mapping[int, str],
                  start: int, token: CancelToken, tell: Callable[[dict[int, str]], None],
                  outcome: Outcome | None = None) -> Outcome:
    """Translate the lines ``done`` lacks, from line ``start`` on and then those before it.

    ``tell`` gets each request's lines; ``outcome`` is that of the subtitles before this one in the same run, to go on
    with.  Raises ``ServiceError``.
    """
    known = dict(done)
    outcome = outcome or Outcome()

    def ask(batch: list[int]) -> int:
        """How many of these lines are translated now."""
        calls, outcome.said = _unless_stopped(lambda: openai_api.ask(
            service, model, instructions(language), question(texts, batch, known), TOOL), token)
        found = translated(calls, batch)
        known.update(found)
        if found:
            tell(found)
        outcome.empty = 0 if found else outcome.empty + 1
        return len(found)

    for batch in batches(texts, wanted(texts, known), start):
        try:
            found = ask(batch)
        except ServiceError as error:
            if error.kind != AGAIN or token.wait(AGAIN_AFTER):
                raise
            found = ask(batch)  # once more
        if found and not token.cancelled and (left := [index for index in batch if index not in known]):
            ask(left)  # a line or two can be left out, or the answer cut off
        if token.cancelled:
            break
        if outcome.empty >= GIVE_UP:
            outcome.gave_up = True
            break
    outcome.missing += len(wanted(texts, known))
    return outcome
