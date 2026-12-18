"""Tunable limits. Kept in one place so the escalation behaviour is easy to read."""

from dataclasses import dataclass
from datetime import timedelta


@dataclass(frozen=True)
class Settings:
    search_radius_km: float = 25.0
    calls_per_hour: int = 3
    max_screening_calls: int = 3
    no_answer_retry: timedelta = timedelta(hours=2)
    max_order_calls: int = 4
    order_follow_up_business_days: int = 2
    max_order_corrections: int = 2
    max_handoff_calls: int = 2
    handoff_retry: timedelta = timedelta(hours=3)
    digest_hour: int = 8
