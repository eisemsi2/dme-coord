"""MOCK: scenario files describing how the outside world behaves.

A scenario fixes the *facts* of each party (who answers, what they know, what they send).
LLM personas only phrase those facts; they cannot change them.
"""

import tomllib
from datetime import datetime
from pathlib import Path
from typing import Self

from pydantic import BaseModel, ConfigDict, Field


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class CallScript(_Strict):
    """What happens on one call attempt to a party."""

    answer: bool = True
    greeting: str = ""
    persona: str = ""
    sends_document: str | None = None
    document_delay_hours: float = 0.0


class PartyScript(_Strict):
    name: str
    fax: str | None = None
    calls: list[CallScript] = Field(default_factory=list)
    """Call attempt N uses calls[N]; attempts past the end use the last entry."""

    fax_reactions: list[CallScript] = Field(default_factory=list)
    """Fax N sent to this party triggers fax_reactions[N] (only `sends_document` is used)."""

    def call(self, attempt: int) -> CallScript:
        if not self.calls:
            return CallScript(answer=False)
        return self.calls[min(attempt, len(self.calls) - 1)]


class Scenario(_Strict):
    name: str
    description: str
    start: datetime
    parties: dict[str, PartyScript]
    """Keyed by phone number as written in the directory."""

    documents: dict[str, str] = Field(default_factory=dict)

    @classmethod
    def load(cls, path: Path) -> Self:
        return cls.model_validate(tomllib.loads(path.read_text()))
