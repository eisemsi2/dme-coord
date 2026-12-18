"""In-memory storage adapters."""

from collections import defaultdict

from dme_coord.domain.events import Event
from dme_coord.domain.model import Case


class InMemoryCaseRepository:
    def __init__(self) -> None:
        self._cases: dict[str, Case] = {}

    def get(self, case_id: str) -> Case:
        # Hand out copies so callers can't change stored state without `save` (like a real DB).
        return self._cases[case_id].model_copy(deep=True)

    def save(self, case: Case) -> None:
        self._cases[case.case_id] = case.model_copy(deep=True)


class InMemoryEventStore:
    def __init__(self) -> None:
        self._events: dict[str, list[Event]] = defaultdict(list)

    def append(self, event: Event) -> None:
        self._events[event.case_id].append(event)

    def list(self, case_id: str) -> list[Event]:
        return list(self._events[case_id])
