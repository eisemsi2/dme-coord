"""The coordinator: one `tick` moves a case forward by whatever is due now.

Production shape: a workflow engine calls `tick` on a timer. In the demo, the simulation
driver calls it every simulated hour.

Per tick:
  1. Morning digest (08:00), before the advocate's approvals are processed.
  2. Collect documents that arrived.
  3. Apply approval decisions made by an advocate.
  4. Plan due tasks; for each: prepare, then route through the autonomy policy
     (commit now, or hold for approval).
  5. Close the case if delivery is booked and the patient has been told.
"""

from collections.abc import Mapping
from datetime import datetime
from typing import Protocol
from uuid import uuid4

from dme_coord.application.autonomy import AutonomyLevel, AutonomyPolicy
from dme_coord.application.digest import build_digest
from dme_coord.application.escalation import EscalationService
from dme_coord.application.handlers.base import TaskHandler
from dme_coord.application.planner import Planner
from dme_coord.application.recorder import Recorder
from dme_coord.application.settings import Settings
from dme_coord.application.tasks import EscalationReason, Proposal, Task, TaskKind
from dme_coord.domain.calendar import BusinessCalendar
from dme_coord.domain.events import Track
from dme_coord.domain.model import Approval, ApprovalStatus, Case, ReceivedDocument
from dme_coord.domain.state import CaseStatus, InvalidTransitionError, LeadStatus
from dme_coord.ports import (
    ApprovalDesk,
    CaseRepository,
    Clock,
    DecisionStatus,
    DocumentInbox,
    EventStore,
    LLMError,
)

_TRACK_OF: dict[TaskKind, Track] = {
    TaskKind.SCREEN_SUPPLIER: Track.SUPPLIER,
    TaskKind.HANDOFF_TO_SUPPLIER: Track.SUPPLIER,
    TaskKind.REQUEST_ORDER: Track.ORDER,
    TaskKind.REVIEW_ORDER_DOCUMENT: Track.ORDER,
    TaskKind.SEND_ORDER_CORRECTION: Track.ORDER,
    TaskKind.NOTIFY_PATIENT: Track.PATIENT,
    TaskKind.ESCALATE: Track.CASE,
}

# --- Dispositions (Strategy): what happens to a proposal at each autonomy level ---------------


class Disposition(Protocol):
    def apply(self, proposal: Proposal, handler: TaskHandler, case: Case) -> None: ...


class CommitNow:
    def apply(self, proposal: Proposal, handler: TaskHandler, case: Case) -> None:
        handler.commit(proposal, case, final_text=None)
        case.completed_task_keys.add(proposal.task.key)


class HoldForApproval:
    def __init__(self, recorder: Recorder, clock: Clock) -> None:
        self._recorder = recorder
        self._clock = clock

    def apply(self, proposal: Proposal, handler: TaskHandler, case: Case) -> None:
        case.approvals.append(
            Approval(
                approval_id=uuid4().hex[:8],
                task_key=proposal.task.key,
                task_kind=proposal.task.kind.value,
                summary=proposal.summary,
                draft=proposal.draft,
                payload=proposal.model_dump(mode="json"),
                requested_at=self._clock.now(),
            )
        )
        flags = f" [flags: {', '.join(sorted(proposal.signals))}]" if proposal.signals else ""
        self._recorder.record(
            case,
            Track.APPROVAL,
            "approval_requested",
            f"Held for advocate approval: {proposal.summary}{flags}",
        )


# --- Coordinator ------------------------------------------------------------------------------


