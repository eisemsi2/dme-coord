"""Guard for LLM-drafted messages (invariant I6): numbers come from code, never the model.

"Numbers" here means anything a patient could act on: digits, numbers written as words, and
weekday or month names. A draft may only use those that appear in the code-supplied facts.
"""

import re

_DIGITS = re.compile(r"\d+(?:[.,]\d+)*")
_WORDS = re.compile(r"[a-z]+")


def _word_set(words: str) -> frozenset[str]:
    return frozenset(words.split())


# Kept out on purpose, because ordinary sentences use them: "one" ("once we have one"),
# "may", "first", "second", "percent" (a unit; the number next to it is what is checked).
_NUMBER_WORDS = _word_set(
    "zero two three four five six seven eight nine ten eleven twelve thirteen "
    "fourteen fifteen sixteen seventeen eighteen nineteen twenty thirty forty fifty "
    "sixty seventy eighty ninety hundred thousand million half quarter dozen "
    "third fourth fifth sixth seventh eighth ninth tenth"
)
_CALENDAR_WORDS = _word_set(
    "monday tuesday wednesday thursday friday saturday sunday january february march "
    "april june july august september october november december"
)
_GUARDED_WORDS = _NUMBER_WORDS | _CALENDAR_WORDS


def numbers_in(text: str) -> set[str]:
    digits = {match.replace(",", "") for match in _DIGITS.findall(text)}
    words = {word for word in _WORDS.findall(text.lower()) if word in _GUARDED_WORDS}
    return digits | words


def unexpected_numbers(draft: str, facts: str) -> set[str]:
    """Numbers, number words and dates in `draft` that the code-supplied `facts` lack."""
    return numbers_in(draft) - numbers_in(facts)
