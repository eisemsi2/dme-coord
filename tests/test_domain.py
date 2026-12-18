"""Domain tests: transition tables, evidence, rules, calendar, guards. No I/O, no LLM."""

from datetime import date, datetime

import pytest
from pydantic import ValidationError

from dme_coord.domain.calendar import CENTRAL, BusinessCalendar
from dme_coord.domain.evidence import Evidenced, verify_evidence
from dme_coord.domain.messaging import unexpected_numbers
from dme_coord.domain.model import Escalation, SupplierLead
from dme_coord.domain.npi import is_valid_npi
from dme_coord.domain.order_rules import ORDER_RULES, OrderReview
from dme_coord.domain.outcomes import (
    OrderDocumentFields,
    SupplierHandoffOutcome,
    SupplierScreeningOutcome,
)
from dme_coord.domain.rules import Verdict
from dme_coord.domain.state import InvalidTransitionError, LeadStatus, OrderStatus
from dme_coord.domain.supplier_rules import HANDOFF_RULES, SCREENING_RULES, HandoffReview
from tests.factories import make_case, make_supplier


def said[T](value: T, quote: str = "quoted") -> Evidenced[T]:
    return Evidenced[T](value=value, evidence=quote)


def unknown[T]() -> Evidenced[T]:
    return Evidenced[T]()


# --- I1: only legal transitions -------------------------------------------------------------


def test_i1_order_cannot_skip_to_validated() -> None:
    case = make_case()
    with pytest.raises(InvalidTransitionError):
        case.order.move_to(OrderStatus.VALIDATED)


def test_i1_terminal_lead_cannot_be_revived() -> None:
    lead = SupplierLead(supplier=make_supplier(), distance_km=1.0)
    lead.move_to(LeadStatus.DISQUALIFIED)
    with pytest.raises(InvalidTransitionError):
        lead.move_to(LeadStatus.QUALIFIED)


def test_case_selects_nearest_qualified_supplier() -> None:
    case = make_case()
    far = SupplierLead(supplier=make_supplier("far"), distance_km=9.0)
    near = SupplierLead(supplier=make_supplier("near"), distance_km=2.0)
    for lead in (far, near):
        lead.move_to(LeadStatus.QUALIFIED)
    case.leads = [far, near]

    selected = case.select_supplier_if_none()

    assert selected is not None
    assert selected.supplier.supplier_id == "near"
    assert case.select_supplier_if_none() is None  # already have one


# --- I2: evidence must be in the source -----------------------------------------------------


def test_i2_fact_with_quote_in_transcript_is_kept() -> None:
    transcript = "SUPPLIER: Yes, we accept Medicare assignment on all wheelchairs."
    outcome = _screening(accepts_assignment=said(True, "we accept   medicare assignment"))

    verified, rejected = verify_evidence(outcome, transcript)

    assert verified.accepts_assignment.value is True
    assert "accepts_assignment" not in rejected


def test_i2_fact_with_invented_quote_becomes_unknown() -> None:
    transcript = "SUPPLIER: We have chairs in stock."
    outcome = _screening(accepts_assignment=said(True, "we accept assignment"))

    verified, rejected = verify_evidence(outcome, transcript)

    assert verified.accepts_assignment.value is None
    assert "accepts_assignment" in rejected


# --- Supplier rules -------------------------------------------------------------------------


def _screening(**overrides: object) -> SupplierScreeningOutcome:
    fields: dict[str, object] = {
        "taking_new_medicare_patients": said(True),
        "accepts_assignment": said(True),
        "k0001_in_stock": said(True),
        "serves_patient_area": said(True),
        "earliest_delivery_business_days": said(3),
        "contact_name": said("Dana"),
    }
    fields.update(overrides)
    return SupplierScreeningOutcome.model_validate(fields)


def test_supplier_qualifies_when_all_requirements_confirmed() -> None:
    assert SCREENING_RULES.evaluate(_screening()).verdict is Verdict.PASS


def test_supplier_not_accepting_assignment_is_disqualified() -> None:
    evaluation = SCREENING_RULES.evaluate(_screening(accepts_assignment=said(False)))
    assert evaluation.verdict is Verdict.FAIL
    assert "accepts Medicare assignment" in evaluation.reasons()[0]


