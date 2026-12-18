"""Business hours (invariant I5). All parties share one calendar in v0 (open question #6)."""

from dataclasses import dataclass
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

CENTRAL = ZoneInfo("America/Chicago")


@dataclass(frozen=True)
class BusinessCalendar:
    opens: time = time(9, 0)
    closes: time = time(17, 0)
    tz: ZoneInfo = CENTRAL

    def is_business_day(self, moment: datetime) -> bool:
        return moment.astimezone(self.tz).weekday() < 5

    def is_open(self, moment: datetime) -> bool:
        local = moment.astimezone(self.tz)
        return self.is_business_day(local) and self.opens <= local.time() < self.closes

    def next_open(self, moment: datetime) -> datetime:
        """The first moment at or after `moment` when phones are answered."""
        local = moment.astimezone(self.tz)
        if self.is_open(local):
            return local
        candidate = local.replace(
            hour=self.opens.hour, minute=self.opens.minute, second=0, microsecond=0
        )
        if local.time() >= self.opens:
            candidate += timedelta(days=1)
        while not self.is_business_day(candidate):
            candidate += timedelta(days=1)
        return candidate

    def add_business_days(self, moment: datetime, days: int) -> datetime:
        """Same wall-clock time `days` business days later, skipping weekends."""
        local = moment.astimezone(self.tz)
        remaining = days
        while remaining > 0:
            local += timedelta(days=1)
            if self.is_business_day(local):
                remaining -= 1
        return local
