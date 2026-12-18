"""Test doubles for the LLM port."""

from collections.abc import Callable, Sequence

from pydantic import BaseModel

from dme_coord.ports import ChatMessage, LLMRole

ExtractRule = Callable[[str], BaseModel | None]


class ScriptedLLM:
    """Caller hangs up politely at once; extraction answers come from rules matched on text.

    Each rule gets the extraction input text and returns a model instance, or None to pass.
    """

    def __init__(self, extract_rules: dict[type[BaseModel], list[ExtractRule]]) -> None:
        self._rules = extract_rules
        self.calls: list[LLMRole] = []

    def complete(self, *, role: LLMRole, system: str, messages: Sequence[ChatMessage]) -> str:
        self.calls.append(role)
        if role is LLMRole.CALLER:
            return "Thanks for your help, goodbye. [END CALL]"
        if role is LLMRole.WRITER:
            if "fax" in system:
                return "Please send a corrected order for HCPCS K0001, standard manual wheelchair."
            return "Hello Eleanor, here is an update on your wheelchair."
        return "Okay."

    def extract[M: BaseModel](self, *, role: LLMRole, system: str, text: str, schema: type[M]) -> M:
        self.calls.append(role)
        for rule in self._rules.get(schema, []):
            result = rule(text)
            if result is not None:
                assert isinstance(result, schema)
                return result
        raise AssertionError(f"no scripted extraction for {schema.__name__}")
