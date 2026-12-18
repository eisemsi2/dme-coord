"""The writer: turns code-supplied facts into a message. It never supplies facts itself."""

from collections.abc import Mapping

from dme_coord.ports import ChatMessage, LLMClient, LLMRole


def render_facts(facts: Mapping[str, str]) -> str:
    return "\n".join(f"- {key}: {value}" for key, value in facts.items())


class Writer:
    def __init__(self, llm: LLMClient) -> None:
        self._llm = llm

    def draft(self, system: str, purpose: str, facts: Mapping[str, str]) -> str:
        request = f"{purpose}\n\nFacts:\n{render_facts(facts)}"
        return self._llm.complete(
            role=LLMRole.WRITER, system=system, messages=[ChatMessage("user", request)]
        ).strip()
