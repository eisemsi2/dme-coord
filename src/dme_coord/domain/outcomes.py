"""What the extractor is asked to pull out of calls and documents.

These schemas belong to the domain because the rules consume them. Each is also sent to the
LLM as a structured-output schema, so field descriptions double as extraction instructions.
"""

from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field

from dme_coord.domain.evidence import Evidenced

_COMMITMENTS = (
    "Promises OUR caller made that need a human's sign-off: agreeing to pay anything, accepting "
    "a price or deposit, or accepting equipment other than what was asked for. Following up, "
    "calling back, or faxing the order are part of the plan and are NOT commitments. "
    "Empty list if none."
)


class _Schema(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    INFORMATIONAL: ClassVar[frozenset[str]] = frozenset()
    """Fields no decision depends on; failing their evidence check is not a warning."""


class SupplierScreeningOutcome(_Schema):
    """Facts from a first call to a supplier: can they serve this patient at all?"""

    INFORMATIONAL = frozenset({"contact_name", "earliest_delivery_business_days"})

    taking_new_medicare_patients: Evidenced[bool] = Field(
        description="Did the supplier say they are taking new Medicare patients?"
    )
    accepts_assignment: Evidenced[bool] = Field(
        description="Did the supplier say they accept Medicare assignment?"
    )
    k0001_in_stock: Evidenced[bool] = Field(
        description="Did the supplier say a standard manual wheelchair (K0001) is in stock?"
    )
    serves_patient_area: Evidenced[bool] = Field(
        description="Did the supplier say they deliver to the patient's ZIP code or area?"
    )
    earliest_delivery_business_days: Evidenced[int] = Field(
        description="How many business days until they could deliver, as a number."
    )
    contact_name: Evidenced[str] = Field(description="Name of the person we spoke with.")
    commitments_made_by_caller: list[str] = Field(default_factory=list, description=_COMMITMENTS)


class SupplierHandoffOutcome(_Schema):
    """Facts from the handoff call: re-verify, confirm billing code, book delivery."""

    INFORMATIONAL = frozenset({"contact_name", "supplier_fax_number"})

    still_in_stock: Evidenced[bool] = Field(
        description="Did the supplier confirm the K0001 wheelchair is still available?"
    )
    billing_code_confirmed: Evidenced[str] = Field(
        description="The HCPCS code the supplier said they will bill, e.g. 'K0001'."
    )
    delivery_date: Evidenced[str] = Field(
        description=(
            "The delivery date the supplier agreed to, as YYYY-MM-DD. Resolve relative dates "
            "('Thursday') using the call date given in the instructions."
        )
    )
    contact_name: Evidenced[str] = Field(description="Name of the person we spoke with.")
    supplier_fax_number: Evidenced[str] = Field(
        default_factory=Evidenced[str],
        description="The fax number the supplier gave for sending the signed order.",
    )
    commitments_made_by_caller: list[str] = Field(default_factory=list, description=_COMMITMENTS)


class PcpCallOutcome(_Schema):
    """Facts from a call to the PCP office about the written order."""

    INFORMATIONAL = frozenset({"order_owner_name", "expected_business_days", "office_fax_number"})

    office_had_request: Evidenced[bool] = Field(
        description="Did the office say they already had our request for the written order?"
    )
    will_send_order: Evidenced[bool] = Field(
        description="Did the office agree to send (fax) the signed written order?"
    )
    order_owner_name: Evidenced[str] = Field(
        description="Name of the person at the office who handles DME / equipment orders."
    )
    expected_business_days: Evidenced[int] = Field(
        description="How many business days the office said it would take, as a number."
    )
    office_fax_number: Evidenced[str] = Field(
        default_factory=Evidenced[str],
        description="The office's fax number for sending documents to them.",
    )
    commitments_made_by_caller: list[str] = Field(default_factory=list, description=_COMMITMENTS)


class OrderDocumentFields(_Schema):
    """Fields read from a written order document (fax or portal)."""

    beneficiary_name: Evidenced[str] = Field(description="Patient name on the order.")
    order_date: Evidenced[str] = Field(description="Order date, as YYYY-MM-DD.")
    item_description: Evidenced[str] = Field(description="Equipment described on the order.")
    hcpcs_code: Evidenced[str] = Field(description="HCPCS code on the order, e.g. 'K0001'.")
    quantity: Evidenced[int] = Field(description="Quantity ordered.")
    practitioner_name: Evidenced[str] = Field(description="Ordering practitioner's name.")
    practitioner_npi: Evidenced[str] = Field(description="Practitioner NPI, digits only.")
    is_signed: Evidenced[bool] = Field(
        description="True only if the document shows the practitioner's signature."
    )
