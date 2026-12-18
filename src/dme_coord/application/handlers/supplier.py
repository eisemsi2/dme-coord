"""Supplier track: screening calls and the handoff call."""

from datetime import date

from dme_coord.application.agents.call_agent import CallAgent, CallBrief
from dme_coord.application.agents.extractor import Extractor
from dme_coord.application.handlers.base import extraction_signals
from dme_coord.application.recorder import Recorder
from dme_coord.application.settings import Settings
from dme_coord.application.tasks import Proposal, Task
from dme_coord.domain.calendar import BusinessCalendar
from dme_coord.domain.events import Track
from dme_coord.domain.model import Case, Milestone, SupplierLead
from dme_coord.domain.outcomes import SupplierHandoffOutcome, SupplierScreeningOutcome
from dme_coord.domain.rules import Evaluation, Verdict
from dme_coord.domain.state import LeadStatus, OrderStatus
from dme_coord.domain.supplier_rules import HANDOFF_RULES, SCREENING_RULES, HandoffReview
from dme_coord.ports import Clock, DocumentOutbox


def _explain(evaluation: Evaluation) -> str:
    """Why a rule set did not pass: the failures if any, otherwise what is still unknown."""
    shown = evaluation.failures or evaluation.unknowns
    return "; ".join(result.reason for result in shown)


def _no_answer(task: Task, lead: SupplierLead) -> Proposal:
    return Proposal(
        task=task,
        summary=f"No answer at {lead.supplier.name}",
        draft="",
        payload={"answered": False},
        routine=True,
    )


def select_next_supplier(case: Case, recorder: Recorder) -> None:
    """After a supplier drops out, pick the nearest qualified backup, if any."""
    selected = case.select_supplier_if_none()
    if selected is not None:
        recorder.record(
            case,
            Track.SUPPLIER,
            "supplier_selected",
            f"Selected {selected.supplier.name} ({selected.distance_km:.1f} km)",
        )
        tell_patient_about_supplier(case, selected)


def tell_patient_about_supplier(case: Case, lead: SupplierLead) -> None:
    """Queue the patient text for a newly selected supplier: first find, or a switch."""
    name = lead.supplier.name
    previous = case.supplier_told_to_patient()
    if previous == name:
        return
    next_step = (
        "We will now book delivery with them."
        if case.order.status is OrderStatus.VALIDATED
        else f"Once {case.practitioner.name}'s office sends the signed order, "
        "we will book delivery."
    )
    if previous is None:
        case.queue_patient_update(
            Milestone.SUPPLIER_FOUND,
            {"supplier": name, "supplier_accepts_assignment": "yes", "next_step": next_step},
        )
        return
    case.queue_patient_update(
        Milestone.SUPPLIER_CHANGED,
        {
            "previous_supplier": previous,
            "why": _why_switched(case, previous),
            "supplier": name,
            "supplier_accepts_assignment": "yes",
            "next_step": next_step,
        },
        key=f"supplier_changed:{lead.supplier.supplier_id}",
    )


def _why_switched(case: Case, previous: str) -> str:
    lead = next(lead for lead in case.leads if lead.supplier.name == previous)
    if lead.status is LeadStatus.GHOSTED:
        return f"{previous} stopped returning our calls, so we moved to another supplier."
    return f"{previous} could no longer provide the wheelchair, so we moved to another supplier."


