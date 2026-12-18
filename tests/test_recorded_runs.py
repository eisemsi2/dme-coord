"""Replay the recorded live runs: the only tests that exercise real model output.

Deterministic and offline. A recording goes stale when a prompt or schema changes; then
re-record it (README, "Run with real model calls") rather than loosening these checks.
"""

import pytest

from dme_coord.bootstrap import ROOT, RunConfig, build
from dme_coord.domain.state import CaseStatus, LeadStatus

RECORDED = [
    ("messy", "first_deployment", CaseStatus.DELIVERY_SCHEDULED),
    ("messy", "north_star", CaseStatus.DELIVERY_SCHEDULED),
    ("messy", "today", CaseStatus.DELIVERY_SCHEDULED),
    ("dead_end", "first_deployment", CaseStatus.ESCALATED),
]


@pytest.fixture(autouse=True)
def quiet(capsys: pytest.CaptureFixture[str]) -> None:
    """The console timeline prints; keep test output clean."""


@pytest.mark.parametrize(("scenario", "policy", "ending"), RECORDED)
def test_recorded_run_reaches_expected_ending(
    scenario: str, policy: str, ending: CaseStatus
) -> None:
    config = RunConfig(
        scenario=ROOT / "scenarios" / f"{scenario}.toml",
        policy=ROOT / "policies" / f"{policy}.toml",
    )
    if not config.cassette_path().exists():
        pytest.skip(f"no recording for {scenario}/{policy}")
    app = build(config)
    case = app.driver.run(app.intake.open_case(app.new_case).case_id, max_days=14)

    assert case.status is ending
    if ending is CaseStatus.DELIVERY_SCHEDULED:
        booked = [lead for lead in case.leads if lead.status is LeadStatus.DELIVERY_SCHEDULED]
        assert len(booked) == 1
        assert all(update.sent for update in case.patient_updates)
    else:
        assert case.escalation is not None
        assert not any(lead.status is LeadStatus.DELIVERY_SCHEDULED for lead in case.leads)
