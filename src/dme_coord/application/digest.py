"""The morning digest: what an advocate reads at 08:00 instead of working the case."""

from collections import Counter

from dme_coord.domain.events import Event, Track
from dme_coord.domain.model import ApprovalStatus, Case


def build_digest(case: Case, overnight: list[Event]) -> str:
    """Summarise events since the last digest, plus what needs the advocate today."""
    work = [e for e in overnight if e.track is not Track.CASE and e.kind != "worked"]
    counts = Counter(event.track.value for event in work)
    activity = ", ".join(f"{n} {track}" for track, n in sorted(counts.items())) or "none"
    pending = [a for a in case.approvals if a.status is ApprovalStatus.PENDING]
    selected = case.selected_lead()

    lines = [
        f"Case {case.case_id} ({case.patient.name}): {case.status.value}",
        f"  Since last digest: {activity}",
        f"  Order: {case.order.status.value}",
        f"  Supplier: {selected.supplier.name if selected else 'none selected yet'}",
        f"  Waiting for your approval: {len(pending)}",
        *[f"    - {a.summary}" for a in pending],
    ]
    if case.escalation:
        lines.append(f"  ESCALATED: {case.escalation.reason}. {case.escalation.needed}")
    return "\n".join(lines)
