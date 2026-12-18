"""Whole-system runs over the real scenario files, with a scripted LLM (no network).

These check orchestration, not model quality: given what each party "said", does the case
end in the right place, with the right approvals and escalations?
"""

import re
from collections.abc import Callable

import pytest
from pydantic import BaseModel

from dme_coord.bootstrap import ROOT, App, RunConfig, build
from dme_coord.domain.evidence import Evidenced
from dme_coord.domain.model import ApprovalStatus, Case
from dme_coord.domain.outcomes import (
    OrderDocumentFields,
    PcpCallOutcome,
    SupplierHandoffOutcome,
    SupplierScreeningOutcome,
)
from dme_coord.domain.state import CaseStatus, LeadStatus
from tests.fakes import ExtractRule, ScriptedLLM

# Each scripted persona's greeting holds a phrase with their name; quoting it passes evidence
# verification (two words or more, spoken by the counterpart, never by our caller).
_SPOKEN = {
    "Tanya": "this is Tanya",
    "Maria": "this is Maria",
    "Luis": "this is Luis",
    "Priya": "this is Priya",
    "Jerome": "Jerome speaking",
    "Dana": "Dana speaking",
}


def q[T](value: T, quote: str) -> Evidenced[T]:
    return Evidenced[T](value=value, evidence=_SPOKEN.get(quote, quote))


def when(marker: str, result: Callable[[], BaseModel]) -> ExtractRule:
    return lambda text: result() if marker in text else None


def screening(
    name: str, *, new: bool = True, assignment: bool = True, stock: bool = True, area: bool = True
) -> SupplierScreeningOutcome:
    return SupplierScreeningOutcome(
        taking_new_medicare_patients=q(new, name),
        accepts_assignment=q(assignment, name),
        k0001_in_stock=q(stock, name),
        serves_patient_area=q(area, name),
        earliest_delivery_business_days=q(2, name),
        contact_name=q(name, name),
    )


def handoff(name: str) -> SupplierHandoffOutcome:
    return SupplierHandoffOutcome(
        still_in_stock=q(True, name),
        billing_code_confirmed=q("K0001", name),
        delivery_date=q("2026-12-31", name),
        contact_name=q(name, name),
    )


def read_order(text: str) -> OrderDocumentFields:
    """Deterministic stand-in for the LLM: parse 'Label: value' lines, quoting them."""

    def field(label: str) -> Evidenced[str]:
        match = re.search(rf"{label}:\s*(.+?)(?:\s{{2,}}|$)", text, re.MULTILINE)
        return q(match.group(1).strip(), match.group(0).strip()) if match else Evidenced[str]()

    npi = re.search(r"NPI:\s*(\d+)", text)
    return OrderDocumentFields(
        beneficiary_name=field("Patient"),
        order_date=field("Order date"),
        item_description=field("Item"),
        hcpcs_code=field("HCPCS"),
        quantity=q(1, "Quantity: 1"),
        practitioner_name=field("Ordering practitioner"),
        practitioner_npi=q(npi.group(1), npi.group(0)) if npi else Evidenced[str](),
        is_signed=q(True, "Electronically signed"),
    )


def pcp(owner: str | None, will_send: bool | None, had_request: bool) -> Callable[[], BaseModel]:
    marker = owner or "Tanya"
    return lambda: PcpCallOutcome(
        office_had_request=q(had_request, marker),
        will_send_order=Evidenced[bool]() if will_send is None else q(will_send, marker),
        order_owner_name=q(owner, owner) if owner else Evidenced[str](),
        expected_business_days=q(2 if owner is None else 0, marker),
    )


MESSY_RULES: dict[type[BaseModel], list[ExtractRule]] = {
    SupplierScreeningOutcome: [
        when("Jerome", lambda: screening("Jerome", new=False)),
        when("Priya", lambda: screening("Priya", assignment=False)),
        when("Dana", lambda: screening("Dana")),
        when("Luis", lambda: screening("Luis")),
    ],
    SupplierHandoffOutcome: [when("Luis", lambda: handoff("Luis"))],
    PcpCallOutcome: [
        when("Tanya", pcp(owner=None, will_send=None, had_request=False)),
        when("Maria", pcp(owner="Maria", will_send=True, had_request=False)),
    ],
    OrderDocumentFields: [read_order],
}

DEAD_END_RULES: dict[type[BaseModel], list[ExtractRule]] = {
    SupplierScreeningOutcome: [
        when("Jerome", lambda: screening("Jerome", new=False)),
        when("Luis", lambda: screening("Luis", stock=False)),
        when("Priya", lambda: screening("Priya", assignment=False)),
        when("Dana", lambda: screening("Dana", area=False)),
    ],
    PcpCallOutcome: [when("Maria", pcp(owner="Maria", will_send=True, had_request=True))],
    OrderDocumentFields: [read_order],
}


