"""Order track: chase the PCP office, read what comes back, ask for corrections."""

from dme_coord.application.agents import prompts
from dme_coord.application.agents.call_agent import CallAgent, CallBrief
from dme_coord.application.agents.extractor import Extractor
from dme_coord.application.agents.writer import Writer
from dme_coord.application.handlers.base import extraction_signals
from dme_coord.application.recorder import Recorder
from dme_coord.application.settings import Settings
from dme_coord.application.tasks import Proposal, Signal, Task, TaskKind
from dme_coord.domain.calendar import BusinessCalendar
from dme_coord.domain.events import Track
from dme_coord.domain.model import Case, Milestone
from dme_coord.domain.order_rules import ORDER_RULES, OrderReview
from dme_coord.domain.outcomes import OrderDocumentFields, PcpCallOutcome
from dme_coord.domain.rules import Verdict
from dme_coord.domain.state import OrderStatus
from dme_coord.ports import Clock, DocumentOutbox


def _required_order_elements(case: Case) -> str:
    return (
        f"patient name ({case.patient.name}), order date, item 'standard manual wheelchair, "
        f"HCPCS {case.equipment.hcpcs}', quantity 1, {case.practitioner.name}'s name and NPI, "
        f"and {case.practitioner.name}'s signature"
    )


class RequestOrderHandler:
    """Call the PCP office to request, or follow up on, the signed written order."""

    def __init__(
        self,
        caller: CallAgent,
        extractor: Extractor,
        recorder: Recorder,
        settings: Settings,
        clock: Clock,
        calendar: BusinessCalendar,
    ) -> None:
        self._caller = caller
        self._extractor = extractor
        self._recorder = recorder
        self._settings = settings
        self._clock = clock
        self._calendar = calendar

    def prepare(self, task: Task, case: Case) -> Proposal:
        result = self._caller.call(case.practitioner.phone, self._brief(case))
        if not result.answered:
            return Proposal(
                task=task,
                summary=f"No answer at {case.practitioner.practice}",
                draft="",
                payload={"answered": False},
                routine=True,
            )
        extraction = self._extractor.extract(
            PcpCallOutcome,
            result.transcript,
            context=f"Call to {case.practitioner.practice} about a written order.",
            evidence_source=result.counterpart_text,
        )
        outcome = extraction.value
        return Proposal(
            task=task,
            summary=(
                f"Called {case.practitioner.practice}: "
                f"had request={outcome.office_had_request.value}, "
                f"will send={outcome.will_send_order.value}, "
                f"owner={outcome.order_owner_name.value}"
            ),
            draft=result.transcript,
            payload={"answered": True, "outcome": outcome.model_dump(mode="json")},
            signals=extraction_signals(extraction),
        )

    def commit(self, proposal: Proposal, case: Case, final_text: str | None) -> None:
        order = case.order
        order.calls_made += 1
        now = self._clock.now()
        practice = case.practitioner.practice

        if not proposal.payload["answered"]:
            order.next_follow_up_at = self._calendar.next_open(now + self._settings.no_answer_retry)
            self._recorder.record(case, Track.ORDER, "no_answer", f"{practice}: no answer")
            return

        outcome = PcpCallOutcome.model_validate(proposal.payload["outcome"])
        if outcome.order_owner_name.value:
            order.owner_name = outcome.order_owner_name.value
        if outcome.office_fax_number.value:
            case.practitioner.fax = outcome.office_fax_number.value
        if order.status is OrderStatus.NEEDED:
            order.move_to(OrderStatus.REQUESTED)
        days = max(1, outcome.expected_business_days.value or 0)
        if not outcome.will_send_order.value:
            days = self._settings.order_follow_up_business_days
        order.next_follow_up_at = self._calendar.add_business_days(now, days)

        owner = f" Owner: {order.owner_name}." if order.owner_name else ""
        if order.calls_made == 1:
            lead = "Requested the signed written order."
        elif outcome.office_had_request.value is False:
            lead = "Office had no record of our request (it fell in a hole); re-requested."
        else:
            lead = "Office confirmed it has our request."
        self._recorder.record(
            case,
            Track.ORDER,
            "order_requested",
            f"{lead}{owner} Follow up {order.next_follow_up_at:%a %b %d} if nothing arrives.",
        )

    def _brief(self, case: Case) -> CallBrief:
        order = case.order
        facts = [
            f"Patient: {case.patient.name}, age {case.patient.age}, seen by "
            f"{case.practitioner.name} on {case.visit_date:%B %d, %Y}.",
            f"{case.practitioner.name} gave a verbal order for a standard manual wheelchair "
            "at that visit; it is noted in the chart.",
            "Medicare needs a signed standard written order with: "
            f"{_required_order_elements(case)}.",
            f"The office should fax the signed order to the care team at {case.care_team_fax}.",
        ]
        goal = (
            "Get the signed written order for the patient's wheelchair sent to the care team, "
            "and find out which person at the office owns it."
        )
        if order.status is OrderStatus.REQUESTED:
            goal = (
                "Follow up: we requested the signed written order and have not received it. " + goal
            )
        elif order.status is OrderStatus.CORRECTION_REQUESTED:
            problems = "; ".join(order.validation_failures)
            goal = (
                "Follow up on a corrected written order. The order we received had problems "
                f"({problems}) and we faxed a correction request. " + goal
            )
        if order.owner_name:
            facts.append(
                f"Last time, {order.owner_name} at the office was handling it; ask for them."
            )
        questions = [
            "Who at the office handles equipment (DME) orders?",
            "Will you fax the signed order, and in how many business days?",
        ]
        if case.practitioner.fax is None:
            questions.append("What fax number should we use to send documents to the office?")
        if order.status is OrderStatus.NEEDED:
            facts.append("This is our first request for the order; we have not asked before.")
        else:
            questions.insert(0, "Do you have our earlier request for the written order?")
        return CallBrief(
            counterpart=case.practitioner.practice,
            goal=goal,
            facts=facts,
            questions=questions,
        )


