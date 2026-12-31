"""Looking after the radiator valves and the readings they depend on. Pure.

- hand changes: telling a turn of a TRV's dial apart from Tempera's own commands arriving
- valve exercise: an idle valve is opened now and then so that its pin does not seize
- smoothing the outdoor temperature used to decide that it is too warm to heat
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta

SENT_MEMORY = timedelta(minutes=15)  # an old command can still arrive this long after it was sent
SAME = 0.6  # TRVs round to half degrees
SETTLE_S = 15.0  # a dial must rest this long before it counts
ROOM_LOW, ROOM_HIGH = 7.0, 30.0  # a reading in this range can be meant as a room temperature
NUDGE_UP_TO = 3.0


@dataclass(frozen=True)
class Dial:
    """What is known about one TRV's own target."""

    seen: float | None = None  # last target it reported that has been accounted for
    sent: tuple[tuple[float, datetime], ...] = ()  # what Tempera asked for lately
    pending: float | None = None  # a hand change that has not rested yet
    since: datetime | None = None


def told(dial: Dial, value: float, now: datetime) -> Dial:
    kept = tuple((v, at) for v, at in dial.sent if now - at < SENT_MEMORY and v != value)
    return Dial(dial.seen, (*kept, (value, now)), dial.pending, dial.since)


def watch_dial(dial: Dial, reported: float | None, now: datetime) -> tuple[Dial, tuple[float, float] | None]:
    """Returns (new state, (before, after) once a hand change has rested). `reported` is None while the TRV
    is unavailable, after which the first reading is only taken as the starting point."""
    if reported is None:
        return Dial(None, dial.sent), None
    sent = tuple((v, at) for v, at in dial.sent if now - at < SENT_MEMORY)
    ours = any(abs(reported - v) < SAME for v, _ in sent)
    if dial.seen is None or ours or abs(reported - dial.seen) < 0.1:
        return Dial(reported, sent), None
    if dial.pending is None or abs(reported - dial.pending) >= 0.1:
        return Dial(dial.seen, sent, reported, now), None
    if (now - dial.since).total_seconds() < SETTLE_S:
        return Dial(dial.seen, sent, dial.pending, dial.since), None
    return Dial(reported, sent), (dial.seen, reported)


def wanted_temperature(before: float, after: float, setpoint: float) -> float:
    """What the person meant. A valve driven wide open shows its maximum, not the room's temperature, so a
    small turn is a nudge to the room's setpoint and a large one to a believable temperature is that."""
    delta = after - before
    if abs(delta) > NUDGE_UP_TO and ROOM_LOW <= after <= ROOM_HIGH:
        value = after
    else:
        value = setpoint + delta
    return round(min(ROOM_HIGH, max(ROOM_LOW, value)) * 2) / 2


def exercise_due(last_open: datetime, now: datetime, days: float, hour: int) -> bool:
    """An idle valve is due once it has not been open for `days`, from `hour` for four hours."""
    return days > 0 and now - last_open >= timedelta(days=days) and hour <= now.hour < hour + 4


def smooth(previous: float | None, value: float, minutes: float, hours: float) -> float:
    """Exponential smoothing with a time constant of `hours` (0: no smoothing)."""
    if previous is None or hours <= 0:
        return value
    weight = 1.0 - math.exp(-max(minutes, 0.0) / (hours * 60.0))
    return previous + (value - previous) * weight
