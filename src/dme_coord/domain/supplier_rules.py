"""Code-only decisions about suppliers. The LLM never decides who qualifies."""

from dataclasses import dataclass
from datetime import date

from dme_coord.domain.evidence import Evidenced
from dme_coord.domain.outcomes import SupplierHandoffOutcome, SupplierScreeningOutcome
from dme_coord.domain.rules import Rule, RuleSet, Verdict


def _confirmed(fact: Evidenced[bool], label: str) -> tuple[Verdict, str]:
    if fact.value is None:
        return Verdict.UNKNOWN, f"not confirmed on the call: {label}"
    if fact.value:
        return Verdict.PASS, label
    return Verdict.FAIL, f"no: {label}"


SCREENING_RULES: RuleSet[SupplierScreeningOutcome] = RuleSet(
    [
        Rule(
            "taking_new_medicare_patients",
            lambda o: _confirmed(o.taking_new_medicare_patients, "taking new Medicare patients"),
        ),
        Rule(
            "accepts_assignment",
            lambda o: _confirmed(o.accepts_assignment, "accepts Medicare assignment"),
        ),
        Rule("k0001_in_stock", lambda o: _confirmed(o.k0001_in_stock, "K0001 in stock")),
        Rule(
            "serves_patient_area",
            lambda o: _confirmed(o.serves_patient_area, "delivers to the patient's area"),
        ),
    ]
)


@dataclass(frozen=True)
class HandoffReview:
    outcome: SupplierHandoffOutcome
    order_hcpcs: str
    call_date: date


def _billing_code_matches(review: HandoffReview) -> tuple[Verdict, str]:
    said = review.outcome.billing_code_confirmed.value
    if said is None:
        return Verdict.UNKNOWN, "supplier did not confirm the billing code"
    if said.strip().upper() == review.order_hcpcs:
        return Verdict.PASS, f"supplier will bill {review.order_hcpcs}, matching the order"
    return Verdict.FAIL, f"supplier would bill {said}, order is {review.order_hcpcs}"


def _delivery_date_valid(review: HandoffReview) -> tuple[Verdict, str]:
    raw = review.outcome.delivery_date.value
    if raw is None:
        return Verdict.UNKNOWN, "no delivery date agreed"
    try:
        delivery = date.fromisoformat(raw)
    except ValueError:
        return Verdict.UNKNOWN, f"delivery date not understood: {raw!r}"
    if delivery < review.call_date:
        return Verdict.FAIL, f"delivery date {delivery} is in the past"
    return Verdict.PASS, f"delivery on {delivery}"


HANDOFF_RULES: RuleSet[HandoffReview] = RuleSet(
    [
        Rule("still_in_stock", lambda r: _confirmed(r.outcome.still_in_stock, "still in stock")),
        Rule("billing_code_matches_order", _billing_code_matches),
        Rule("delivery_date_valid", _delivery_date_valid),
    ]
)
