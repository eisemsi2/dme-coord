"""The extractor: text -> schema, then evidence verification by code.

It is a separate LLM call from the caller, so the agent that held the conversation never
grades its own work.
"""

from dataclasses import dataclass

from pydantic import BaseModel

from dme_coord.application.agents import prompts
from dme_coord.domain.evidence import verify_evidence
from dme_coord.ports import LLMClient, LLMRole


@dataclass(frozen=True)
class Extraction[M: BaseModel]:
    value: M
    rejected_fields: list[str]


class Extractor:
    def __init__(self, llm: LLMClient) -> None:
        self._llm = llm

    def extract[M: BaseModel](
        self, schema: type[M], source: str, context: str, evidence_source: str | None = None
    ) -> Extraction[M]:
        """Read `source` into `schema`. Quotes are verified against `evidence_source` (for a
        call: the other party's lines only), defaulting to the whole source."""
        text = f"{context}\n\n<source>\n{source}\n</source>"
        raw = self._llm.extract(
            role=LLMRole.EXTRACTOR, system=prompts.EXTRACTOR, text=text, schema=schema
        )
        verified, rejected = verify_evidence(raw, evidence_source or source)
        return Extraction(value=verified, rejected_fields=rejected)
