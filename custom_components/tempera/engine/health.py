"""Fault checks that run in every mode, judged only from what the house really reports. Pure.

Unlike the watchdog, nothing here depends on what Tempera commanded, so it works while something else
is still driving the valves. Each fault is raised once, stays listed while it lasts, then is cleared.
- offline: a TRV has been unavailable for a while
- stuck_open: a valve reports open although the room has been well above target for a while
- passing: the room keeps warming while every valve reports shut and the boiler runs
- not_warming: a valve reports open and the boiler runs, but a cold room does not warm
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from .models import Event, EventKind


@dataclass(frozen=True)
class HealthConfig:
    offline_minutes: float = 30.0
    open_pct: float = 50.0  # a valve at or above this counts as open
    shut_pct: float = 5.0  # at or below this counts as shut
    above_target: float = 1.5  # degrees over target before an open valve is suspect
    above_minutes: float = 30.0
    window_minutes: float = 45.0  # for the temperature trend checks
    boiler_share: float = 0.5  # the boiler must have run this much of the window
    settle_minutes: float = 30.0  # after valves shut, the radiator goes on warming the room this long
    passing_rise: float = 1.0
    min_rise: float = 0.1
    max_gap_minutes: float = 5.0  # a longer gap between looks (restart) starts timing again
    battery_low_pct: float = 20.0  # a radiator valve battery at or below this is reported


@dataclass(frozen=True)
class TrvReading:
    entity_id: str
    available: bool
    opening: float | None
    target: float | None  # the TRV's own target, set by whatever is driving it


@dataclass
class Check:
    """One condition being timed."""

    since: datetime
    ref_temp: float | None = None
    boiler_minutes: float = 0.0
    raised: str | None = None  # the message, once raised

    def to_dict(self) -> dict[str, Any]:
        return {"since": self.since.isoformat(), "ref_temp": self.ref_temp,
                "boiler_minutes": self.boiler_minutes, "raised": self.raised}

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "Check":
        return cls(datetime.fromisoformat(raw["since"]), raw.get("ref_temp"),
                   raw.get("boiler_minutes", 0.0), raw.get("raised"))


@dataclass
class HealthState:
    checks: dict[str, Check] = field(default_factory=dict)  # "room|kind|entity"
    last: datetime | None = None

    def to_dict(self) -> dict[str, Any]:
        return {"checks": {k: c.to_dict() for k, c in self.checks.items()},
                "last": self.last.isoformat() if self.last else None}

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "HealthState":
        last = raw.get("last")
        return cls({k: Check.from_dict(c) for k, c in raw.get("checks", {}).items()},
                   datetime.fromisoformat(last) if last else None)

    def problems(self, room_id: str | None = None) -> list[str]:
        return [c.raised for k, c in self.checks.items()
                if c.raised and (room_id is None or k.split("|")[0] == room_id)]


@dataclass(frozen=True)
class RoomReading:
    name: str
    temp: float | None
    target: float  # Tempera's own target for the room
    trvs: tuple[TrvReading, ...]
    fresh: bool = True  # False: the temperature may still be the one restored at start-up


def check_house(cfg: HealthConfig, state: HealthState, now: datetime,
                rooms: dict[str, RoomReading], boiler_on: bool | None) -> tuple[HealthState, list[Event]]:
    gap = (now - state.last).total_seconds() / 60.0 if state.last else 0.0
    restart = gap > cfg.max_gap_minutes
    ran = gap if boiler_on and not restart else 0.0
    old, new, events = state.checks, {}, []

    def mins(since: datetime) -> float:
        return (now - since).total_seconds() / 60.0

    def running(key: str, temp: float | None = None) -> Check:
        prev = old.get(key)
        if prev is None or (restart and not prev.raised):
            return Check(now, temp)
        return Check(prev.since, prev.ref_temp, prev.boiler_minutes + ran, prev.raised)

    def raise_(check: Check, rid: str, kind: str, message: str) -> None:
        if not check.raised:
            events.append(Event(now, EventKind.SAFETY, message, rid, kind, {}))
        check.raised = message

    for rid, room in rooms.items():
        for trv in room.trvs:
            if not trv.available:
                key = f"{rid}|offline|{trv.entity_id}"
                c = new[key] = running(key)
                if mins(c.since) >= cfg.offline_minutes:
                    raise_(c, rid, "offline", f"{room.name}: {trv.entity_id} is not responding")
                continue
            # A higher target from whatever is driving the TRV means the valve is meant to be open.
            target = max(room.target, trv.target or room.target)
            if (room.temp is not None and trv.opening is not None and trv.opening >= cfg.open_pct
                    and room.temp >= target + cfg.above_target):
                key = f"{rid}|stuck_open|{trv.entity_id}"
                c = new[key] = running(key)
                if mins(c.since) >= cfg.above_minutes:
                    raise_(c, rid, "stuck_open",
                           f"{room.name}: {trv.entity_id} is open although the room is well above target (stuck valve?)")

        openings = [t.opening for t in room.trvs if t.available and t.opening is not None]
        if room.temp is None or not openings or len(openings) != len(room.trvs):
            continue
        trends = (
            ("passing", max(openings) <= cfg.shut_pct,
             lambda rise: rise >= cfg.passing_rise,
             f"{room.name}: warming while the valves report shut (a valve may be passing, or another heat source)"),
            ("not_warming", max(openings) >= cfg.open_pct and room.temp < room.target - 0.5,
             lambda rise: rise < cfg.min_rise,
             f"{room.name}: valve open and boiler running but the room is not warming (check the radiator and TRV)"),
        )
        for kind, holds, faulty, message in trends:
            if not holds:
                continue
            key = f"{rid}|{kind}|"
            if kind == "not_warming" and not room.fresh:
                prev = old.get(key)
                if prev is not None and (prev.raised or not restart):
                    new[key] = prev
                continue
            c = new[key] = running(key, None if kind == "passing" else room.temp)
            if kind == "not_warming" and c.ref_temp is not None:
                c.ref_temp = min(c.ref_temp, room.temp)  # rise is measured from the coldest reading
            if c.ref_temp is None:  # waiting for the heat left in the radiator to be used up
                if mins(c.since) >= cfg.settle_minutes:
                    c.since, c.ref_temp, c.boiler_minutes = now, room.temp, 0.0
                continue
            elapsed = mins(c.since)
            if elapsed < cfg.window_minutes:
                continue
            if c.boiler_minutes >= cfg.boiler_share * elapsed:
                if faulty(room.temp - c.ref_temp):
                    raise_(c, rid, kind, message)
                else:
                    if c.raised:
                        events.append(Event(now, EventKind.SAFETY, f"Cleared: {c.raised}", rid, f"{kind}_cleared", {}))
                        c.raised = None
            c.since, c.ref_temp, c.boiler_minutes = now, room.temp, 0.0  # next window

    for key, c in old.items():
        if c.raised and key not in new:
            rid, kind, _ = key.split("|")
            events.append(Event(now, EventKind.SAFETY, f"Cleared: {c.raised}", rid, f"{kind}_cleared", {}))
    return HealthState(new, now), events
