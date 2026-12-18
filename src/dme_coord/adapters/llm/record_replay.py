"""Record/replay decorator around any LLMClient.

`record` calls the real model on a cache miss and saves the answer; `replay` never calls a
model and fails loudly on a miss. A recorded run replays identically, which makes the live
demo deterministic while still proving that the recorded answers came from a real model.
"""

import hashlib
import json
from collections.abc import Sequence
from enum import StrEnum
from pathlib import Path

from pydantic import BaseModel

from dme_coord.ports import ChatMessage, LLMClient, LLMRole


class CassetteMode(StrEnum):
    RECORD = "record"
    REPLAY = "replay"


class CassetteMissError(RuntimeError):
    """Replay asked for a request that was never recorded (a prompt or scenario changed)."""


class RecordReplayLLM:
    def __init__(self, path: Path, mode: CassetteMode, inner: LLMClient | None = None) -> None:
        if mode is CassetteMode.RECORD and inner is None:
            raise ValueError("record mode needs a real LLM client")
        self._path = path
        self._mode = mode
        self._inner = inner
        self._entries: dict[str, str] = json.loads(path.read_text()) if path.exists() else {}

    def complete(self, *, role: LLMRole, system: str, messages: Sequence[ChatMessage]) -> str:
        key = self._key("complete", role, system, [(m.role, m.content) for m in messages])
        if key not in self._entries:
            inner = self._require_inner(key)
            self._store(key, inner.complete(role=role, system=system, messages=messages))
        return self._entries[key]

    def extract[M: BaseModel](self, *, role: LLMRole, system: str, text: str, schema: type[M]) -> M:
        # The full JSON schema is part of the key: a changed field description is a new request.
        key = self._key("extract", role, system, text, schema.model_json_schema())
        if key not in self._entries:
            inner = self._require_inner(key)
            result = inner.extract(role=role, system=system, text=text, schema=schema)
            self._store(key, result.model_dump_json())
        return schema.model_validate_json(self._entries[key])

    def _require_inner(self, key: str) -> LLMClient:
        if self._mode is CassetteMode.REPLAY or self._inner is None:
            raise CassetteMissError(
                f"no recording for request {key[:12]} in {self._path}; re-record with --llm record"
            )
        return self._inner

    def _store(self, key: str, value: str) -> None:
        self._entries[key] = value
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._path.write_text(json.dumps(self._entries, indent=1, sort_keys=True))

    @staticmethod
    def _key(*parts: object) -> str:
        return hashlib.sha256(json.dumps(parts, default=str).encode()).hexdigest()
