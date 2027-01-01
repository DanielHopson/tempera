"""Recent temperatures, kept for the graphs. No Home Assistant imports.

One sample per room every five minutes: [minute of the day, room temperature, target, asking for heat,
keeping warm]. Rows saved before 0.18.0 have no last item.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

SAMPLE_MINUTES = 5
KEEP_DAYS = 14


class History:
    def __init__(self, keep_days: int = KEEP_DAYS) -> None:
        self.keep_days = keep_days
        self.days: dict[str, dict[str, Any]] = {}

    def add(self, now: datetime, outdoor: float | None, rooms: dict[str, tuple]) -> bool:
        """Record at most once per five-minute slot. True if something was added."""
        key = now.date().isoformat()
        slot = (now.hour * 60 + now.minute) // SAMPLE_MINUTES * SAMPLE_MINUTES
        day = self.days.get(key)
        if day is None:
            day = self.days[key] = {"out": [], "rooms": {}}
            self.prune(now.date())
        added = False
        if outdoor is not None and (not day["out"] or day["out"][-1][0] < slot):
            day["out"].append([slot, round(outdoor, 1)])
            added = True
        for rid, (temp, target, heating, *keep) in rooms.items():
            rows = day["rooms"].setdefault(rid, [])
            if rows and rows[-1][0] >= slot:
                continue
            rows.append([slot, None if temp is None else round(temp, 2), round(target, 1), int(heating), int(bool(keep and keep[0]))])
            added = True
        return added

    def prune(self, today: date) -> None:
        oldest = (today - timedelta(days=self.keep_days - 1)).isoformat()
        self.days = {k: v for k, v in self.days.items() if k >= oldest}

    def room(self, day: date, room_id: str) -> list[list]:
        return self.days.get(day.isoformat(), {}).get("rooms", {}).get(room_id, [])

    def outdoor(self, day: date) -> list[list]:
        return self.days.get(day.isoformat(), {}).get("out", [])

    def to_dict(self) -> dict[str, Any]:
        return {"days": self.days}

    @classmethod
    def from_dict(cls, raw: dict[str, Any], keep_days: int = KEEP_DAYS) -> "History":
        out = cls(keep_days)
        out.days = dict(raw.get("days", {}))
        return out
