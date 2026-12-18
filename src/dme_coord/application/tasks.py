"""Tasks (Command pattern) and the proposals they produce.

A task is one unit of work with an idempotency key (invariant I4). Running a task happens in
two phases: `prepare` does the work and returns a `Proposal`; `commit` applies the proposal to
the case. The autonomy policy decides whether a human approves in between.
"""

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class TaskKind(StrEnum):
    SCREEN_SUPPLIER = "screen_supplier"
    REQUEST_ORDER = "request_order"
    REVIEW_ORDER_DOCUMENT = "review_order_document"
    SEND_ORDER_CORRECTION = "send_order_correction"
    HANDOFF_TO_SUPPLIER = "handoff_to_supplier"
    NOTIFY_PATIENT = "notify_patient"
    ESCALATE = "escalate"


class Task(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: TaskKind
    key: str
    subject: str = ""
    business_hours_only: bool = False

    @property
    def is_call(self) -> bool:
        """Phone calls are limited per hour; texts and document reading are not."""
        return self.kind in _CALL_KINDS


_CALL_KINDS = frozenset(
    {TaskKind.SCREEN_SUPPLIER, TaskKind.REQUEST_ORDER, TaskKind.HANDOFF_TO_SUPPLIER}
)


class Signal(StrEnum):
    """Facts about a proposal that may lower its autonomy level."""

    REJECTED_EVIDENCE = "rejected_evidence"
    CALLER_MADE_COMMITMENTS = "caller_made_commitments"
    DRAFT_FAILED_GUARD = "draft_failed_guard"


class Proposal(BaseModel):
    """The result of `prepare`: what would change, ready for commit or for review."""

    task: Task
    summary: str
    draft: str
    payload: dict[str, Any] = Field(default_factory=dict)
    signals: frozenset[Signal] = frozenset()
    editable: bool = False
    routine: bool = False
    """Nothing to review (e.g. nobody answered). Routine proposals always commit directly."""


class EscalationReason(StrEnum):
    SUPPLIERS_EXHAUSTED = "suppliers_exhausted"
    ORDER_UNRESPONSIVE = "order_unresponsive"
    ORDER_CORRECTIONS_EXHAUSTED = "order_corrections_exhausted"
    LLM_FAILURE = "llm_failure"
    APPROVAL_REJECTED = "approval_rejected"
