"""The caller agent: holds one phone conversation toward a fixed goal.

It only talks. It does not decide what the call means; the extractor and the rules do.
"""

from dataclasses import dataclass, field

from dme_coord.application.agents import prompts
from dme_coord.domain.calendar import BusinessCalendar
from dme_coord.ports import ChatMessage, Clock, LLMClient, LLMRole, PhoneNetwork


class OutsideBusinessHoursError(Exception):
    """Defence in depth for invariant I5: the planner should never let this happen."""


@dataclass(frozen=True)
class CallBrief:
    counterpart: str
    goal: str
    facts: list[str]
    questions: list[str]

    def system_prompt(self) -> str:
        return prompts.CALLER.format(
            counterpart=self.counterpart,
            goal=self.goal,
            facts="\n".join(f"- {fact}" for fact in self.facts),
            questions="\n".join(f"{i}. {q}" for i, q in enumerate(self.questions, start=1)),
            end_call=prompts.END_CALL,
        )


@dataclass(frozen=True)
class CallResult:
    answered: bool
    lines: list[str] = field(default_factory=list)

    @property
    def transcript(self) -> str:
        return "\n".join(self.lines)

    @property
    def counterpart_text(self) -> str:
        """Only what the other party said. Evidence must come from here, never from our
        own caller's questions."""
        return "\n".join(line for line in self.lines if not line.startswith("AGENT:"))


class CallAgent:
    def __init__(
        self,
        llm: LLMClient,
        phone: PhoneNetwork,
        calendar: BusinessCalendar,
        clock: Clock,
        max_turns: int = 10,
    ) -> None:
        self._llm = llm
        self._phone = phone
        self._calendar = calendar
        self._clock = clock
        self._max_turns = max_turns

    def call(self, number: str, brief: CallBrief) -> CallResult:
        if not self._calendar.is_open(self._clock.now()):
            raise OutsideBusinessHoursError(f"refusing to call {number} outside business hours")

        session = self._phone.dial(number)
        if session is None:
            return CallResult(answered=False)

        them = brief.counterpart.upper()
        lines = [f"{them}: {session.greeting}"]
        history = [ChatMessage("user", session.greeting)]
        system = brief.system_prompt()

        for _ in range(self._max_turns):
            reply = self._llm.complete(role=LLMRole.CALLER, system=system, messages=history)
            ending = prompts.END_CALL in reply
            utterance = reply.replace(prompts.END_CALL, "").strip()
            lines.append(f"AGENT: {utterance}")
            history.append(ChatMessage("assistant", utterance))
            if ending:
                break
            answer = session.say(utterance)
            if answer is None:
                lines.append(f"({brief.counterpart} hung up)")
                break
            lines.append(f"{them}: {answer}")
            history.append(ChatMessage("user", answer))
        return CallResult(answered=True, lines=lines)
