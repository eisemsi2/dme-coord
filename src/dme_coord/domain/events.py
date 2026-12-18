"""Case events: the append-only record of what happened and why."""

from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class Track(StrEnum):
    CASE = "case"
    ORDER = "order"
    SUPPLIER = "supplier"
    PATIENT = "patient"
    APPROVAL = "approval"


class Event(BaseModel):
    model_config = ConfigDict(frozen=True)

    case_id: str
    at: datetime
    track: Track
    kind: str
    message: str
    data: dict[str, Any] = Field(default_factory=dict)