def test_unconfirmed_requirement_is_unknown_not_fail() -> None:
    evaluation = SCREENING_RULES.evaluate(_screening(k0001_in_stock=unknown()))
    assert evaluation.verdict is Verdict.UNKNOWN


# --- I3: handoff requires matching billing code ---------------------------------------------


def _handoff(code: str, delivery: str = "2026-12-21") -> HandoffReview:
    outcome = SupplierHandoffOutcome(
        still_in_stock=said(True),
        billing_code_confirmed=said(code),
        delivery_date=said(delivery),
        contact_name=said("Dana"),
    )
    return HandoffReview(outcome=outcome, order_hcpcs="K0001", call_date=date(2026, 12, 17))


def test_i3_handoff_passes_with_matching_code() -> None:
    assert HANDOFF_RULES.evaluate(_handoff("k0001")).verdict is Verdict.PASS


def test_i3_handoff_fails_on_billing_code_mismatch() -> None:
    assert HANDOFF_RULES.evaluate(_handoff("K0003")).verdict is Verdict.FAIL


def test_handoff_fails_on_past_delivery_date() -> None:
    assert HANDOFF_RULES.evaluate(_handoff("K0001", "2026-12-01")).verdict is Verdict.FAIL


# --- Order rules ----------------------------------------------------------------------------


def _order(**overrides: object) -> OrderReview:
    fields: dict[str, object] = {
        "beneficiary_name": said("MARTINEZ, ELEANOR"),
        "order_date": said("2026-12-15"),
        "item_description": said("Standard manual wheelchair"),
        "hcpcs_code": said("K0001"),
        "quantity": said(1),
        "practitioner_name": said("Sarah Chen, MD"),
        "practitioner_npi": said("1234567893"),
        "is_signed": said(True),
    }
    fields.update(overrides)
    return OrderReview(
        fields=OrderDocumentFields.model_validate(fields),
        patient_name="Eleanor Martinez",
        visit_date=date(2026, 12, 14),
        expected_hcpcs="K0001",
    )


def test_valid_order_passes() -> None:
    assert ORDER_RULES.evaluate(_order()).verdict is Verdict.PASS


def test_wrong_hcpcs_code_fails_with_specific_reason() -> None:
    evaluation = ORDER_RULES.evaluate(_order(hcpcs_code=said("K0003")))
    assert evaluation.verdict is Verdict.FAIL
    assert [r.rule for r in evaluation.failures] == ["item_matches"]


def test_unsigned_order_fails() -> None:
    assert ORDER_RULES.evaluate(_order(is_signed=said(False))).verdict is Verdict.FAIL


def test_description_is_enough_when_code_missing() -> None:
    assert ORDER_RULES.evaluate(_order(hcpcs_code=unknown())).verdict is Verdict.PASS


def test_npi_check_digit() -> None:
    assert is_valid_npi("1234567893")
    assert not is_valid_npi("1234567890")


# --- I5: business hours ---------------------------------------------------------------------


def test_i5_calendar_closed_at_night_and_weekends() -> None:
    calendar = BusinessCalendar()
    assert calendar.is_open(datetime(2026, 12, 14, 10, tzinfo=CENTRAL))  # Monday
    assert not calendar.is_open(datetime(2026, 12, 14, 20, tzinfo=CENTRAL))
    assert not calendar.is_open(datetime(2026, 12, 19, 10, tzinfo=CENTRAL))  # Saturday


def test_next_open_skips_weekend() -> None:
    friday_evening = datetime(2026, 12, 18, 18, tzinfo=CENTRAL)
    assert BusinessCalendar().next_open(friday_evening) == datetime(2026, 12, 21, 9, tzinfo=CENTRAL)


def test_add_business_days_skips_weekend() -> None:
    thursday = datetime(2026, 12, 17, 10, tzinfo=CENTRAL)
    assert BusinessCalendar().add_business_days(thursday, 2).date() == date(2026, 12, 21)


# --- I6: numbers in patient messages come from code -----------------------------------------


def test_i6_invented_number_is_flagged() -> None:
    facts = "delivery_date: December 21, 2026; coinsurance_percent: 20"
    assert unexpected_numbers("You'll pay 20% and it arrives December 21.", facts) == set()
    assert unexpected_numbers("You'll pay about $45.", facts) == {"45"}


