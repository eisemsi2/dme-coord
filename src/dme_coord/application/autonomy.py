"""Autonomy policy: which proposals commit directly and which wait for a human.

Policy files live in `policies/*.toml`:

    name = "first deployment"
    downgrade_on = ["rejected_evidence", "caller_made_commitments"]

    [levels]
    screen_supplier = "agentic"
    send_order_correction = "approval"
"""

import tomllib
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Self

from dme_coord.application.tasks import Proposal, Signal, TaskKind


class AutonomyLevel(StrEnum):
    AGENTIC = "agentic"
    APPROVAL = "approval"


@dataclass(frozen=True)
class AutonomyPolicy:
    name: str
    levels: dict[TaskKind, AutonomyLevel]
    downgrade_on: frozenset[Signal]

    def level_for(self, proposal: Proposal) -> AutonomyLevel:
        if proposal.routine:
            return AutonomyLevel.AGENTIC
        level = self.levels.get(proposal.task.kind, AutonomyLevel.APPROVAL)
        if level is AutonomyLevel.AGENTIC and proposal.signals & self.downgrade_on:
            return AutonomyLevel.APPROVAL
        return level

    @classmethod
    def from_toml(cls, path: Path) -> Self:
        raw = tomllib.loads(path.read_text())
        return cls(
            name=raw["name"],
            levels={TaskKind(k): AutonomyLevel(v) for k, v in raw["levels"].items()},
            downgrade_on=frozenset(Signal(s) for s in raw.get("downgrade_on", [])),
        )
