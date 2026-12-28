"""Which temperature a room uses when sensors go quiet. Pure. No Home Assistant.

Many battery sensors and TRVs only report when a value changes, so "quiet" is not "broken".
Order for a room with a thermometer: the thermometer while fresh; else the fresh backups (TRVs and
extra sensors), each corrected by how far it usually reads from the thermometer; else the
thermometer's last reading; else whatever backups are still online.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

TAU_MIN = 24 * 60.0  # how quickly a learned difference follows new readings
ENOUGH_MIN = 3 * 60.0  # learning time needed before a difference is applied
MAX_STEP_MIN = 5.0  # a gap (restart, outage) does not count as learning time
MAX_CORRECTION = 5.0


@dataclass(frozen=True)
class Sensor:
    entity_id: str
    value: float
    age_min: float
    limit_min: float  # older than this counts as quiet
    valve: bool = False  # a radiator valve's own reading

    @property
    def fresh(self) -> bool:
        return self.age_min <= self.limit_min


@dataclass(frozen=True)
class Reading:
    value: float | None
    source: str  # thermometer | valves | backup | last_reading | none
    used: tuple[str, ...] = ()
    note: str | None = None  # something a person should look at


@dataclass
class Offsets:
    """Learned (backup minus thermometer), kept apart for valve open and valve shut."""

    data: dict[str, list[float]] = field(default_factory=dict)  # key -> [difference, minutes learned]

    @staticmethod
    def _key(room_id: str, entity_id: str, valve_open: bool) -> str:
        return f"{room_id}|{entity_id}|{'open' if valve_open else 'shut'}"

    def learn(self, room_id: str, entity_id: str, valve_open: bool, difference: float, minutes: float) -> None:
        minutes = min(max(minutes, 0.0), MAX_STEP_MIN)
        if minutes == 0:
            return
        key = self._key(room_id, entity_id, valve_open)
        mean, total = self.data.get(key, (difference, 0.0))
        total += minutes
        # a plain average at first, then a moving one
        alpha = max(minutes / total, 1 - math.exp(-minutes / TAU_MIN))
        self.data[key] = [mean + alpha * (difference - mean), min(total, 10 * TAU_MIN)]

    def get(self, room_id: str, entity_id: str, valve_open: bool) -> float:
        mean, total = self.data.get(self._key(room_id, entity_id, valve_open), (0.0, 0.0))
        if total < ENOUGH_MIN:
            return 0.0
        return max(-MAX_CORRECTION, min(MAX_CORRECTION, mean))


def _mean(values: list[float]) -> float:
    return sum(values) / len(values)


def _age(minutes: float) -> str:
    return f"{minutes / 60:.0f} h" if minutes >= 90 else f"{minutes:.0f} min"


def choose(thermometer: Sensor | None, backups: list[Sensor], offsets: dict[str, float], *,
           has_thermometer: bool, warn_after_min: float) -> Reading:
    """Pick the temperature. `thermometer` is None when it is missing or unavailable; `backups` holds
    only sensors that are online. In a room without a thermometer the valves are the main sensors."""

    def blend(group: list[Sensor], source: str) -> Reading:
        return Reading(_mean([s.value - offsets.get(s.entity_id, 0.0) for s in group]), source,
                       tuple(s.entity_id for s in group))

    fresh = [s for s in backups if s.fresh]
    if has_thermometer:
        main = [thermometer] if thermometer else []
        if thermometer and thermometer.fresh:
            picked = Reading(thermometer.value, "thermometer", (thermometer.entity_id,))
        elif fresh:
            picked = blend(fresh, "backup")
        elif thermometer:
            picked = Reading(thermometer.value, "last_reading", (thermometer.entity_id,))
        elif backups:
            picked = blend(backups, "backup")
        else:
            return Reading(None, "none")
    else:
        main = [s for s in backups if s.valve]
        fresh_valves = [s for s in main if s.fresh]
        fresh_extras = [s for s in fresh if not s.valve]
        if fresh_valves:
            picked = blend(fresh_valves, "valves")
        elif fresh_extras:
            picked = blend(fresh_extras, "backup")
        elif main:
            picked = blend(main, "last_reading")
        elif backups:
            picked = blend(backups, "backup")
        else:
            return Reading(None, "none")

    note = None
    if has_thermometer and thermometer is None:
        note = "room thermometer unavailable, using backup sensors"
    elif main and min(s.age_min for s in main) > warn_after_min:
        note = f"no new room temperature for {_age(min(s.age_min for s in main))}"
    return Reading(picked.value, picked.source, picked.used, note)