class ScreeningHandler:
    """First call to a supplier: can they serve this patient?"""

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
        lead = case.lead(task.subject)
        result = self._caller.call(lead.supplier.phone, self._brief(case, lead))
        if not result.answered:
            return _no_answer(task, lead)

        extraction = self._extractor.extract(
            SupplierScreeningOutcome,
            result.transcript,
            context=f"Screening call to {lead.supplier.name}, a medical equipment supplier.",
            evidence_source=result.counterpart_text,
        )
        evaluation = SCREENING_RULES.evaluate(extraction.value)
        return Proposal(
            task=task,
            summary=(
                f"Screened {lead.supplier.name}: {evaluation.verdict.value}"
                + (f" ({_explain(evaluation)})" if evaluation.reasons() else "")
            ),
            draft=result.transcript,
            payload={"answered": True, "outcome": extraction.value.model_dump(mode="json")},
            signals=extraction_signals(extraction),
        )

    def commit(self, proposal: Proposal, case: Case, final_text: str | None) -> None:
        lead = case.lead(proposal.task.subject)
        lead.screening_calls += 1
        name = lead.supplier.name

        if not proposal.payload["answered"]:
            if lead.screening_calls >= self._settings.max_screening_calls:
                lead.notes.append(f"unreachable after {lead.screening_calls} calls")
                lead.move_to(LeadStatus.DISQUALIFIED)
                self._recorder.record(
                    case, Track.SUPPLIER, "supplier_unreachable", f"{name}: unreachable, dropped"
                )
            else:
                lead.move_to(LeadStatus.NO_ANSWER)
                lead.next_attempt_at = self._clock.now() + self._settings.no_answer_retry
                self._recorder.record(
                    case, Track.SUPPLIER, "no_answer", f"{name}: no answer, will retry"
                )
            return

        outcome = SupplierScreeningOutcome.model_validate(proposal.payload["outcome"])
        lead.screening = outcome
        evaluation = SCREENING_RULES.evaluate(outcome)
        reasons = _explain(evaluation)

        if evaluation.verdict is Verdict.PASS:
            lead.move_to(LeadStatus.QUALIFIED)
            self._recorder.record(
                case,
                Track.SUPPLIER,
                "supplier_qualified",
                f"{name}: qualified (new Medicare patients, assignment, K0001 in stock, "
                "delivers to the area)",
            )
            select_next_supplier(case, self._recorder)
        elif evaluation.verdict is Verdict.FAIL:
            lead.notes.append(reasons)
            lead.move_to(LeadStatus.DISQUALIFIED)
            self._recorder.record(
                case, Track.SUPPLIER, "supplier_disqualified", f"{name}: disqualified: {reasons}"
            )
        elif lead.status is LeadStatus.NEEDS_CALLBACK:
            lead.notes.append(f"still unconfirmed after callback: {reasons}")
            lead.move_to(LeadStatus.DISQUALIFIED)
            self._recorder.record(
                case,
                Track.SUPPLIER,
                "supplier_disqualified",
                f"{name}: still could not confirm after a callback ({reasons})",
            )
        else:
            lead.move_to(LeadStatus.NEEDS_CALLBACK)
            lead.next_attempt_at = self._calendar.next_open(
                self._clock.now() + self._settings.no_answer_retry
            )
            self._recorder.record(
                case, Track.SUPPLIER, "needs_callback", f"{name}: call back to confirm: {reasons}"
            )

    def _brief(self, case: Case, lead: SupplierLead) -> CallBrief:
        return CallBrief(
            counterpart=lead.supplier.name,
            goal="Find out whether this supplier can provide a standard manual wheelchair "
            "to a new Medicare patient.",
            facts=[
                "The patient has Original Medicare Part B and no supplemental plan.",
                f"Equipment: {case.equipment.description.lower()}, HCPCS {case.equipment.hcpcs}.",
                f"The patient lives in ZIP code {case.patient.zip_code}.",
                "Her doctor has given a verbal order; we are getting the signed written order.",
            ],
            questions=[
                "Are you taking new Medicare patients?",
                "Do you accept Medicare assignment?",
                f"Do you have a {case.equipment.hcpcs} standard manual wheelchair in stock?",
                f"Do you deliver to ZIP code {case.patient.zip_code}?",
                "How many business days until you could deliver?",
                "Who am I speaking with?",
            ],
        )


