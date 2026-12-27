"""Core value types shared by the engine. No Home Assistant imports."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any


class Mode(str, Enum):
    """Whether Tempera is allowed to act on the house."""

    OBSERVE = "observe"
    ACTIVE = "active"


class EventKind(str, Enum):
    DECISION = "decision"
    DEMAND_START = "demand_start"
    DEMAND_STOP = "demand_stop"
    BOILER_ON = "boiler_on"
    BOILER_OFF = "boiler_off"
    PRESET_CHANGE = "preset_change"
    EARLY_STOP = "early_stop"
    SAFETY = "safety"
    WINDOW = "window"
    LOCK = "lock"
    WOULD_CALL = "would_call"
    ERROR = "error"


@dataclass(frozen=True)
class Event:
    """One thing that happened, with a plain-English line and the numbers behind it."""

    ts: datetime
    kind: EventKind
    message: str
    room: str | None = None
    reason: str = ""
    data: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ts": self.ts.isoformat(),
            "kind": self.kind.value,
            "message": self.message,
            "room": self.room,
            "reason": self.reason,
            "data": self.data,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "Event":
        return cls(
            ts=datetime.fromisoformat(raw["ts"]),
            kind=EventKind(raw["kind"]),
            message=raw["message"],
            room=raw.get("room"),
            reason=raw.get("reason", ""),
            data=dict(raw.get("data", {})),
        )
