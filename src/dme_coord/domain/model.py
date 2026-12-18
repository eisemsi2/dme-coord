"""The case aggregate and its parts.

`Case` is the aggregate root: all changes go through it or its tracks, and every status change
is checked against the transition tables in `state.py` (invariant I1).
"""

from datetime import date, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from dme_coord.domain.outcomes import OrderDocumentFields, SupplierScreeningOutcome
from dme_coord.domain.state import (
    CASE_TRANSITIONS,
    LEAD_TRANSITIONS,
    ORDER_TRANSITIONS,
    CaseStatus,
    LeadStatus,
    OrderStatus,
    check_transition,
)


class _Entity(BaseModel):
    model_config = ConfigDict(validate_assignment=True)


class Patient(_Entity):
    name: str
    age: int
    address: str
    zip_code: str
    medicare_plan: str


class Practitioner(_Entity):
    name: str
    practice: str
    phone: str
    fax: str | None = None
    """Learned on a call; the intake record has only the phone number."""


class Equipment(_Entity):
    hcpcs: str
    description: str


class Supplier(_Entity):
    supplier_id: str
    name: str
    phone: str
    address: str


class ReceivedDocument(_Entity):
    document_id: str
    received_at: datetime
    text: str
    reviewed: bool = False


class OrderTrack(_Entity):
    status: OrderStatus = OrderStatus.NEEDED
    calls_made: int = 0
    corrections_requested: int = 0
    next_follow_up_at: datetime | None = None
    owner_name: str | None = None
    documents: list[ReceivedDocument] = Field(default_factory=list)
    validation_failures: list[str] = Field(default_factory=list)
    validated_fields: OrderDocumentFields | None = None
    validated_document_id: str | None = None

    def move_to(self, target: OrderStatus) -> None:
        check_transition(ORDER_TRANSITIONS, self.status, target)
        self.status = target

    def unreviewed_documents(self) -> list[ReceivedDocument]:
        return [doc for doc in self.documents if not doc.reviewed]


class SupplierLead(_Entity):
    supplier: Supplier
    distance_km: float
    status: LeadStatus = LeadStatus.NOT_CONTACTED
    screening_calls: int = 0
    handoff_calls: int = 0
    next_attempt_at: datetime | None = None
    screening: SupplierScreeningOutcome | None = None
    notes: list[str] = Field(default_factory=list)
    delivery_date: date | None = None
    fax_number: str | None = None

    def move_to(self, target: LeadStatus) -> None:
        check_transition(LEAD_TRANSITIONS, self.status, target)
        self.status = target


class Milestone(StrEnum):
    CASE_STARTED = "case_started"
    SUPPLIER_FOUND = "supplier_found"
    ORDER_VALIDATED = "order_validated"
    DELIVERY_SCHEDULED = "delivery_scheduled"
    SUPPLIER_CHANGED = "supplier_changed"


class PatientUpdate(_Entity):
    key: str
    """Unique per update; most milestones happen once, a supplier change can repeat."""
    milestone: Milestone
    facts: dict[str, str]
    sent: bool = False


class ApprovalStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    EDITED = "edited"
    REJECTED = "rejected"
    WITHDRAWN = "withdrawn"
    """The case moved on before anyone decided; the draft must never take effect."""


class Approval(_Entity):
    """A proposal held for an advocate before it takes effect."""

    approval_id: str
    task_key: str
    task_kind: str
    summary: str
    draft: str
    payload: dict[str, Any]
    requested_at: datetime
    status: ApprovalStatus = ApprovalStatus.PENDING
    final: str | None = None
    decided_at: datetime | None = None


class Escalation(_Entity):
    """Invariant I7: an escalation always says why, what was tried and what is needed."""

    reason: str = Field(min_length=1)
    attempted: list[str] = Field(min_length=1)
    needed: str = Field(min_length=1)
    raised_at: datetime


class Case(_Entity):
    case_id: str
    patient: Patient
    practitioner: Practitioner
    equipment: Equipment
    visit_date: date
    care_team_fax: str
    """Where offices fax documents back to us."""
    status: CaseStatus = CaseStatus.OPEN
    order: OrderTrack = Field(default_factory=OrderTrack)
    leads: list[SupplierLead] = Field(default_factory=list)
    patient_updates: list[PatientUpdate] = Field(default_factory=list)
    approvals: list[Approval] = Field(default_factory=list)
    escalation: Escalation | None = None
    completed_task_keys: set[str] = Field(default_factory=set)

    @property
    def is_open(self) -> bool:
        return self.status is CaseStatus.OPEN

    def move_to(self, target: CaseStatus) -> None:
        check_transition(CASE_TRANSITIONS, self.status, target)
        self.status = target

    def escalate(self, escalation: Escalation) -> None:
        self.move_to(CaseStatus.ESCALATED)
        self.escalation = escalation

    def lead(self, supplier_id: str) -> SupplierLead:
        for lead in self.leads:
            if lead.supplier.supplier_id == supplier_id:
                return lead
        raise KeyError(supplier_id)

    def selected_lead(self) -> SupplierLead | None:
        return next((lead for lead in self.leads if lead.status is LeadStatus.SELECTED), None)

    def nearest_backup(self) -> SupplierLead | None:
        """The nearest supplier that qualified but was not selected."""
        backups = [lead for lead in self.leads if lead.status is LeadStatus.QUALIFIED]
        return min(backups, key=lambda lead: lead.distance_km, default=None)

    def select_supplier_if_none(self) -> SupplierLead | None:
        """Select the nearest qualified supplier when nobody is selected. Returns the new one."""
        if self.selected_lead() is not None:
            return None
        backup = self.nearest_backup()
        if backup is not None:
            backup.move_to(LeadStatus.SELECTED)
        return backup

    def queue_patient_update(
        self, milestone: Milestone, facts: dict[str, str], key: str | None = None
    ) -> None:
        key = key or milestone.value
        if all(update.key != key for update in self.patient_updates):
            self.patient_updates.append(PatientUpdate(key=key, milestone=milestone, facts=facts))

    def supplier_told_to_patient(self) -> str | None:
        """The supplier the patient last heard about from us, if any."""
        named = [
            u.facts["supplier"]
            for u in self.patient_updates
            if u.milestone in (Milestone.SUPPLIER_FOUND, Milestone.SUPPLIER_CHANGED)
        ]
        return named[-1] if named else None

    def pending_approval(self, task_key: str) -> Approval | None:
        return next(
            (
                a
                for a in self.approvals
                if a.task_key == task_key and a.status is ApprovalStatus.PENDING
            ),
            None,
        )

    def has_pending_approval(self, task_key: str) -> bool:
        return self.pending_approval(task_key) is not None

    def withdraw_pending_approvals(self, task_kind: str) -> list[Approval]:
        withdrawn = [
            a
            for a in self.approvals
            if a.status is ApprovalStatus.PENDING and a.task_kind == task_kind
        ]
        for approval in withdrawn:
            approval.status = ApprovalStatus.WITHDRAWN
        return withdrawn

    def validated_order_document(self) -> ReceivedDocument | None:
        return next(
            (d for d in self.order.documents if d.document_id == self.order.validated_document_id),
            None,
        )

    def has_pending_approval_of(self, task_kinds: frozenset[str]) -> bool:
        return any(
            a.status is ApprovalStatus.PENDING and a.task_kind in task_kinds for a in self.approvals
        )
