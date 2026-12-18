"""Order handlers: the cases the review found (late faxes, stale approvals, side-effect order)."""

from datetime import datetime

import pytest

from dme_coord.adapters.sim.world import SimulatedClock
from dme_coord.application.agents.extractor import Extractor
from dme_coord.application.agents.writer import Writer
from dme_coord.application.handlers.order import OrderCorrectionHandler, ReviewOrderHandler
from dme_coord.application.recorder import EventBus, Recorder
from dme_coord.application.tasks import Proposal, Task, TaskKind
from dme_coord.domain.calendar import CENTRAL, BusinessCalendar
from dme_coord.domain.model import Approval, ApprovalStatus, Case, ReceivedDocument
from dme_coord.domain.outcomes import OrderDocumentFields
from dme_coord.domain.state import InvalidTransitionError, OrderStatus
from tests.factories import make_case
from tests.fakes import ScriptedLLM
from tests.test_end_to_end import read_order

NOW = datetime(2026, 12, 16, 13, tzinfo=CENTRAL)

GOOD_ORDER = """
Patient: MARTINEZ, ELEANOR
Order date: 2026-12-16
Item: Standard manual wheelchair
HCPCS: K0001
Quantity: 1
Ordering practitioner: Sarah Chen, MD          NPI: 1234567893
Signature: Electronically signed by Sarah Chen, MD on 2026-12-16
"""


class RecordingOutbox:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []

    def send(self, to: str, text: str) -> None:
        self.sent.append((to, text))


def case_waiting_on_correction() -> Case:
    """The first order failed; our correction fax is drafted and held for the advocate."""
    case = make_case()
    for status in (OrderStatus.RECEIVED, OrderStatus.NEEDS_CORRECTION):
        case.order.move_to(status)
    case.approvals.append(
        Approval(
            approval_id="a1",
            task_key="order:correction:1",
            task_kind=TaskKind.SEND_ORDER_CORRECTION.value,
            summary="Correction fax",
            draft="Please fix the code.",
            payload={},
            requested_at=NOW,
        )
    )
    return case


def recorder() -> Recorder:
    return Recorder(EventBus(), SimulatedClock(NOW))


def test_corrected_fax_arriving_before_our_request_is_accepted() -> None:
    """Regression (review 1.1): this used to crash with InvalidTransitionError."""
    case = case_waiting_on_correction()
    case.order.documents.append(
        ReceivedDocument(document_id="fax-2", received_at=NOW, text=GOOD_ORDER)
    )
    handler = ReviewOrderHandler(
        Extractor(ScriptedLLM({OrderDocumentFields: [read_order]})), recorder()
    )
    task = Task(kind=TaskKind.REVIEW_ORDER_DOCUMENT, key="order:review:fax-2", subject="fax-2")

    handler.commit(handler.prepare(task, case), case, final_text=None)

    assert case.order.status is OrderStatus.VALIDATED
    assert case.order.validated_document_id == "fax-2"
    # The held correction fax is no longer needed, so it must never be sent.
    assert case.approvals[0].status is ApprovalStatus.WITHDRAWN


def test_correction_fax_is_not_sent_if_the_case_moved_on() -> None:
    """Review 1.2: check the state before the side effect, never after."""
    case = make_case()
    for status in (OrderStatus.RECEIVED, OrderStatus.VALIDATED):
        case.order.move_to(status)
    fax = RecordingOutbox()
    clock = SimulatedClock(NOW)
    handler = OrderCorrectionHandler(
        Writer(ScriptedLLM({})), fax, recorder(), clock, BusinessCalendar()
    )
    proposal = Proposal(
        task=Task(kind=TaskKind.SEND_ORDER_CORRECTION, key="order:correction:1"),
        summary="Correction fax",
        draft="Please fix the code.",
    )

    with pytest.raises(InvalidTransitionError):
        handler.commit(proposal, case, final_text=None)
    assert fax.sent == []


def test_guard_fallback_reads_as_labelled_sentences() -> None:
    """Review 1.7: the fallback used to run values together ("Halsted ... yes Once ...")."""
    from dme_coord.application.handlers.patient import plain_message

    text = plain_message("Eleanor", {"supplier": "Halsted", "supplier_accepts_assignment": "yes"})
    assert text.splitlines() == [
        "Hello Eleanor, an update from your care team:",
        "Supplier: Halsted",
        "Supplier accepts assignment: yes",
    ]
