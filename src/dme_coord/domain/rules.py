"""Specification pattern: small named rules combined into a rule set.

Each rule answers PASS, FAIL or UNKNOWN with a reason a human can read. Unknown is distinct
from fail: it means "we don't know yet", which leads to a callback rather than rejection.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import StrEnum


class Verdict(StrEnum):
    PASS = "pass"
    FAIL = "fail"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class RuleResult:
    rule: str
    verdict: Verdict
    reason: str


@dataclass(frozen=True)
class Rule[T]:
    name: str
    check: Callable[[T], tuple[Verdict, str]]

    def evaluate(self, subject: T) -> RuleResult:
        verdict, reason = self.check(subject)
        return RuleResult(self.name, verdict, reason)


@dataclass(frozen=True)
class Evaluation:
    results: tuple[RuleResult, ...]

    @property
    def verdict(self) -> Verdict:
        verdicts = {result.verdict for result in self.results}
        if Verdict.FAIL in verdicts:
            return Verdict.FAIL
        if Verdict.UNKNOWN in verdicts:
            return Verdict.UNKNOWN
        return Verdict.PASS

    @property
    def failures(self) -> list[RuleResult]:
        return [r for r in self.results if r.verdict is Verdict.FAIL]

    @property
    def unknowns(self) -> list[RuleResult]:
        return [r for r in self.results if r.verdict is Verdict.UNKNOWN]

    def reasons(self) -> list[str]:
        return [r.reason for r in self.results if r.verdict is not Verdict.PASS]


@dataclass(frozen=True)
class RuleSet[T]:
    rules: Sequence[Rule[T]]

    def evaluate(self, subject: T) -> Evaluation:
        return Evaluation(tuple(rule.evaluate(subject) for rule in self.rules))
