"""Tracks what the real boiler switch does, so it can be compared with what Tempera would do. Pure."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from .models import Event, EventKind


@dataclass
class ActualBoilerTracker:
    short_run_min: float = 10.0
    seen_first: bool = False
    on_since: datetime | None = None
    unknown_start: bool = False  # it was already on when we first looked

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
