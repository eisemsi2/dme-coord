"""Written order validation, code only.

Elements follow the CMS standard written order (42 CFR 410.38). CMS accepts the practitioner's
name or NPI; we require both because the supplier needs the NPI on the claim.
"""

import re
from dataclasses import dataclass
from datetime import date

from dme_coord.domain.npi import is_valid_npi
from dme_coord.domain.outcomes import OrderDocumentFields
from dme_coord.domain.rules import Rule, RuleSet, Verdict

ACCEPTED_DESCRIPTIONS = ("standard manual wheelchair", "standard wheelchair")


@dataclass(frozen=True)
class OrderReview:
    fields: OrderDocumentFields
    patient_name: str
    visit_date: date
    expected_hcpcs: str


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z]+", text.lower())


# Words that name a different item. "Non-standard wheelchair" contains "standard wheelchair",
# so a substring test alone would accept it.
CONFLICTING_WORDS = frozenset(
    _words(
        "non power powered motorized electric scooter lightweight ultralightweight heavy "
        "duty bariatric hemi transport tilt reclining pediatric"
    )
)


def _beneficiary_matches(review: OrderReview) -> tuple[Verdict, str]:
    name = review.fields.beneficiary_name.value
    if name is None:
        return Verdict.FAIL, "patient name missing on the order"
    expected = _words(review.patient_name)
    found = set(_words(name))
    if expected[0] in found and expected[-1] in found:
        return Verdict.PASS, "patient name matches"
    return Verdict.FAIL, f"order is for {name!r}, not {review.patient_name}"


def _order_date_valid(review: OrderReview) -> tuple[Verdict, str]:
    raw = review.fields.order_date.value
    if raw is None:
        return Verdict.FAIL, "order date missing"
    try:
        order_date = date.fromisoformat(raw)
    except ValueError:
        return Verdict.FAIL, f"order date not readable: {raw!r}"
    if order_date < review.visit_date:
        return Verdict.FAIL, f"order date {order_date} is before the visit on {review.visit_date}"
    return Verdict.PASS, "order date valid"


def _describes_expected_item(description: str) -> bool:
    """Whole-word match on an accepted phrase, with no word that names another item."""
    words = _words(description)
    text = " ".join(words)
    if CONFLICTING_WORDS & set(words):
        return False
    return any(f" {phrase} " in f" {text} " for phrase in ACCEPTED_DESCRIPTIONS)


def _item_matches(review: OrderReview) -> tuple[Verdict, str]:
    code = review.fields.hcpcs_code.value
    description = review.fields.item_description.value or ""
    if code is not None:
        if code.strip().upper() != review.expected_hcpcs:
            return Verdict.FAIL, (
                f"order says HCPCS {code} ({description or 'no description'}); "
                f"needs {review.expected_hcpcs} standard manual wheelchair"
            )
        if description and not _describes_expected_item(description):
            return Verdict.FAIL, (
                f"item description {description!r} contradicts HCPCS {review.expected_hcpcs} "
                "(standard manual wheelchair)"
            )
        return Verdict.PASS, f"item is {review.expected_hcpcs}"
    if _describes_expected_item(description):
        return Verdict.PASS, "item description matches a standard manual wheelchair"
    return Verdict.FAIL, f"item {description!r} does not match a {review.expected_hcpcs}"


def _quantity_valid(review: OrderReview) -> tuple[Verdict, str]:
    quantity = review.fields.quantity.value
    if quantity == 1:
        return Verdict.PASS, "quantity 1"
    return Verdict.FAIL, f"quantity must be 1, found {quantity}"


def _practitioner_named(review: OrderReview) -> tuple[Verdict, str]:
    if review.fields.practitioner_name.value:
        return Verdict.PASS, "practitioner named"
    return Verdict.FAIL, "practitioner name missing"


def _npi_valid(review: OrderReview) -> tuple[Verdict, str]:
    npi = review.fields.practitioner_npi.value
    if npi is None:
        return Verdict.FAIL, "practitioner NPI missing"
    if is_valid_npi(npi):
        return Verdict.PASS, "NPI valid"
    return Verdict.FAIL, f"NPI {npi} fails the check digit"


def _signed(review: OrderReview) -> tuple[Verdict, str]:
    if review.fields.is_signed.value is True:
        return Verdict.PASS, "signed"
    return Verdict.FAIL, "order is not signed by the practitioner"


ORDER_RULES: RuleSet[OrderReview] = RuleSet(
    [
        Rule("beneficiary_matches", _beneficiary_matches),
        Rule("order_date_valid", _order_date_valid),
        Rule("item_matches", _item_matches),
        Rule("quantity_valid", _quantity_valid),
        Rule("practitioner_named", _practitioner_named),
        Rule("npi_valid", _npi_valid),
        Rule("signed", _signed),
    ]
)
