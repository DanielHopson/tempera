"""Daily/weekly/monthly rollups kept indefinitely. No Home Assistant imports."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

from .models import Event, EventKind


KEEP_GAP_MINUTES = 5.0  # the most counted between two looks, so that an outage is not counted


@dataclass
class DayRollup:
    boiler_starts: int = 0
    boiler_run_minutes: float = 0.0
    short_cycles: int = 0
    # room id -> minutes the room asked for heat
    room_demand_minutes: dict[str, float] = field(default_factory=dict)
    # room id -> the part of those minutes that was keep warm
    keep_warm_minutes: dict[str, float] = field(default_factory=dict)
    # real boiler run time when every room asking for heat was on keep warm
    keep_warm_boiler_minutes: float = 0.0
    # room id -> number of times it dropped demand early because residual heat would reach target
    early_stops: dict[str, int] = field(default_factory=dict)
    # Things worth checking by eye, counted per room: the numbers a person checks by hand after a change
    overshoot_max: dict[str, float] = field(default_factory=dict)  # highest degrees over the setpoint seen
    solo_runs: dict[str, int] = field(default_factory=dict)  # boiler runs started by this room alone
    solo_run_minutes: dict[str, float] = field(default_factory=dict)
    stalls: dict[str, int] = field(default_factory=dict)  # watchdog stall / no-rise events
    valve_mismatches: dict[str, int] = field(default_factory=dict)
    boiler_stalls: int = 0
    # What the real boiler switch did (independent of what Tempera would do)
    actual_boiler_starts: int = 0
    actual_boiler_run_minutes: float = 0.0
    actual_short_cycles: int = 0
    # Tempera's measured litres if a sensor supplied it for the day (None = not measured)
    measured_litres: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "boiler_starts": self.boiler_starts,
            "boiler_run_minutes": round(self.boiler_run_minutes, 3),
            "short_cycles": self.short_cycles,
            "room_demand_minutes": {k: round(v, 3) for k, v in self.room_demand_minutes.items()},
            "keep_warm_minutes": {k: round(v, 3) for k, v in self.keep_warm_minutes.items()},
            "keep_warm_boiler_minutes": round(self.keep_warm_boiler_minutes, 3),
            "early_stops": dict(self.early_stops),
            "overshoot_max": {k: round(v, 2) for k, v in self.overshoot_max.items()},
            "solo_runs": dict(self.solo_runs),
            "solo_run_minutes": {k: round(v, 3) for k, v in self.solo_run_minutes.items()},
            "stalls": dict(self.stalls),
            "valve_mismatches": dict(self.valve_mismatches),
            "boiler_stalls": self.boiler_stalls,
            "actual_boiler_starts": self.actual_boiler_starts,
            "actual_boiler_run_minutes": round(self.actual_boiler_run_minutes, 3),
            "actual_short_cycles": self.actual_short_cycles,
            "measured_litres": self.measured_litres,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "DayRollup":
        return cls(
            boiler_starts=raw.get("boiler_starts", 0),
            boiler_run_minutes=raw.get("boiler_run_minutes", 0.0),
            short_cycles=raw.get("short_cycles", 0),
            room_demand_minutes=dict(raw.get("room_demand_minutes", {})),
            keep_warm_minutes=dict(raw.get("keep_warm_minutes", {})),
            keep_warm_boiler_minutes=raw.get("keep_warm_boiler_minutes", 0.0),
            early_stops=dict(raw.get("early_stops", {})),
            overshoot_max=dict(raw.get("overshoot_max", {})),
            solo_runs=dict(raw.get("solo_runs", {})),
            solo_run_minutes=dict(raw.get("solo_run_minutes", {})),
            stalls=dict(raw.get("stalls", {})),
            valve_mismatches=dict(raw.get("valve_mismatches", {})),
            boiler_stalls=raw.get("boiler_stalls", 0),
            actual_boiler_starts=raw.get("actual_boiler_starts", 0),
            actual_boiler_run_minutes=raw.get("actual_boiler_run_minutes", 0.0),
            actual_short_cycles=raw.get("actual_short_cycles", 0),
            measured_litres=raw.get("measured_litres"),
        )


def estimate_litres(run_minutes: float, litres_per_hour: float) -> float:
    """Estimated oil used from burner run time. Always label as 'estimated' in the UI."""
    return run_minutes / 60.0 * litres_per_hour


class Rollups:
    def __init__(self, days: dict[date, DayRollup] | None = None) -> None:
        self.days: dict[date, DayRollup] = days or {}
        self.heated_to: dict[str, float] = {}  # setpoint each room was last heated towards
        # keep warm minutes of demand that has not stopped yet, and when each room was last seen on keep warm
        self.keep_pending: dict[str, float] = {}
        self._keep_seen: dict[str, datetime] = {}
        self._keep_boiler_seen: datetime | None = None

    def _day(self, d: date) -> DayRollup:
        return self.days.setdefault(d, DayRollup())

    def record(self, event: Event) -> None:
        """Fold one event into the day it happened on (local date of the event timestamp)."""
        day = self._day(event.ts.date())
        if event.data.get("actual"):
            if event.kind is EventKind.BOILER_ON:
                day.actual_boiler_starts += 1
            elif event.kind is EventKind.BOILER_OFF:
                day.actual_boiler_run_minutes += float(event.data.get("run_minutes", 0.0))
                if event.data.get("short"):
                    day.actual_short_cycles += 1
            return
        if event.kind is EventKind.BOILER_ON:
            day.boiler_starts += 1
        elif event.kind is EventKind.BOILER_OFF:
            day.boiler_run_minutes += float(event.data.get("run_minutes", 0.0))
            if event.data.get("short"):
                day.short_cycles += 1
            sources = event.data.get("sources") or []
            if len(sources) == 1 and not event.data.get("unknown_start"):
                room = sources[0]
                day.solo_runs[room] = day.solo_runs.get(room, 0) + 1
                day.solo_run_minutes[room] = day.solo_run_minutes.get(room, 0.0) + float(event.data.get("run_minutes", 0.0))
        elif event.kind is EventKind.SAFETY and event.reason in ("stall", "no_rise") and event.room:
            day.stalls[event.room] = day.stalls.get(event.room, 0) + 1
        elif event.kind is EventKind.SAFETY and event.reason == "valve_mismatch" and event.room:
            day.valve_mismatches[event.room] = day.valve_mismatches.get(event.room, 0) + 1
        elif event.kind is EventKind.SAFETY and event.reason == "boiler_stall":
            day.boiler_stalls += 1
        elif event.kind is EventKind.DEMAND_STOP and event.room:
            minutes = float(event.data.get("demand_minutes", 0.0))
            day.room_demand_minutes[event.room] = day.room_demand_minutes.get(event.room, 0.0) + minutes
            # booked with the demand it belongs to, so that it is never more than the total
            kept = min(self.keep_pending.pop(event.room, 0.0), minutes)
            if kept:
                day.keep_warm_minutes[event.room] = day.keep_warm_minutes.get(event.room, 0.0) + kept
        elif event.kind is EventKind.EARLY_STOP and event.room:
            day.early_stops[event.room] = day.early_stops.get(event.room, 0) + 1

    def record_room_sample(
        self, now: datetime, room: str, temp: float | None, setpoint: float, heating: bool,
        keep_warm: bool = False,
    ) -> None:
        """Track the worst overshoot of the day for a room (degrees above the setpoint it was heated to).

        A warm room whose setpoint drops (to eco, say) is cooling, not overshooting, so it stops counting
        until the room is heated again."""
        seen = self._keep_seen.pop(room, None)
        if seen is not None:
            gap = min((now - seen).total_seconds() / 60.0, KEEP_GAP_MINUTES)
            self.keep_pending[room] = self.keep_pending.get(room, 0.0) + max(0.0, gap)
        if keep_warm and heating:
            self._keep_seen[room] = now
        if heating:
            self.heated_to[room] = setpoint
        elif setpoint < self.heated_to.get(room, setpoint):
            del self.heated_to[room]
        if temp is None or room not in self.heated_to:
            return
        day = self._day(now.date())
        over = temp - setpoint
        if over > day.overshoot_max.get(room, float("-inf")):
            day.overshoot_max[room] = over

    def record_boiler_sample(self, now: datetime, only_keep_warm: bool) -> None:
        """Count the time since the last look if the boiler was then running just for keep warm."""
        if self._keep_boiler_seen is not None:
            gap = min((now - self._keep_boiler_seen).total_seconds() / 60.0, KEEP_GAP_MINUTES)
            self._day(now.date()).keep_warm_boiler_minutes += max(0.0, gap)
        self._keep_boiler_seen = now if only_keep_warm else None

    def total(self, start: date, end: date) -> DayRollup:
        """Sum of days in [start, end] inclusive. Use for weekly/monthly views."""
        total = DayRollup()
        measured: list[float] = []
        d = start
        while d <= end:
            day = self.days.get(d)
            if day:
                total.boiler_starts += day.boiler_starts
                total.boiler_run_minutes += day.boiler_run_minutes
                total.short_cycles += day.short_cycles
                total.actual_boiler_starts += day.actual_boiler_starts
                total.actual_boiler_run_minutes += day.actual_boiler_run_minutes
                total.actual_short_cycles += day.actual_short_cycles
                for room, m in day.room_demand_minutes.items():
                    total.room_demand_minutes[room] = total.room_demand_minutes.get(room, 0.0) + m
                total.keep_warm_boiler_minutes += day.keep_warm_boiler_minutes
                for room, m in day.keep_warm_minutes.items():
                    total.keep_warm_minutes[room] = total.keep_warm_minutes.get(room, 0.0) + m
                for room, n in day.early_stops.items():
                    total.early_stops[room] = total.early_stops.get(room, 0) + n
                for room, n in day.solo_runs.items():
                    total.solo_runs[room] = total.solo_runs.get(room, 0) + n
                for room, m in day.solo_run_minutes.items():
                    total.solo_run_minutes[room] = total.solo_run_minutes.get(room, 0.0) + m
                for room, n in day.stalls.items():
                    total.stalls[room] = total.stalls.get(room, 0) + n
                for room, n in day.valve_mismatches.items():
                    total.valve_mismatches[room] = total.valve_mismatches.get(room, 0) + n
                for room, o in day.overshoot_max.items():
                    total.overshoot_max[room] = max(total.overshoot_max.get(room, o), o)
                total.boiler_stalls += day.boiler_stalls
                if day.measured_litres is not None:
                    measured.append(day.measured_litres)
            d += timedelta(days=1)
        total.measured_litres = sum(measured) if measured else None
        return total

    def to_dict(self) -> dict[str, Any]:
        return {d.isoformat(): r.to_dict() for d, r in sorted(self.days.items())}

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "Rollups":
        return cls({date.fromisoformat(k): DayRollup.from_dict(v) for k, v in raw.items()})