class HandoffHandler:
    """Call the selected supplier with the validated order: re-verify, confirm code, book."""

    def __init__(
        self,
        caller: CallAgent,
        extractor: Extractor,
        outbox: DocumentOutbox,
        recorder: Recorder,
        settings: Settings,
        clock: Clock,
    ) -> None:
        self._caller = caller
        self._extractor = extractor
        self._outbox = outbox
        self._recorder = recorder
        self._settings = settings
        self._clock = clock

    def prepare(self, task: Task, case: Case) -> Proposal:
        lead = case.lead(task.subject)
        result = self._caller.call(lead.supplier.phone, self._brief(case, lead))
        if not result.answered:
            return _no_answer(task, lead)

        today = self._clock.now().date()
        extraction = self._extractor.extract(
            SupplierHandoffOutcome,
            result.transcript,
            context=f"Handoff call to {lead.supplier.name}. The call took place on "
            f"{today:%A}, {today.isoformat()}.",
            evidence_source=result.counterpart_text,
        )
        evaluation = HANDOFF_RULES.evaluate(self._review(case, extraction.value, today))
        return Proposal(
            task=task,
            summary=f"Handoff call to {lead.supplier.name}: {evaluation.verdict.value} "
            f"({'; '.join(r.reason for r in evaluation.results)})",
            draft=result.transcript,
            payload={"answered": True, "outcome": extraction.value.model_dump(mode="json")},
            signals=extraction_signals(extraction),
        )

    def commit(self, proposal: Proposal, case: Case, final_text: str | None) -> None:
        lead = case.lead(proposal.task.subject)
        lead.handoff_calls += 1
        name = lead.supplier.name

        if not proposal.payload["answered"]:
            if lead.handoff_calls >= self._settings.max_handoff_calls:
                lead.notes.append("agreed to serve, then stopped answering")
                lead.move_to(LeadStatus.GHOSTED)
                self._recorder.record(
                    case,
                    Track.SUPPLIER,
                    "supplier_ghosted",
                    f"{name}: said yes, now silent after {lead.handoff_calls} calls. Falling back.",
                )
                select_next_supplier(case, self._recorder)
            else:
                lead.next_attempt_at = self._clock.now() + self._settings.handoff_retry
                self._recorder.record(
                    case, Track.SUPPLIER, "no_answer", f"{name}: no answer on handoff call"
                )
            return

        today = self._clock.now().date()
        outcome = SupplierHandoffOutcome.model_validate(proposal.payload["outcome"])
        evaluation = HANDOFF_RULES.evaluate(self._review(case, outcome, today))
        reasons = _explain(evaluation)

        if evaluation.verdict is Verdict.PASS:
            assert outcome.delivery_date.value is not None  # guaranteed by HANDOFF_RULES
            delivery = date.fromisoformat(outcome.delivery_date.value)
            lead.delivery_date = delivery
            lead.fax_number = outcome.supplier_fax_number.value
            lead.move_to(LeadStatus.DELIVERY_SCHEDULED)
            signed_order = case.validated_order_document()
            assert signed_order is not None  # the planner only hands off a validated order
            fax_to = lead.fax_number or lead.supplier.phone
            self._outbox.send(fax_to, signed_order.text)
            self._recorder.record(
                case,
                Track.SUPPLIER,
                "delivery_scheduled",
                f"{name}: delivery booked for {delivery:%a %b %d}; bills "
                f"{case.equipment.hcpcs}; signed order faxed to {fax_to}",
            )
            case.queue_patient_update(
                Milestone.DELIVERY_SCHEDULED,
                {
                    "supplier": name,
                    "supplier_phone": lead.supplier.phone,
                    "delivery_date": f"{delivery:%A, %B} {delivery.day}",
                    "what_you_pay": "You will usually owe about 20% of the Medicare-approved "
                    "cost. The supplier accepts Medicare's approved price, so it cannot charge "
                    "you more than that. The supplier will confirm the exact amount with you.",
                    "patient_action": "Be home on the delivery day to receive the wheelchair.",
                },
            )
        elif (
            evaluation.verdict is Verdict.FAIL
            or lead.handoff_calls >= self._settings.max_handoff_calls
        ):
            lead.notes.append(f"failed at handoff: {reasons}")
            lead.move_to(LeadStatus.DISQUALIFIED)
            self._recorder.record(
                case, Track.SUPPLIER, "supplier_disqualified", f"{name}: handoff failed: {reasons}"
            )
            select_next_supplier(case, self._recorder)
        else:
            lead.next_attempt_at = self._clock.now() + self._settings.handoff_retry
            self._recorder.record(
                case, Track.SUPPLIER, "handoff_incomplete", f"{name}: call back to {reasons}"
            )

    def _review(self, case: Case, outcome: SupplierHandoffOutcome, today: date) -> HandoffReview:
        return HandoffReview(outcome=outcome, order_hcpcs=case.equipment.hcpcs, call_date=today)

    def _brief(self, case: Case, lead: SupplierLead) -> CallBrief:
        order = case.order.validated_fields
        order_line = (
            f"We have a signed written order from {order.practitioner_name.value} "
            f"(NPI {order.practitioner_npi.value}) dated {order.order_date.value} for one "
            f"standard manual wheelchair, HCPCS {case.equipment.hcpcs}."
            if order
            else ""
        )
        return CallBrief(
            counterpart=lead.supplier.name,
            goal="Hand over the patient's order and book delivery. You spoke with this "
            "supplier before and they said they could serve her.",
            facts=[
                f"Patient: {case.patient.name}, {case.patient.address}.",
                "Original Medicare Part B, no supplemental plan.",
                order_line,
                "We will fax the signed written order to them right after this call.",
            ],
            questions=[
                f"Is the {case.equipment.hcpcs} standard manual wheelchair still available?",
                f"Can you confirm you will bill Medicare under HCPCS {case.equipment.hcpcs}?",
                "What is the earliest delivery date? Get a specific date.",
                "What fax number should we send the signed order to?",
                "Who am I speaking with?",
            ],
        )
