"""Patient track: plain-language updates at milestones (invariant I6 guards the numbers)."""

from dme_coord.application.agents import prompts
from dme_coord.application.agents.writer import Writer, render_facts
from dme_coord.application.recorder import Recorder
from dme_coord.application.tasks import Proposal, Signal, Task
from dme_coord.domain.events import Track
from dme_coord.domain.messaging import unexpected_numbers
from dme_coord.domain.model import Case, Milestone, PatientUpdate
from dme_coord.ports import PatientChannel

_PURPOSE = {
    Milestone.CASE_STARTED: "Tell the patient we have started arranging the equipment.",
    Milestone.SUPPLIER_FOUND: "Tell the patient we found a supplier.",
    Milestone.SUPPLIER_CHANGED: "Tell the patient we had to switch suppliers, and why.",
    Milestone.ORDER_VALIDATED: "Tell the patient the doctor's order is in and checked.",
    Milestone.DELIVERY_SCHEDULED: "Tell the patient delivery is booked and what they will pay.",
}


def _update(case: Case, key: str) -> PatientUpdate:
    return next(u for u in case.patient_updates if u.key == key)


def plain_message(first_name: str, facts: dict[str, str]) -> str:
    """Code-written fallback when a draft fails the number guard: every fact, labelled."""
    lines = [f"Hello {first_name}, an update from your care team:"]
    lines += [f"{key.replace('_', ' ').capitalize()}: {value}" for key, value in facts.items()]
    return "\n".join(lines)


class PatientUpdateHandler:
    def __init__(self, writer: Writer, channel: PatientChannel, recorder: Recorder) -> None:
        self._writer = writer
        self._channel = channel
        self._recorder = recorder

    def prepare(self, task: Task, case: Case) -> Proposal:
        update = _update(case, task.subject)
        first_name = case.patient.name.split()[0]
        facts = {"patient_first_name": first_name, **update.facts}
        draft = self._writer.draft(prompts.PATIENT_MESSAGE, _PURPOSE[update.milestone], facts)
        signals: frozenset[Signal] = frozenset()
        invented = unexpected_numbers(draft, render_facts(facts))
        if invented:
            # The model added a number we did not give it. Send code-written text instead.
            draft = plain_message(first_name, update.facts)
            signals = frozenset({Signal.DRAFT_FAILED_GUARD})
        return Proposal(
            task=task,
            summary=f"Patient update: {update.milestone.value}",
            draft=draft,
            signals=signals,
            editable=True,
        )

    def commit(self, proposal: Proposal, case: Case, final_text: str | None) -> None:
        text = final_text or proposal.draft
        self._channel.send(text)
        _update(case, proposal.task.subject).sent = True
        self._recorder.record(case, Track.PATIENT, "patient_messaged", text)
