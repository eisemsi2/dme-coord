"""Approval desks: how a (simulated or real) advocate reviews held proposals."""

from datetime import datetime

from dme_coord.domain.calendar import BusinessCalendar
from dme_coord.domain.model import Approval
from dme_coord.ports import Decision, DecisionStatus


class MorningApprover:
    """MOCK advocate: asleep overnight, approves everything at the start of the workday.

    This models the realistic "advocate asleep" deployment: drafts wait until morning.
    """

    def __init__(self, calendar: BusinessCalendar, hour: int = 8) -> None:
        self._calendar = calendar
        self._hour = hour

    def review(self, approval: Approval, now: datetime) -> Decision | None:
        local = now.astimezone(self._calendar.tz)
        if local.hour == self._hour and self._calendar.is_business_day(local):
            return Decision(DecisionStatus.APPROVED)
        return None


class CliApprovalDesk:
    """A real person at the terminal, asked each morning at the given hour."""

    def __init__(self, calendar: BusinessCalendar, hour: int = 8) -> None:
        self._calendar = calendar
        self._hour = hour

    def review(self, approval: Approval, now: datetime) -> Decision | None:
        local = now.astimezone(self._calendar.tz)
        if local.hour != self._hour or not self._calendar.is_business_day(local):
            return None
        print(f"\n--- Approval needed: {approval.summary}\n{approval.draft}\n---")
        choice = input("[a]pprove, [e]dit, [r]eject? ").strip().lower()
        if choice.startswith("e"):
            return Decision(DecisionStatus.EDITED, final_text=input("Replacement text: "))
        if choice.startswith("r"):
            return Decision(DecisionStatus.REJECTED, note=input("Reason: "))
        return Decision(DecisionStatus.APPROVED)
