"""MOCK: the simulated outside world. Implements the clock, phone, fax and patient ports.

Production replacements: system clock, a telephony provider with a voice agent, an eFax or
EHR integration, and an SMS provider.
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta

from dme_coord.adapters.sim.scenario import CallScript, Scenario
from dme_coord.ports import ChatMessage, InboundDocument, LLMClient, LLMRole

PERSONA_SYSTEM = """\
You are role-playing {name}, answering a phone call. This is a simulation used to test a care
coordination system; stay fully in character.

Today is {today}. You picked up and said: "{greeting}"

Your situation (these facts are fixed; never contradict or add to them):
{persona}

Rules:
- Reply with only the words you say out loud: one to three short sentences.
- If the caller asks something your situation does not cover, say you would have to check.
- When the caller says goodbye, say a short goodbye.
"""


class SimulatedClock:
    def __init__(self, start: datetime) -> None:
        self._now = start

    def now(self) -> datetime:
        return self._now

    def advance(self, step: timedelta) -> None:
        self._now += step


class PersonaSession:
    """One call with an LLM-played party."""

    def __init__(self, llm: LLMClient, system: str, greeting: str) -> None:
        self._llm = llm
        self._system = system
        self._greeting = greeting
        self._history: list[ChatMessage] = []

    @property
    def greeting(self) -> str:
        return self._greeting

    def say(self, utterance: str) -> str | None:
        self._history.append(ChatMessage("user", utterance))
        reply = self._llm.complete(
            role=LLMRole.PERSONA, system=self._system, messages=self._history
        ).strip()
        self._history.append(ChatMessage("assistant", reply))
        return reply


@dataclass(frozen=True)
class _ScheduledDocument:
    document: InboundDocument


class SimulatedWorld:
    """Phone network, fax machine and patient phone, driven by one scenario."""

    def __init__(self, scenario: Scenario, llm: LLMClient, clock: SimulatedClock) -> None:
        self._scenario = scenario
        self._llm = llm
        self._clock = clock
        self._call_attempts: dict[str, int] = defaultdict(int)
        self._faxes_received: dict[str, int] = defaultdict(int)
        self._scheduled: list[_ScheduledDocument] = []
        self.patient_inbox: list[str] = []
        self.faxes_sent: list[tuple[str, str]] = []

    # --- PhoneNetwork ------------------------------------------------------------------------

    def dial(self, number: str) -> PersonaSession | None:
        party = self._scenario.parties.get(number)
        attempt = self._call_attempts[number]
        self._call_attempts[number] += 1
        if party is None:
            return None  # not in the scenario: the phone just rings
        script = party.call(attempt)
        if not script.answer:
            return None
        self._react(script, from_number=number)
        greeting = script.greeting or f"{party.name}, how can I help you?"
        today = f"{self._clock.now():%A, %B} {self._clock.now().day}, {self._clock.now().year}"
        system = PERSONA_SYSTEM.format(
            name=party.name, today=today, greeting=greeting, persona=script.persona
        )
        return PersonaSession(self._llm, system, greeting)

    # --- DocumentOutbox ---------------------------------------------------------------------------

    def send(self, to: str, text: str) -> None:
        self.faxes_sent.append((to, text))
        phone = self._phone_for(to)
        party = self._scenario.parties.get(phone) if phone else None
        if party is None or phone is None:
            return  # a number nobody in the scenario owns: the fax goes nowhere
        index = self._faxes_received[phone]
        self._faxes_received[phone] += 1
        if index < len(party.fax_reactions):
            self._react(party.fax_reactions[index], from_number=phone)

    def _phone_for(self, number: str) -> str | None:
        """Parties are keyed by phone; a fax may be addressed to their fax line instead."""
        if number in self._scenario.parties:
            return number
        return next((phone for phone, p in self._scenario.parties.items() if p.fax == number), None)

    # --- DocumentInbox -----------------------------------------------------------------------

    def collect(self) -> list[InboundDocument]:
        now = self._clock.now()
        due = [s for s in self._scheduled if s.document.received_at <= now]
        self._scheduled = [s for s in self._scheduled if s.document.received_at > now]
        return [s.document for s in due]

    def deliver_fax(self, document_id: str, from_number: str, text: str) -> None:
        """Test hook: a fax nobody in the scenario script sends, arriving now."""
        self._scheduled.append(
            _ScheduledDocument(
                InboundDocument(
                    document_id=document_id,
                    from_number=from_number,
                    text=text,
                    received_at=self._clock.now(),
                )
            )
        )

    # --- PatientChannel ----------------------------------------------------------------------

    def send_to_patient(self, text: str) -> None:
        self.patient_inbox.append(text)

    # --- internals ---------------------------------------------------------------------------

    def _react(self, script: CallScript, from_number: str) -> None:
        if script.sends_document is None:
            return
        arrives = self._clock.now() + timedelta(hours=script.document_delay_hours)
        self._scheduled.append(
            _ScheduledDocument(
                InboundDocument(
                    document_id=script.sends_document,
                    from_number=from_number,
                    text=self._scenario.documents[script.sends_document],
                    received_at=arrives,
                )
            )
        )


class SimulatedPatientPhone:
    """Adapts SimulatedWorld to the PatientChannel port."""

    def __init__(self, world: SimulatedWorld) -> None:
        self._world = world

    def send(self, text: str) -> None:
        self._world.send_to_patient(text)
