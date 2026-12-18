"""LLMClient backed by the Anthropic Messages API (real calls)."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

import anthropic
from anthropic.types.beta import (
    BetaAssistantMessageParam,
    BetaMessage,
    BetaUserMessageParam,
)
from pydantic import BaseModel

from dme_coord.ports import ChatMessage, LLMError, LLMRole

Effort = Literal["low", "medium", "high", "xhigh", "max"]

_FALLBACK_BETA = "server-side-fallback-2026-07-01"


@dataclass(frozen=True)
class ModelSettings:
    model: str
    effort: Effort


DEFAULT_MODELS: Mapping[LLMRole, ModelSettings] = {
    LLMRole.CALLER: ModelSettings("claude-opus-5-5", "low"),
    LLMRole.PERSONA: ModelSettings("claude-opus-5-5", "low"),
    LLMRole.EXTRACTOR: ModelSettings("claude-opus-5-5", "medium"),
    LLMRole.WRITER: ModelSettings("claude-opus-5-5", "low"),
}


def _to_param(message: ChatMessage) -> BetaUserMessageParam | BetaAssistantMessageParam:
    if message.role == "user":
        return BetaUserMessageParam(role="user", content=message.content)
    return BetaAssistantMessageParam(role="assistant", content=message.content)


class AnthropicLLM:
    def __init__(
        self,
        client: anthropic.Anthropic | None = None,
        models: Mapping[LLMRole, ModelSettings] = DEFAULT_MODELS,
        max_tokens: int = 16000,
    ) -> None:
        self._client = client or anthropic.Anthropic()
        self._models = models
        self._max_tokens = max_tokens

    def complete(self, *, role: LLMRole, system: str, messages: Sequence[ChatMessage]) -> str:
        settings = self._models[role]
        try:
            response = self._client.beta.messages.create(
                model=settings.model,
                max_tokens=self._max_tokens,
                system=system,
                messages=[_to_param(m) for m in messages],
                output_config={"effort": settings.effort},
                betas=[_FALLBACK_BETA],
                fallbacks="default",
            )
        except (anthropic.AuthenticationError, anthropic.PermissionDeniedError):
            raise  # configuration problem: stop the run, don't escalate the case
        except anthropic.APIError as error:
            raise LLMError(f"{role.value}: {error}") from error
        self._check_stop(response, role)
        return "".join(block.text for block in response.content if block.type == "text")

    def extract[M: BaseModel](self, *, role: LLMRole, system: str, text: str, schema: type[M]) -> M:
        settings = self._models[role]
        try:
            response = self._client.beta.messages.parse(
                model=settings.model,
                max_tokens=self._max_tokens,
                system=system,
                messages=[BetaUserMessageParam(role="user", content=text)],
                output_config={"effort": settings.effort},
                output_format=schema,
                betas=[_FALLBACK_BETA],
                fallbacks="default",
            )
        except (anthropic.AuthenticationError, anthropic.PermissionDeniedError):
            raise
        except anthropic.APIError as error:
            raise LLMError(f"{role.value}: {error}") from error
        self._check_stop(response, role)
        if response.parsed_output is None:
            raise LLMError(f"{role.value}: no structured output returned")
        return response.parsed_output

    @staticmethod
    def _check_stop(response: BetaMessage, role: LLMRole) -> None:
        if response.stop_reason == "refusal":
            raise LLMError(f"{role.value}: model declined the request")
        if response.stop_reason == "max_tokens":
            raise LLMError(f"{role.value}: response cut off at max_tokens")
