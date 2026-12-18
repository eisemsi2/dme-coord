"""Transition tables for every state machine in the case (State pattern, table form).

A state machine here is just a mapping from a state to the states it may move to. Entities
call `check_transition` before changing their status, so an illegal move raises instead of
silently corrupting the case (invariant I1).
"""

from collections.abc import Mapping
from enum import StrEnum


class InvalidTransitionError(Exception):
    """Raised when code tries to move an entity to a state its table does not allow."""


class OrderStatus(StrEnum):
    NEEDED = "needed"
    REQUESTED = "requested"
    RECEIVED = "received"
    NEEDS_CORRECTION = "needs_correction"
    CORRECTION_REQUESTED = "correction_requested"
    VALIDATED = "validated"


class LeadStatus(StrEnum):
    NOT_CONTACTED = "not_contacted"
    NO_ANSWER = "no_answer"
    NEEDS_CALLBACK = "needs_callback"
    QUALIFIED = "qualified"
    SELECTED = "selected"
    DELIVERY_SCHEDULED = "delivery_scheduled"
    DISQUALIFIED = "disqualified"
    GHOSTED = "ghosted"


class CaseStatus(StrEnum):
    OPEN = "open"
    ESCALATED = "escalated"
    DELIVERY_SCHEDULED = "delivery_scheduled"


ORDER_TRANSITIONS: Mapping[OrderStatus, frozenset[OrderStatus]] = {
    # NEEDED -> RECEIVED: the office may fax the order unprompted (verbal order is in the chart).
    OrderStatus.NEEDED: frozenset({OrderStatus.REQUESTED, OrderStatus.RECEIVED}),
    OrderStatus.REQUESTED: frozenset({OrderStatus.REQUESTED, OrderStatus.RECEIVED}),
    OrderStatus.RECEIVED: frozenset({OrderStatus.VALIDATED, OrderStatus.NEEDS_CORRECTION}),
    # NEEDS_CORRECTION -> RECEIVED: the office may fax a fixed order before we ask for one.
    OrderStatus.NEEDS_CORRECTION: frozenset(
        {OrderStatus.CORRECTION_REQUESTED, OrderStatus.RECEIVED}
    ),
    OrderStatus.CORRECTION_REQUESTED: frozenset(
        {OrderStatus.CORRECTION_REQUESTED, OrderStatus.RECEIVED}
    ),
    OrderStatus.VALIDATED: frozenset(),
}

_REACHABLE_BY_CALL = frozenset(
    {
        LeadStatus.NO_ANSWER,
        LeadStatus.NEEDS_CALLBACK,
        LeadStatus.QUALIFIED,
        LeadStatus.DISQUALIFIED,
    }
)

LEAD_TRANSITIONS: Mapping[LeadStatus, frozenset[LeadStatus]] = {
    LeadStatus.NOT_CONTACTED: _REACHABLE_BY_CALL,
    LeadStatus.NO_ANSWER: _REACHABLE_BY_CALL,
    LeadStatus.NEEDS_CALLBACK: _REACHABLE_BY_CALL,
    LeadStatus.QUALIFIED: frozenset({LeadStatus.SELECTED}),
    LeadStatus.SELECTED: frozenset(
        {LeadStatus.DELIVERY_SCHEDULED, LeadStatus.GHOSTED, LeadStatus.DISQUALIFIED}
    ),
    LeadStatus.DELIVERY_SCHEDULED: frozenset(),
    LeadStatus.DISQUALIFIED: frozenset(),
    LeadStatus.GHOSTED: frozenset(),
}

CASE_TRANSITIONS: Mapping[CaseStatus, frozenset[CaseStatus]] = {
    CaseStatus.OPEN: frozenset({CaseStatus.ESCALATED, CaseStatus.DELIVERY_SCHEDULED}),
    CaseStatus.ESCALATED: frozenset(),
    CaseStatus.DELIVERY_SCHEDULED: frozenset(),
}


def check_transition[S: StrEnum](table: Mapping[S, frozenset[S]], current: S, target: S) -> None:
    """Raise `InvalidTransitionError` unless `current -> target` is in `table`."""
    if target not in table[current]:
        raise InvalidTransitionError(f"{current.value} -> {target.value} is not allowed")
