"""Planner tests: what gets scheduled, when (invariants I4, I5)."""

from datetime import datetime

from dme_coord.application.planner import Planner
from dme_coord.application.settings import Settings
from dme_coord.application.tasks import TaskKind
from dme_coord.domain.calendar import CENTRAL, BusinessCalendar
from dme_coord.domain.model import Case, SupplierLead
from dme_coord.domain.state import LeadStatus, OrderStatus
from tests.factories import make_case, make_supplier

MONDAY_10AM = datetime(2026, 12, 14, 10, tzinfo=CENTRAL)
MONDAY_10PM = datetime(2026, 12, 14, 22, tzinfo=CENTRAL)


def planner(calls_per_hour: int = 10) -> Planner:
    return Planner(Settings(calls_per_hour=calls_per_hour), BusinessCalendar())


def case_with_leads(*distances: float) -> Case:
    case = make_case()
    case.leads = [
        SupplierLead(supplier=make_supplier(f"s{i}"), distance_km=d)
        for i, d in enumerate(distances)
    ]
    return case


def kinds(tasks: list) -> list[TaskKind]:  # type: ignore[type-arg]
    return [task.kind for task in tasks]


def test_first_tick_requests_order_and_screens_nearest_first() -> None:
    tasks = planner().plan(case_with_leads(5.0, 1.0), MONDAY_10AM)

    assert kinds(tasks) == [
        TaskKind.REQUEST_ORDER,
        TaskKind.SCREEN_SUPPLIER,
        TaskKind.SCREEN_SUPPLIER,
    ]
    assert [t.subject for t in tasks[1:]] == ["s1", "s0"]


def test_i5_no_calls_at_night() -> None:
    assert planner().plan(case_with_leads(1.0), MONDAY_10PM) == []


def test_calls_are_capped_per_hour() -> None:
    tasks = planner(calls_per_hour=2).plan(case_with_leads(1.0, 2.0, 3.0), MONDAY_10AM)
    assert len(tasks) == 2


def test_i4_completed_task_is_not_planned_again() -> None:
    case = case_with_leads(1.0)
    first = planner().plan(case, MONDAY_10AM)
    case.completed_task_keys.update(task.key for task in first)

    assert planner().plan(case, MONDAY_10AM) == []


def test_document_review_runs_at_night() -> None:
    case = case_with_leads(1.0)
    case.order.documents.append(
        _document("fax-1"),
    )
    assert kinds(planner().plan(case, MONDAY_10PM)) == [TaskKind.REVIEW_ORDER_DOCUMENT]


def test_screening_stops_once_a_supplier_is_selected() -> None:
    case = case_with_leads(1.0, 2.0)
    case.leads[0].move_to(LeadStatus.QUALIFIED)
    case.leads[0].move_to(LeadStatus.SELECTED)
    case.order.move_to(OrderStatus.REQUESTED)
    case.order.next_follow_up_at = datetime(2026, 12, 20, tzinfo=CENTRAL)

    assert planner().plan(case, MONDAY_10AM) == []


def test_i3_handoff_only_after_order_validated() -> None:
    case = case_with_leads(1.0)
    case.leads[0].move_to(LeadStatus.QUALIFIED)
    case.leads[0].move_to(LeadStatus.SELECTED)
    for status in (OrderStatus.RECEIVED, OrderStatus.VALIDATED):
        case.order.move_to(status)

    assert kinds(planner().plan(case, MONDAY_10AM)) == [TaskKind.HANDOFF_TO_SUPPLIER]


def test_escalates_when_every_supplier_is_out() -> None:
    case = case_with_leads(1.0, 2.0)
    for lead in case.leads:
        lead.move_to(LeadStatus.DISQUALIFIED)

    tasks = planner().plan(case, MONDAY_10AM)

    assert kinds(tasks) == [TaskKind.ESCALATE]
    assert tasks[0].subject == "suppliers_exhausted"


def _document(document_id: str):  # type: ignore[no-untyped-def]
    from dme_coord.domain.model import ReceivedDocument

    return ReceivedDocument(document_id=document_id, received_at=MONDAY_10AM, text="order")


def test_pending_screening_approval_pauses_supplier_calls() -> None:
    """a held result blocks its own track, so we don't keep calling suppliers
    while a possibly-qualifying result waits for the advocate."""
    from dme_coord.domain.model import Approval

    case = case_with_leads(1.0, 2.0)
    case.approvals.append(
        Approval(
            approval_id="a1",
            task_key="screen:s0:1",
            task_kind=TaskKind.SCREEN_SUPPLIER.value,
            summary="Screened s0: pass",
            draft="",
            payload={},
            requested_at=MONDAY_10AM,
        )
    )

    assert TaskKind.SCREEN_SUPPLIER not in kinds(planner().plan(case, MONDAY_10AM))
