"""Event recording and fan-out (Observer pattern).

Handlers record what happened; subscribers (the event store, the console timeline) react.
The coordinator does not know who is listening.
"""

from collections.abc import Callable
from typing import Any

from dme_coord.domain.events import Event, Track
from dme_coord.domain.model import Case
from dme_coord.ports import Clock

Subscriber = Callable[[Event], None]


class EventBus:
    def __init__(self) -> None:
        self._subscribers: list[Subscriber] = []

    def subscribe(self, subscriber: Subscriber) -> None:
        self._subscribers.append(subscriber)

    def publish(self, event: Event) -> None:
        for subscriber in self._subscribers:
            subscriber(event)


class Recorder:
    """Stamps events with the case and the current time, then publishes them."""

    def __init__(self, bus: EventBus, clock: Clock) -> None:
        self._bus = bus
        self._clock = clock

    def record(self, case: Case, track: Track, kind: str, message: str, **data: Any) -> None:
        self._bus.publish(
            Event(
                case_id=case.case_id,
                at=self._clock.now(),
                track=track,
                kind=kind,
                message=message,
                data=data,
            )
        )
