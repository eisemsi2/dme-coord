"""Ports: the interfaces between the application and the outside world.

The application depends only on these Protocols. Concrete adapters (simulated or real) are
chosen in `bootstrap.py`. Each port notes what implements it today and what would replace it.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Literal, Protocol

from pydantic import BaseModel

from dme_coord.domain.events import Event
from dme_coord.domain.geo import GeoPoint
from dme_coord.domain.model import Approval, Case, Supplier

# --- Time and storage -----------------------------------------------------------------------


class Clock(Protocol):
    """Today: SimulatedClock. Production: system clock / workflow engine timer."""

    def now(self) -> datetime: ...


class CaseRepository(Protocol):
    """Today: in-memory or JSON file. Production: Postgres."""

    def get(self, case_id: str) -> Case: ...

    def save(self, case: Case) -> None: ...


class EventStore(Protocol):
    """Today: in-memory or JSON Lines file. Production: an events table."""

    def append(self, event: Event) -> None: ...

    def list(self, case_id: str) -> list[Event]: ...


# --- Reference data -------------------------------------------------------------------------


class SupplierDirectory(Protocol):
    """Today: the CSV from the brief. Production: CMS supplier directory data."""

    def suppliers(self) -> list[Supplier]: ...


class Geocoder(Protocol):
    """Today: hand-entered coordinates. Production: a geocoding service."""

    def locate(self, address: str) -> GeoPoint | None: ...


# --- Communication channels -----------------------------------------------------------------


class CallSession(Protocol):
    @property
    def greeting(self) -> str:
        """What the other party says when they pick up."""
        ...

    def say(self, utterance: str) -> str | None:
        """Send one utterance; return the other party's reply, or None if they hung up."""
        ...


class PhoneNetwork(Protocol):
    """Today: LLM personas driven by a scenario. Production: telephony + voice agent."""

    def dial(self, number: str) -> CallSession | None:
        """Start a call. None means nobody answered."""
        ...


@dataclass(frozen=True)
class InboundDocument:
    document_id: str
    from_number: str
    text: str
    received_at: datetime


class DocumentInbox(Protocol):
    """Today: scenario documents released over time. Production: eFax / EHR portal."""

    def collect(self) -> list[InboundDocument]:
        """Documents that arrived since the last call. Each is returned once."""
        ...


class DocumentOutbox(Protocol):
    """Today: a simulated fax machine. Production: eFax, or the recipient's portal."""

    def send(self, to: str, text: str) -> None:
        """Send `text` to `to`: a fax number today; whatever address the adapter uses later."""
        ...


class PatientChannel(Protocol):
    """Today: printed and recorded. Production: SMS / voice call."""

    def send(self, text: str) -> None: ...


# --- LLM ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class ChatMessage:
    role: Literal["user", "assistant"]
    content: str


class LLMRole(StrEnum):
    """What a call is for. Adapters map roles to models and settings."""

    CALLER = "caller"
    PERSONA = "persona"
    EXTRACTOR = "extractor"
    WRITER = "writer"


class LLMClient(Protocol):
    """Today and production: Anthropic. Wrapped by a record/replay decorator for demos."""

    def complete(self, *, role: LLMRole, system: str, messages: Sequence[ChatMessage]) -> str: ...

    def extract[M: BaseModel](
        self, *, role: LLMRole, system: str, text: str, schema: type[M]
    ) -> M: ...


class LLMError(Exception):
    """The model refused or returned something unusable. Callers escalate, never guess."""


# --- Human in the loop ----------------------------------------------------------------------


class DecisionStatus(StrEnum):
    APPROVED = "approved"
    EDITED = "edited"
    REJECTED = "rejected"


@dataclass(frozen=True)
class Decision:
    status: DecisionStatus
    final_text: str | None = None
    note: str = ""


class ApprovalDesk(Protocol):
    """Where advocates review drafts. Today: auto-approve at 08:00, or a CLI prompt.
    Production: a review inbox (Slack, web)."""

    def review(self, approval: Approval, now: datetime) -> Decision | None:
        """A decision, or None if nobody has looked at it yet."""
        ...