def run(
    scenario: str, policy: str, rules: dict[type[BaseModel], list[ExtractRule]]
) -> tuple[App, Case]:
    config = RunConfig(
        scenario=ROOT / "scenarios" / f"{scenario}.toml",
        policy=ROOT / "policies" / f"{policy}.toml",
    )
    app = build(config, llm=ScriptedLLM(rules))
    case = app.intake.open_case(app.new_case)
    return app, app.driver.run(case.case_id, max_days=14)


def lead_status(case: Case, name_prefix: str) -> LeadStatus:
    return next(lead.status for lead in case.leads if lead.supplier.name.startswith(name_prefix))


@pytest.fixture(autouse=True)
def quiet(capsys: pytest.CaptureFixture[str]) -> None:
    """The console timeline prints; keep test output clean."""


def test_messy_week_finishes_without_a_human_beyond_one_approval() -> None:
    app, case = run("messy", "first_deployment", MESSY_RULES)

    assert case.status is CaseStatus.DELIVERY_SCHEDULED
    assert lead_status(case, "Northside") is LeadStatus.DISQUALIFIED  # not taking new patients
    assert lead_status(case, "Belmont") is LeadStatus.DISQUALIFIED  # no assignment
    assert lead_status(case, "Halsted") is LeadStatus.GHOSTED  # said yes, went silent
    assert lead_status(case, "Prairie") is LeadStatus.DELIVERY_SCHEDULED  # fallback
    # Once a supplier qualified, nobody further down the list was called.
    assert lead_status(case, "Lincoln Park") is LeadStatus.NOT_CONTACTED

    # The wrong-code order led to exactly one correction fax, held for the advocate.
    assert [(a.task_kind, a.status) for a in case.approvals] == [
        ("send_order_correction", ApprovalStatus.APPROVED)
    ]
    # Started, supplier found (Halsted), order checked, supplier changed (Prairie), delivery.
    assert [u.milestone.value for u in case.patient_updates] == [
        "case_started",
        "supplier_found",
        "order_validated",
        "supplier_changed",
        "delivery_scheduled",
    ]
    assert all(u.sent for u in case.patient_updates)
    changed = case.patient_updates[3].facts
    assert changed["previous_supplier"].startswith("Halsted")
    assert "stopped returning our calls" in changed["why"]
    sent_to = [number for number, _ in app.world.faxes_sent]
    assert sent_to == ["(312) 555-0198", "(773) 555-0211"]  # correction to PCP; order to supplier
    # The supplier gets the signed order the PCP sent, word for word, not our summary of it.
    signed = case.validated_order_document()
    assert signed is not None
    assert app.world.faxes_sent[-1][1] == signed.text


def test_fax_from_an_unknown_sender_is_not_read_as_an_order() -> None:
    """Review 3.7: a supplier's delivery note must not be reviewed as a written order."""
    config = RunConfig(
        scenario=ROOT / "scenarios" / "messy.toml",
        policy=ROOT / "policies" / "first_deployment.toml",
    )
    app = build(config, llm=ScriptedLLM(MESSY_RULES))
    case = app.intake.open_case(app.new_case)
    app.world.deliver_fax("stray", from_number="(773) 555-0211", text="Delivery note #4471")

    case = app.driver.run(case.case_id, max_days=14)

    assert all(d.document_id != "stray" for d in case.order.documents)
    assert case.status is CaseStatus.DELIVERY_SCHEDULED


def test_north_star_policy_needs_no_approvals() -> None:
    _, case = run("messy", "north_star", MESSY_RULES)

    assert case.status is CaseStatus.DELIVERY_SCHEDULED
    assert case.approvals == []


def test_today_policy_holds_everything_but_still_finishes() -> None:
    _, case = run("messy", "today", MESSY_RULES)

    assert case.status is CaseStatus.DELIVERY_SCHEDULED
    assert all(a.status is ApprovalStatus.APPROVED for a in case.approvals)
    assert len(case.approvals) > 5


def test_i7_dead_end_escalates_with_full_handoff() -> None:
    _, case = run("dead_end", "first_deployment", DEAD_END_RULES)

    assert case.status is CaseStatus.ESCALATED
    assert case.escalation is not None
    assert case.escalation.reason == "suppliers exhausted"
    assert len(case.escalation.attempted) == len(case.leads)
    assert all(lead.status is LeadStatus.DISQUALIFIED for lead in case.leads)
