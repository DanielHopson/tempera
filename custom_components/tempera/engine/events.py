"""Event and decision log with retention. No Home Assistant imports."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Iterable

from .models import Event, EventKind


class EventLog:
    """Append-only log. Raw events are pruned after a retention period; rollups are kept elsewhere."""

    def __init__(self, retention_days: int = 90, events: Iterable[Event] = ()) -> None:
        self.retention_days = retention_days
        self._events: list[Event] = sorted(events, key=lambda e: e.ts)

    def __len__(self) -> int:
        return len(self._events)

    def append(self, event: Event) -> None:
        # Keep ordered even if a caller supplies a slightly older timestamp.
        if self._events and event.ts < self._events[-1].ts:
            self._events.append(event)
            self._events.sort(key=lambda e: e.ts)
        else:
            self._events.append(event)

    def prune(self, now: datetime) -> int:
        """Drop raw events older than the retention period. Returns how many were removed."""
        cutoff = now - timedelta(days=self.retention_days)
        keep = [e for e in self._events if e.ts >= cutoff]
        removed = len(self._events) - len(keep)
        self._events = keep
        return removed

    def query(
        self,
        *,
        room: str | None = None,
        kinds: Iterable[EventKind] | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
        limit: int | None = None,
    ) -> list[Event]:
        """Newest first."""
        wanted = set(kinds) if kinds is not None else None
        out = []
        for e in reversed(self._events):
            if room is not None and e.room != room:
                continue
            if wanted is not None and e.kind not in wanted:
                continue
            if since is not None and e.ts < since:
                continue
            if until is not None and e.ts > until:
                continue
            out.append(e)
            if limit is not None and len(out) >= limit:
                break
        return out

    def to_dict(self) -> dict[str, Any]:
        return {"retention_days": self.retention_days, "events": [e.to_dict() for e in self._events]}

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "EventLog":
        return cls(
            retention_days=raw.get("retention_days", 90),
            events=[Event.from_dict(e) for e in raw.get("events", [])],
        )