class ReviewOrderHandler:
    """Read a received document and validate it as a written order (rules are code-only)."""

    def __init__(self, extractor: Extractor, recorder: Recorder) -> None:
        self._extractor = extractor
        self._recorder = recorder

    def prepare(self, task: Task, case: Case) -> Proposal:
        document = next(d for d in case.order.documents if d.document_id == task.subject)
        extraction = self._extractor.extract(
            OrderDocumentFields,
            document.text,
            context="A document received by fax. Read it as a written order for medical equipment.",
        )
        evaluation = ORDER_RULES.evaluate(self._review(case, extraction.value))
        reasons = "; ".join(evaluation.reasons()) or "all elements present"
        return Proposal(
            task=task,
            summary=f"Read order {document.document_id}: {evaluation.verdict.value} ({reasons})",
            draft=document.text,
            payload={"fields": extraction.value.model_dump(mode="json")},
            signals=extraction_signals(extraction),
        )

    def commit(self, proposal: Proposal, case: Case, final_text: str | None) -> None:
        order = case.order
        document = next(d for d in order.documents if d.document_id == proposal.task.subject)
        document.reviewed = True
        if order.status is OrderStatus.VALIDATED:
            self._recorder.record(
                case, Track.ORDER, "document_ignored", "Extra document ignored: order already valid"
            )
            return

        fields = OrderDocumentFields.model_validate(proposal.payload["fields"])
        order.move_to(OrderStatus.RECEIVED)
        for withdrawn in case.withdraw_pending_approvals(TaskKind.SEND_ORDER_CORRECTION.value):
            self._recorder.record(
                case,
                Track.APPROVAL,
                "approval_withdrawn",
                f"Withdrawn, a new order arrived first: {withdrawn.summary}",
            )
        evaluation = ORDER_RULES.evaluate(self._review(case, fields))
        if evaluation.verdict is Verdict.PASS:
            order.move_to(OrderStatus.VALIDATED)
            order.validated_fields = fields
            order.validated_document_id = document.document_id
            order.validation_failures = []
            self._recorder.record(
                case,
                Track.ORDER,
                "order_validated",
                f"Written order valid: {case.equipment.hcpcs}, signed, NPI checks out",
            )
            case.queue_patient_update(
                Milestone.ORDER_VALIDATED,
                {
                    "update": f"{case.practitioner.name}'s signed order for your wheelchair "
                    "has been received and checked.",
                    "next_step": (
                        f"We are now booking delivery with {selected.supplier.name}."
                        if (selected := case.selected_lead())
                        else "We are still finding a supplier near you that can provide it."
                    ),
                },
            )
        else:
            order.move_to(OrderStatus.NEEDS_CORRECTION)
            order.validation_failures = evaluation.reasons()
            self._recorder.record(
                case,
                Track.ORDER,
                "order_rejected",
                "Written order has problems: " + "; ".join(order.validation_failures),
            )

    def _review(self, case: Case, fields: OrderDocumentFields) -> OrderReview:
        return OrderReview(
            fields=fields,
            patient_name=case.patient.name,
            visit_date=case.visit_date,
            expected_hcpcs=case.equipment.hcpcs,
        )


class OrderCorrectionHandler:
    """Draft and send a targeted correction request to the PCP office."""

    def __init__(
        self,
        writer: Writer,
        outbox: DocumentOutbox,
        recorder: Recorder,
        clock: Clock,
        calendar: BusinessCalendar,
    ) -> None:
        self._writer = writer
        self._outbox = outbox
        self._recorder = recorder
        self._clock = clock
        self._calendar = calendar

    def prepare(self, task: Task, case: Case) -> Proposal:
        facts = {
            "to": f"{case.practitioner.name}, {case.practitioner.practice}"
            + (f", attention {case.order.owner_name}" if case.order.owner_name else ""),
            "patient": case.patient.name,
            "problems_found": "; ".join(case.order.validation_failures),
            "corrected_order_must_include": _required_order_elements(case),
        }
        draft = self._writer.draft(
            prompts.ORDER_CORRECTION_FAX,
            "Write the fax requesting a corrected written order.",
            facts,
        )
        signals: frozenset[Signal] = frozenset()
        if case.equipment.hcpcs not in draft:
            # The one fact the office must not miss; fall back to a template if it is absent.
            draft = "\n".join(f"{key}: {value}" for key, value in facts.items())
            signals = frozenset({Signal.DRAFT_FAILED_GUARD})
        return Proposal(
            task=task,
            summary=f"Correction fax to {case.practitioner.practice}",
            draft=draft,
            signals=signals,
            editable=True,
        )

    def commit(self, proposal: Proposal, case: Case, final_text: str | None) -> None:
        order = case.order
        order.move_to(OrderStatus.CORRECTION_REQUESTED)  # raises if the case moved on
        order.corrections_requested += 1
        self._outbox.send(
            case.practitioner.fax or case.practitioner.phone, final_text or proposal.draft
        )
        order.next_follow_up_at = self._calendar.add_business_days(self._clock.now(), 1)
        self._recorder.record(
            case,
            Track.ORDER,
            "correction_requested",
            f"Correction fax sent ({order.corrections_requested}): "
            + "; ".join(order.validation_failures),
        )
