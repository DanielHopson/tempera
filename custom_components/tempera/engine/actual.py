"""Tracks what the real boiler switch does, so it can be compared with what Tempera would do. Pure."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from .models import Event, EventKind

# Longest break (a restart) after which a run that was on can still be taken as one run.
MAX_GAP = timedelta(minutes=30)


@dataclass
class ActualBoilerTracker:
    short_run_min: float = 10.0
    seen_first: bool = False
    on_since: datetime | None = None
    unknown_start: bool = False  # it was already on when we first looked

    def to_dict(self, now: datetime) -> dict:
        if self.on_since is None:
            return {}
        return {"on_since": self.on_since.isoformat(), "unknown_start": self.unknown_start, "saved": now.isoformat()}

    def restore(self, raw: dict, now: datetime, max_gap: timedelta = MAX_GAP) -> None:
        """Carry a run that was on across a restart, unless the break was too long to assume it stayed on."""
        if not raw.get("on_since") or now - datetime.fromisoformat(raw["saved"]) > max_gap:
            return
        self.on_since = datetime.fromisoformat(raw["on_since"])
        self.unknown_start = bool(raw.get("unknown_start", False))
        self.seen_first = True

    def end_after_outage(self, raw: dict, end: datetime) -> list[Event]:
        """Close a saved run that stopped, unseen, at `end`."""
        if not raw.get("on_since"):
            return []
        self.seen_first = True
        self.on_since = datetime.fromisoformat(raw["on_since"])
        self.unknown_start = bool(raw.get("unknown_start", False))
        return self.observe(max(end, self.on_since), False)

    def observe(self, now: datetime, is_on: bool) -> list[Event]:
        """Call on every refresh with the real switch state. Emits events only on a change."""
        if not self.seen_first:
            self.seen_first = True
            if is_on:
                self.on_since, self.unknown_start = now, True
            return []
        was_on = self.on_since is not None
        if is_on and not was_on:
            self.on_since, self.unknown_start = now, False
            return [Event(now, EventKind.BOILER_ON, "Actual boiler switched on", None, "actual", {"actual": True})]
        if was_on and not is_on:
            run = (now - self.on_since).total_seconds() / 60.0
            unknown = self.unknown_start
            self.on_since, self.unknown_start = None, False
            return [
                Event(
                    now,
                    EventKind.BOILER_OFF,
                    "Actual boiler switched off" + ("" if unknown else f" after {run:.0f} min"),
                    None,
                    "actual",
                    {
                        "actual": True,
                        "run_minutes": 0.0 if unknown else round(run, 2),
                        "short": (not unknown) and run < self.short_run_min,
                        "unknown_start": unknown,
                    },
                )
            ]
        return []


def on_intervals(
    events: list[Event], midnight: datetime, now: datetime, on_since: datetime | None,
) -> list[tuple[int, int]]:
    """When the real boiler switch was on today, as (start, end) minutes after midnight.

    `events` may start before today, so a run over midnight is seen. A run whose start or end was
    missed (a restart) is left out, except the one running now, which counts from `on_since`."""
    runs: list[tuple[datetime, datetime]] = []
    start: datetime | None = None
    for e in sorted((e for e in events if e.data.get("actual")), key=lambda e: e.ts):
        if e.kind is EventKind.BOILER_ON:
            start = e.ts
        elif e.kind is EventKind.BOILER_OFF and start is not None:
            runs.append((start, e.ts))
            start = None
    if on_since is not None:
        runs.append((start or on_since, now))

    def minute(ts: datetime) -> int:
        return max(0, min(1440, int((ts - midnight).total_seconds() // 60)))

    return [(minute(a), minute(b)) for a, b in runs if b > midnight]
