"""File-backed storage: one JSON file per case, one JSON Lines file per case's events."""

from pathlib import Path

from dme_coord.domain.events import Event
from dme_coord.domain.model import Case


class JsonCaseRepository:
    def __init__(self, directory: Path) -> None:
        self._directory = directory
        directory.mkdir(parents=True, exist_ok=True)

    def get(self, case_id: str) -> Case:
        return Case.model_validate_json(self._path(case_id).read_text())

    def save(self, case: Case) -> None:
        self._path(case.case_id).write_text(case.model_dump_json(indent=2))

    def _path(self, case_id: str) -> Path:
        return self._directory / f"{case_id}.json"


class JsonlEventStore:
    def __init__(self, directory: Path) -> None:
        self._directory = directory
        directory.mkdir(parents=True, exist_ok=True)

    def append(self, event: Event) -> None:
        with self._path(event.case_id).open("a") as file:
            file.write(event.model_dump_json() + "\n")

    def list(self, case_id: str) -> list[Event]:
        path = self._path(case_id)
        if not path.exists():
            return []
        return [Event.model_validate_json(line) for line in path.read_text().splitlines()]

    def _path(self, case_id: str) -> Path:
        return self._directory / f"{case_id}.events.jsonl"
