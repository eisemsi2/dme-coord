"""Record/replay must never serve a stale answer."""

from pathlib import Path

import pytest
from pydantic import BaseModel, Field

from dme_coord.adapters.llm.record_replay import CassetteMissError, CassetteMode, RecordReplayLLM
from dme_coord.ports import ChatMessage, LLMRole
from tests.fakes import ScriptedLLM


class Answer(BaseModel):
    value: str = Field(description="original description")


class AnswerChanged(BaseModel):
    value: str = Field(description="a changed description")


AnswerChanged.__name__ = "Answer"  # same name, different schema


def test_replays_what_was_recorded(tmp_path: Path) -> None:
    cassette = tmp_path / "c.json"
    inner = ScriptedLLM({Answer: [lambda _: Answer(value="yes")]})
    RecordReplayLLM(cassette, CassetteMode.RECORD, inner).extract(
        role=LLMRole.EXTRACTOR, system="s", text="t", schema=Answer
    )

    replayed = RecordReplayLLM(cassette, CassetteMode.REPLAY).extract(
        role=LLMRole.EXTRACTOR, system="s", text="t", schema=Answer
    )
    assert replayed.value == "yes"


def test_changed_prompt_is_a_miss(tmp_path: Path) -> None:
    cassette = tmp_path / "c.json"
    RecordReplayLLM(cassette, CassetteMode.RECORD, ScriptedLLM({})).complete(
        role=LLMRole.WRITER, system="v1", messages=[ChatMessage("user", "hi")]
    )
    with pytest.raises(CassetteMissError):
        RecordReplayLLM(cassette, CassetteMode.REPLAY).complete(
            role=LLMRole.WRITER, system="v2", messages=[ChatMessage("user", "hi")]
        )


def test_changed_schema_with_same_name_is_a_miss(tmp_path: Path) -> None:
    cassette = tmp_path / "c.json"
    inner = ScriptedLLM({Answer: [lambda _: Answer(value="yes")]})
    RecordReplayLLM(cassette, CassetteMode.RECORD, inner).extract(
        role=LLMRole.EXTRACTOR, system="s", text="t", schema=Answer
    )
    with pytest.raises(CassetteMissError):
        RecordReplayLLM(cassette, CassetteMode.REPLAY).extract(
            role=LLMRole.EXTRACTOR, system="s", text="t", schema=AnswerChanged
        )
