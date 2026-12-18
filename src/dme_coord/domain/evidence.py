"""Evidence-backed facts (invariant I2).

An LLM extractor fills `Evidenced[T]` fields: a value plus the verbatim quote it came from.
`verify_evidence` keeps a value only if its quote really appears in the source text, and
drops a "yes" whose own quote is worded as a "no".
"""

import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class Evidenced[T](BaseModel):
    """A fact taken from text, with the exact words that support it."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    value: T | None = Field(
        default=None,
        description="The fact, or null if the text does not clearly state it.",
    )
    evidence: str | None = Field(
        default=None,
        description="Exact words copied from the text that state this fact. Null if unknown.",
    )

    @property
    def known(self) -> bool:
        return self.value is not None


_NON_WORD = re.compile(r"[^a-z0-9]+")


def _normalise(text: str) -> str:
    """Lowercase and collapse punctuation/whitespace, so quoting style does not matter."""
    return _NON_WORD.sub(" ", text.lower()).strip()


MIN_QUOTE_WORDS = 2
"""A one-word quote ("Yes") matches almost any transcript, so it proves nothing."""


def quote_appears_in(quote: str, source: str) -> bool:
    """True if `quote` (at least two words) appears verbatim in `source`.

    This proves the words were said, not what they meant. `contradicts_yes` covers the
    plainest misreading; subtler ones need the evaluation set.
    """
    normalised = _normalise(quote)
    return len(normalised.split()) >= MIN_QUOTE_WORDS and normalised in _normalise(source)


_NEGATION = re.compile(
    r"\b(no|not|never|none|nobody|unfortunately|unable|cannot|can t|don t|doesn t|didn t|"
    r"isn t|aren t|wasn t|won t|out of)\b"
)


def contradicts_yes(quote: str) -> bool:
    """True if a quote offered as evidence for "yes" is worded as a "no".

    A cheap, deliberately crude check: "we don't have any problem with that" also trips
    it. That costs one callback; a "no" read as "yes" costs the patient.
    """
    return bool(_NEGATION.search(_normalise(quote)))


def _supported(fact: Evidenced[Any], source: str) -> bool:
    if fact.evidence is None or not quote_appears_in(fact.evidence, source):
        return False
    return not (fact.value is True and contradicts_yes(fact.evidence))


def verify_evidence[M: BaseModel](extracted: M, source: str) -> tuple[M, list[str]]:
    """Return a copy of `extracted` where unsupported facts are reset to unknown.

    A fact is unsupported if its quote is not in `source`, or if it is a "yes" whose quote
    is worded as a "no".

    Returns the verified model and the names of the fields whose evidence was rejected.
    Fields that are not `Evidenced` are left untouched.
    """
    updates: dict[str, Any] = {}
    rejected: list[str] = []
    for name in type(extracted).model_fields:
        field_value = getattr(extracted, name)
        if not isinstance(field_value, Evidenced) or not field_value.known:
            continue
        if not _supported(field_value, source):
            updates[name] = type(field_value)()
            rejected.append(name)
    return extracted.model_copy(update=updates), rejected