class Coordinator:
    def __init__(
        self,
        *,
        repository: CaseRepository,
        event_store: EventStore,
        recorder: Recorder,
        planner: Planner,
        handlers: Mapping[TaskKind, TaskHandler],
        policy: AutonomyPolicy,
        approval_desk: ApprovalDesk,
        escalations: EscalationService,
        inbox: DocumentInbox,
        clock: Clock,
        settings: Settings,
        calendar: BusinessCalendar,
    ) -> None:
        self._repository = repository
        self._event_store = event_store
        self._recorder = recorder
        self._planner = planner
        self._handlers = handlers
        self._policy = policy
        self._desk = approval_desk
        self._escalations = escalations
        self._inbox = inbox
        self._clock = clock
        self._settings = settings
        self._calendar = calendar
        self._dispositions: dict[AutonomyLevel, Disposition] = {
            AutonomyLevel.AGENTIC: CommitNow(),
            AutonomyLevel.APPROVAL: HoldForApproval(recorder, clock),
        }
        self._last_digest: datetime | None = None

    def tick(self, case_id: str) -> Case:
        case = self._repository.get(case_id)
        if not case.is_open:
            return case
        now = self._clock.now()

        self._maybe_digest(case, now)
        self._collect_documents(case, now)
        self._apply_decisions(case, now)
        self._work(case, now)
        self._maybe_close(case)

        self._repository.save(case)
        return case

    # --- steps --------------------------------------------------------------------------------

    def _maybe_digest(self, case: Case, now: datetime) -> None:
        local = now.astimezone(self._calendar.tz)
        if local.hour != self._settings.digest_hour or not self._calendar.is_business_day(local):
            return
        since = self._last_digest
        overnight = [
            e for e in self._event_store.list(case.case_id) if since is None or e.at > since
        ]
        self._recorder.record(case, Track.CASE, "digest", build_digest(case, overnight))
        self._last_digest = now

    def _collect_documents(self, case: Case, now: datetime) -> None:
        # v0 runs one case; a real inbox routes documents to cases by patient identifiers.
        senders = {case.practitioner.phone, case.practitioner.fax}
        for document in self._inbox.collect():
            if document.from_number not in senders:
                self._recorder.record(
                    case,
                    Track.ORDER,
                    "document_ignored",
                    f"Fax from {document.from_number} ignored: not from "
                    f"{case.practitioner.practice} (needs a human to route it)",
                )
                continue
            case.order.documents.append(
                ReceivedDocument(
                    document_id=document.document_id, received_at=now, text=document.text
                )
            )
            self._recorder.record(
                case, Track.ORDER, "document_received", f"Fax received: {document.document_id}"
            )

    def _apply_decisions(self, case: Case, now: datetime) -> None:
        for approval in [a for a in case.approvals if a.status is ApprovalStatus.PENDING]:
            decision = self._desk.review(approval, now)
            if decision is None:
                continue
            approval.decided_at = now
            if decision.status is DecisionStatus.REJECTED:
                approval.status = ApprovalStatus.REJECTED
                self._escalations.escalate(
                    case,
                    EscalationReason.APPROVAL_REJECTED,
                    f"{approval.summary}; advocate note: {decision.note or 'none'}",
                )
                return

            edited = decision.status is DecisionStatus.EDITED
            approval.status = ApprovalStatus.EDITED if edited else ApprovalStatus.APPROVED
            approval.final = decision.final_text if edited else approval.draft
            proposal = Proposal.model_validate(approval.payload)
            self._recorder.record(
                case,
                Track.APPROVAL,
                "approval_decided",
                f"Advocate {approval.status.value}: {approval.summary}",
            )
            try:
                self._handlers[proposal.task.kind].commit(
                    proposal, case, decision.final_text if edited else None
                )
            except InvalidTransitionError as stale:
                self._recorder.record(
                    case, Track.APPROVAL, "approval_stale", f"Case moved on; not applied ({stale})"
                )
            case.completed_task_keys.add(proposal.task.key)

    def _work(self, case: Case, now: datetime) -> None:
        """Run due tasks one at a time, re-planning after each so that, for example, a
        supplier qualifying stops the remaining screening calls in the same hour."""
        attempted: set[str] = set()
        calls_made = 0
        while case.is_open:
            due = self._planner.plan(case, now, calls_made)
            task = next((t for t in due if t.key not in attempted), None)
            if task is None:
                return
            attempted.add(task.key)
            calls_made += task.is_call
            self._run(task, case)

    def _run(self, task: Task, case: Case) -> None:
        if task.kind is TaskKind.ESCALATE:
            self._escalations.escalate(case, EscalationReason(task.subject))
            return
        handler = self._handlers[task.kind]
        try:
            proposal = handler.prepare(task, case)
        except LLMError as error:
            self._escalations.escalate(
                case, EscalationReason.LLM_FAILURE, f"{task.kind.value}: {error}"
            )
            return
        self._recorder.record(
            case, _TRACK_OF[task.kind], "worked", proposal.summary, draft=proposal.draft
        )
        level = self._policy.level_for(proposal)
        self._dispositions[level].apply(proposal, handler, case)

    def _maybe_close(self, case: Case) -> None:
        booked = any(lead.status is LeadStatus.DELIVERY_SCHEDULED for lead in case.leads)
        told = all(update.sent for update in case.patient_updates)
        if case.is_open and booked and told:
            case.move_to(CaseStatus.DELIVERY_SCHEDULED)
            self._recorder.record(
                case, Track.CASE, "case_done", "Delivery booked and patient informed. Case done."
            )
