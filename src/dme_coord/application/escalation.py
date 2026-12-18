"""Escalations: built by code from case state, never by an LLM (invariant I7)."""

from dme_coord.application.recorder import Recorder
from dme_coord.application.settings import Settings
from dme_coord.application.tasks import EscalationReason
from dme_coord.domain.events import Track
from dme_coord.domain.model import Case, Escalation
from dme_coord.ports import Clock


class EscalationService:
    def __init__(self, recorder: Recorder, settings: Settings, clock: Clock) -> None:
        self._recorder = recorder
        self._settings = settings
        self._clock = clock

    def escalate(self, case: Case, reason: EscalationReason, detail: str = "") -> None:
        attempted, needed = self._content(case, reason, detail)
        escalation = Escalation(
            reason=reason.value.replace("_", " "),
            attempted=attempted,
            needed=needed,
            raised_at=self._clock.now(),
        )
        case.escalate(escalation)
        self._recorder.record(
            case,
            Track.CASE,
            "escalated",
            f"ESCALATED: {escalation.reason}. Needed: {escalation.needed}",
            attempted=attempted,
        )

    def _content(self, case: Case, reason: EscalationReason, detail: str) -> tuple[list[str], str]:
        order = case.order
        practice = case.practitioner.practice
        match reason:
            case EscalationReason.SUPPLIERS_EXHAUSTED:
                attempted = [
                    f"{lead.supplier.name} ({lead.distance_km:.1f} km): {lead.status.value}"
                    + (f" ({'; '.join(lead.notes)})" if lead.notes else "")
                    for lead in case.leads
                ]
                needed = (
                    f"Find a supplier beyond {self._settings.search_radius_km:.0f} km, or decide "
                    "whether one of the disqualified suppliers is acceptable."
                )
            case EscalationReason.ORDER_UNRESPONSIVE:
                attempted = [
                    f"{order.calls_made} calls to {practice}",
                    f"order owner: {order.owner_name or 'never identified'}",
                ]
                needed = (
                    f"Get the signed order another way: {practice}'s portal, a visit, or ask the "
                    "patient to call her doctor."
                )
            case EscalationReason.ORDER_CORRECTIONS_EXHAUSTED:
                attempted = [
                    f"{order.corrections_requested} correction requests to {practice}",
                    "last problems: " + "; ".join(order.validation_failures),
                ]
                needed = (
                    f"Speak with {case.practitioner.name} directly about what the order must say."
                )
            case EscalationReason.LLM_FAILURE | EscalationReason.APPROVAL_REJECTED:
                attempted = [detail or "automated step could not complete"]
                needed = (
                    "Complete this step by hand. Automation stops at an escalation; "
                    "resuming it is not built yet."
                )
        first_name = case.patient.name.split()[0]
        return attempted, f"{needed} Then tell {first_name} that a person is handling it."
