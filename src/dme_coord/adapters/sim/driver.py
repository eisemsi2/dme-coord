"""MOCK: drives simulated time. In production a workflow engine's timers call `tick`."""

from datetime import timedelta

from dme_coord.adapters.sim.world import SimulatedClock
from dme_coord.application.coordinator import Coordinator
from dme_coord.domain.model import Case


class SimulationDriver:
    def __init__(
        self, coordinator: Coordinator, clock: SimulatedClock, step: timedelta = timedelta(hours=1)
    ) -> None:
        self._coordinator = coordinator
        self._clock = clock
        self._step = step

    def run(self, case_id: str, max_days: int) -> Case:
        deadline = self._clock.now() + timedelta(days=max_days)
        case = self._coordinator.tick(case_id)
        while case.is_open and self._clock.now() < deadline:
            self._clock.advance(self._step)
            case = self._coordinator.tick(case_id)
        return case
