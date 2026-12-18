"""The handler interface every task kind implements."""

from typing import Protocol

from pydantic import BaseModel

from dme_coord.application.agents.extractor import Extraction
from dme_coord.application.tasks import Proposal, Signal, Task
from dme_coord.domain.model import Case


class TaskHandler(Protocol):
    def prepare(self, task: Task, case: Case) -> Proposal:
        """Do the work (call, read, draft) and describe the change. Must not change `case`."""
        ...

    def commit(self, proposal: Proposal, case: Case, final_text: str | None) -> None:
        """Apply the proposal. `final_text` is an advocate's edit of `proposal.draft`, if any."""
        ...


def extraction_signals(extraction: Extraction[BaseModel]) -> frozenset[Signal]:
    signals: set[Signal] = set()
    informational: frozenset[str] = getattr(extraction.value, "INFORMATIONAL", frozenset())
    if set(extraction.rejected_fields) - informational:
        signals.add(Signal.REJECTED_EVIDENCE)
    if getattr(extraction.value, "commitments_made_by_caller", None):
        signals.add(Signal.CALLER_MADE_COMMITMENTS)
    return frozenset(signals)
