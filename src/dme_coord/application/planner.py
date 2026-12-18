"""Planner: case state + time -> the tasks due now. Pure: it reads, it never changes the case."""

from datetime import datetime

from dme_coord.application.settings import Settings
from dme_coord.application.tasks import EscalationReason, Task, TaskKind
from dme_coord.domain.calendar import BusinessCalendar
from dme_coord.domain.model import Case
from dme_coord.domain.state import LeadStatus, OrderStatus

_CALLABLE = frozenset({LeadStatus.NOT_CONTACTED, LeadStatus.NO_ANSWER, LeadStatus.NEEDS_CALLBACK})
_SUPPLIER_KINDS = frozenset({TaskKind.SCREEN_SUPPLIER.value, TaskKind.HANDOFF_TO_SUPPLIER.value})
_AWAITING_ORDER = frozenset(
    {OrderStatus.NEEDED, OrderStatus.REQUESTED, OrderStatus.CORRECTION_REQUESTED}
)


def _due(at: datetime | None, now: datetime) -> bool:
    return at is None or now >= at


def _escalate(reason: EscalationReason) -> Task:
    return Task(kind=TaskKind.ESCALATE, key=f"escalate:{reason.value}", subject=reason.value)


class Planner:
    def __init__(self, settings: Settings, calendar: BusinessCalendar) -> None:
        self._settings = settings
        self._calendar = calendar

    def plan(self, case: Case, now: datetime, calls_made: int = 0) -> list[Task]:
        """Tasks due now, most urgent first. `calls_made`: calls already placed this hour."""
        if not case.is_open:
            return []
        candidates = [
            *self._patient_tasks(case),
            *self._order_tasks(case, now),
            *self._supplier_tasks(case, now),
        ]
        tasks = [
            task
            for task in candidates
            if task.key not in case.completed_task_keys and not case.has_pending_approval(task.key)
        ]
        escalations = [task for task in tasks if task.kind is TaskKind.ESCALATE]
        if escalations:
            return escalations[:1]
        return self._fit_to_hours(tasks, now, calls_made)

    def _fit_to_hours(self, tasks: list[Task], now: datetime, calls_made: int) -> list[Task]:
        """Invariant I5: office-hours work only when open; calls capped per hour."""
        if not self._calendar.is_open(now):
            return [task for task in tasks if not task.business_hours_only]
        budget = max(0, self._settings.calls_per_hour - calls_made)
        calls = [task for task in tasks if task.is_call][:budget]
        return [task for task in tasks if not task.is_call] + calls

    # --- order track ------------------------------------------------------------------------

    def _order_tasks(self, case: Case, now: datetime) -> list[Task]:
        order = case.order
        tasks = [
            Task(
                kind=TaskKind.REVIEW_ORDER_DOCUMENT,
                key=f"order:review:{doc.document_id}",
                subject=doc.document_id,
            )
            for doc in order.unreviewed_documents()
        ]
        if order.status is OrderStatus.NEEDS_CORRECTION:
            if order.corrections_requested >= self._settings.max_order_corrections:
                tasks.append(_escalate(EscalationReason.ORDER_CORRECTIONS_EXHAUSTED))
            else:
                tasks.append(
                    Task(
                        kind=TaskKind.SEND_ORDER_CORRECTION,
                        key=f"order:correction:{order.corrections_requested + 1}",
                    )
                )
        elif order.status in _AWAITING_ORDER and not tasks and _due(order.next_follow_up_at, now):
            if order.calls_made >= self._settings.max_order_calls:
                tasks.append(_escalate(EscalationReason.ORDER_UNRESPONSIVE))
            else:
                tasks.append(
                    Task(
                        kind=TaskKind.REQUEST_ORDER,
                        key=f"order:call:{order.calls_made + 1}",
                        business_hours_only=True,
                    )
                )
        return tasks

    # --- supplier track ---------------------------------------------------------------------

    def _supplier_tasks(self, case: Case, now: datetime) -> list[Task]:
        if case.has_pending_approval_of(_SUPPLIER_KINDS):
            return []  # a held result blocks its own track
        selected = case.selected_lead()
        if selected is not None:
            ready = case.order.status is OrderStatus.VALIDATED
            if ready and _due(selected.next_attempt_at, now):
                supplier_id = selected.supplier.supplier_id
                return [
                    Task(
                        kind=TaskKind.HANDOFF_TO_SUPPLIER,
                        key=f"handoff:{supplier_id}:{selected.handoff_calls + 1}",
                        subject=supplier_id,
                        business_hours_only=True,
                    )
                ]
            return []

        if any(lead.status is LeadStatus.DELIVERY_SCHEDULED for lead in case.leads):
            return []

        open_leads = sorted(
            (lead for lead in case.leads if lead.status in _CALLABLE),
            key=lambda lead: lead.distance_km,
        )
        if not open_leads:
            return [_escalate(EscalationReason.SUPPLIERS_EXHAUSTED)]
        return [
            Task(
                kind=TaskKind.SCREEN_SUPPLIER,
                key=f"screen:{lead.supplier.supplier_id}:{lead.screening_calls + 1}",
                subject=lead.supplier.supplier_id,
                business_hours_only=True,
            )
            for lead in open_leads
            if _due(lead.next_attempt_at, now)
        ]

    # --- patient track ----------------------------------------------------------------------

    def _patient_tasks(self, case: Case) -> list[Task]:
        return [
            Task(
                kind=TaskKind.NOTIFY_PATIENT,
                key=f"patient:{update.key}",
                subject=update.key,
                business_hours_only=True,
            )
            for update in case.patient_updates
            if not update.sent
        ]
