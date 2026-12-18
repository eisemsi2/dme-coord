"""Small builders for test data."""

from datetime import date

from dme_coord.domain.model import Case, Equipment, Patient, Practitioner, Supplier


def make_supplier(supplier_id: str = "s1", phone: str = "(312) 555-0100") -> Supplier:
    return Supplier(
        supplier_id=supplier_id,
        name=f"Supplier {supplier_id}",
        phone=phone,
        address="1 Test St, Chicago, IL 60625",
    )


def make_case() -> Case:
    return Case(
        case_id="case-1",
        patient=Patient(
            name="Eleanor Martinez",
            age=72,
            address="4821 N Damen Ave, Apt 2B, Chicago, IL 60625",
            zip_code="60625",
            medicare_plan="Original Medicare (Part B), no supplemental plan",
        ),
        practitioner=Practitioner(
            name="Dr. Sarah Chen", practice="Sunrise Family Medicine", phone="(312) 555-0198"
        ),
        equipment=Equipment(hcpcs="K0001", description="Standard manual wheelchair"),
        visit_date=date(2026, 12, 14),
        care_team_fax="(312) 555-0100",
    )