# --- I7: escalations are complete -----------------------------------------------------------


def test_i7_escalation_requires_what_was_tried() -> None:
    with pytest.raises(ValidationError):
        Escalation(
            reason="suppliers exhausted",
            attempted=[],
            needed="find a supplier",
            raised_at=datetime(2026, 12, 14, tzinfo=CENTRAL),
        )


# --- I2, hardened after review: whose words, and how many ---------------------------------


def test_i2_one_word_quote_is_not_evidence() -> None:
    outcome = _screening(accepts_assignment=said(True, "Yes"))
    verified, rejected = verify_evidence(outcome, "SUPPLIER: Yes.")
    assert verified.accepts_assignment.value is None
    assert "accepts_assignment" in rejected


def test_i2_our_own_question_is_not_evidence() -> None:
    """The handler verifies against the counterpart's lines only (CallResult.counterpart_text);
    a quote that exists only in our caller's question must fail."""
    from dme_coord.application.agents.call_agent import CallResult

    call = CallResult(
        answered=True,
        lines=[
            "SUPPLIER: Hello.",
            "AGENT: Will you bill Medicare under HCPCS K0001?",
            "SUPPLIER: Let me check.",
        ],
    )
    outcome = _screening(accepts_assignment=said(True, "bill Medicare under HCPCS K0001"))
    verified, _ = verify_evidence(outcome, call.counterpart_text)
    assert verified.accepts_assignment.value is None


# --- Review findings: descriptions that contradict the item, numbers spelled out ------------


def test_non_standard_description_does_not_pass_as_standard() -> None:
    order = _order(hcpcs_code=unknown(), item_description=said("Non-standard wheelchair"))
    assert ORDER_RULES.evaluate(order).verdict is Verdict.FAIL


def test_code_with_contradicting_description_fails() -> None:
    """K0001 with "Power wheelchair" is an ambiguous order; the supplier cannot bill it."""
    order = _order(item_description=said("Power wheelchair"))
    evaluation = ORDER_RULES.evaluate(order)
    assert evaluation.verdict is Verdict.FAIL
    assert any("contradicts" in reason for reason in evaluation.reasons())


def test_description_with_extra_detail_still_passes() -> None:
    order = _order(item_description=said("Standard manual wheelchair, adult, 18 inch seat"))
    assert ORDER_RULES.evaluate(order).verdict is Verdict.PASS


def test_i6_spelled_out_numbers_and_weekdays_are_caught() -> None:
    facts = "delivery_date: Tuesday, December 22\nwhat_you_pay: you pay the other 20%"
    assert unexpected_numbers("You pay twenty percent.", facts) == {"twenty"}
    assert unexpected_numbers("Delivery is on Wednesday, December 22.", facts) == {"wednesday"}
    assert unexpected_numbers("Delivery is Tuesday, December 22.", facts) == set()


def test_i6_pronoun_one_is_not_a_number() -> None:
    """From a live recording: the guard rejected this sentence over the word "one"."""
    draft = "Next, we are finding a supplier near you, and we will be in touch once we have one."
    assert unexpected_numbers(draft, "next_step: We are still finding a supplier.") == set()
    assert unexpected_numbers("It costs one hundred dollars.", "") == {"hundred"}


# --- I2, polarity: a "yes" quoted from a "no" ------------------------------------------------


def test_i2_yes_backed_by_a_negative_quote_becomes_unknown() -> None:
    """The quote is real, but it says the opposite of the value. Ask again; don't guess."""
    source = "SUPPLIER: No, we don't accept Medicare assignment."
    outcome = _screening(accepts_assignment=said(True, "we don't accept Medicare assignment"))
    verified, rejected = verify_evidence(outcome, source)
    assert verified.accepts_assignment.value is None
    assert "accepts_assignment" in rejected


def test_i2_no_backed_by_a_negative_quote_is_kept() -> None:
    source = "SUPPLIER: Unfortunately, we're out of standard manual wheelchairs."
    outcome = _screening(k0001_in_stock=said(False, "we're out of standard manual wheelchairs"))
    verified, rejected = verify_evidence(outcome, source)
    assert verified.k0001_in_stock.value is False
    assert "k0001_in_stock" not in rejected
