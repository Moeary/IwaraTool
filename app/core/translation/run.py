"""Translating a subtitle: request after request, each handed over as soon as it is answered (blocking)."""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field

from ..cancellation import CancelToken
from . import Language, Model, TranslationError, claude
from .claude import CONNECTION, REFUSED, STOPPED, Usage
from .lines import Answer, batches, wanted

GIVE_UP = 2  # requests declined one after the other: the rest is likely to be as well
AGAIN_AFTER = 3.0  # seconds to wait when the connection broke off (a phone changing networks)


@dataclass
class Outcome:
    missing: int = 0  # lines with words that have no translation yet
    declined: int = 0  # lines the model would not translate
    gave_up: bool = False  # it declined one request after the other: the rest was not sent
    usage: Usage = field(default_factory=Usage)


def translate_all(client, model: Model, language: Language, texts: Sequence[str], done: Mapping[int, str], start: int,
                  token: CancelToken, tell: Callable[[dict[int, str], Usage], None]) -> Outcome:
    """Translate the lines ``done`` lacks, from line ``start`` on and then those before it.

    ``tell`` gets each request's lines, also those that came before it failed: they are paid for.  Raises
    ``TranslationError``.
    """
    known = dict(done)
    outcome = Outcome()

    def ask(batch: list[int]) -> str:
        answer = Answer(batch)
        try:
            return claude.translate(client, model, language, texts, batch, known, answer, outcome.usage, token)
        finally:
            known.update(answer.found)
            tell(dict(answer.found), outcome.usage)

    refusals = 0
    for batch in batches(texts, wanted(texts, known), start):
        before = len(known)
        try:
            reason = ask(batch)
        except TranslationError as error:
            if error.kind != CONNECTION or token.wait(AGAIN_AFTER):
                raise
            reason = ""  # once more
        left = [index for index in batch if index not in known]
        if left and reason not in (STOPPED, REFUSED) and (len(known) > before or not reason):
            reason = ask(left)  # a line or two can be left out, or the answer cut off
        if reason == STOPPED or token.cancelled:
            break
        if len(known) > before:
            refusals = 0
            continue
        # Declined: by the API, or in the model's own words, without one line.  Not asked again.
        refusals += 1
        outcome.declined += len(batch)
        if refusals == GIVE_UP:
            outcome.gave_up = True
            break
    outcome.missing = len(wanted(texts, known))
    return outcome
