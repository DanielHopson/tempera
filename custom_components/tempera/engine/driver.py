"""TRV driver: turns a room Decision into service calls. Pure planning; sending goes via the WriteGuard.

Valve control uses the TRV's opening/closing degree numbers: opening = valve %, closing = 100 - valve %
(confirmed against the live idle TRVs: opening 0, closing 100).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Iterable

from .guard import WriteGuard
from .room import Decision


@dataclass(frozen=True)
class TrvConfig:
    climate_id: str
    opening_number: str | None = None
    closing_number: str | None = None
    min_temp: float = 4.0
    max_temp: float = 35.0


@dataclass(frozen=True)
class TrvLive:
    """What the TRV is actually doing right now (read from Home Assistant by the glue)."""

    hvac_mode: str | None = None
    target: float | None = None
    opening: float | None = None
    closing: float | None = None
    opening_available: bool = True
    closing_available: bool = True


@dataclass(frozen=True)
class TrvDriverState:
    """What has been asked for and not yet seen: {part: (value, when it was sent)}."""

    sent: tuple[tuple[str, object, datetime], ...] = ()


@dataclass(frozen=True)
class DriverSettings:
    resend_seconds: float = 300.0  # wait this long before repeating a command the TRV has not acted on
    setpoint_tolerance: float = 0.1
    # "room_setpoint": set the TRV to the decision setpoint (what the existing setup does).
    # "max_when_demand": set max_temp while the valve should be open, min_temp when closed, so the
    # TRV's own sensor can never override the valve %. To be chosen after watching it in Observe.
    setpoint_strategy: str = "room_setpoint"
    lock_hours: float = 0.0  # the lock switches turn themselves off after this long (0: never)
    exercise_days: int = 7  # an idle valve is opened after this many days (0: never)
    exercise_minutes: float = 5.0
    exercise_hour: int = 11  # from this hour of the day, for up to four hours


@dataclass(frozen=True)
class ServiceCall:
    domain: str
    service: str
    data: dict
    reason: str


def plan_trv(
    decision: Decision,
    trv: TrvConfig,
    live: TrvLive,
    state: TrvDriverState,
    now: datetime,
    settings: DriverSettings = DriverSettings(),
) -> tuple[list[ServiceCall], TrvDriverState]:
    """Calls needed to bring the TRV to what the decision wants.

    Nothing is sent while the TRV reports what was asked for. A changed wish, or a TRV that someone or
    something has set differently, is sent straight away. A command the TRV has not acted on is repeated
    after `resend_seconds`. An unavailable entity is left alone until it is back."""
    if live.hvac_mode in (None, "unavailable"):
        return [], TrvDriverState()

    pct = int(round(decision.valve_pct))
    opening, closing = float(pct), float(100 - pct)

    if settings.setpoint_strategy == "max_when_demand" and trv.opening_number:
        target = trv.max_temp if pct > 0 else trv.min_temp  # a held valve has pct > 0
    else:
        # the room's temperature, so the radiator shows it; opening + closing already fix the valve.
        # TRVs work in half degrees: asking for anything finer would be resent for ever
        target = min(trv.max_temp, max(trv.min_temp, int(decision.setpoint * 2 + 0.5) / 2))

    before = {part: (value, at) for part, value, at in state.sent}
    after: dict[str, tuple[object, datetime]] = {}

    def due(part: str, matches: bool, value: object) -> bool:
        if matches:
            return False
        last = before.get(part)
        if last and last[0] == value and (now - last[1]).total_seconds() < settings.resend_seconds:
            after[part] = last  # still waiting for the TRV to show it
            return False
        after[part] = (value, now)
        return True

    mode_calls: list[ServiceCall] = []
    if due("mode", live.hvac_mode == "heat", "heat"):
        mode_calls.append(
            ServiceCall("climate", "set_hvac_mode", {"entity_id": trv.climate_id, "hvac_mode": "heat"}, "ensure heat mode")
        )
    temp_calls: list[ServiceCall] = []
    if due("temp", live.target is not None and abs(live.target - target) < settings.setpoint_tolerance, target):
        temp_calls.append(
            ServiceCall(
                "climate", "set_temperature", {"entity_id": trv.climate_id, "temperature": target},
                f"{decision.mode.value} setpoint",
            )
        )

    valve_calls: list[ServiceCall] = []
    if trv.opening_number and trv.closing_number:
        for part, number, value, seen, there, why in (
            ("opening", trv.opening_number, opening, live.opening, live.opening_available, "valve opening"),
            ("closing", trv.closing_number, closing, live.closing, live.closing_available, "valve closing"),
        ):
            if there and due(part, seen is not None and abs(seen - value) < 1, value):
                valve_calls.append(ServiceCall("number", "set_value", {"entity_id": number, "value": value}, why))

    # Closing: shut the valve first, then change the setpoint. Opening: setpoint first, then the valve.
    closing_now = live.opening is not None and opening < live.opening
    calls = (valve_calls + mode_calls + temp_calls) if closing_now else (mode_calls + temp_calls + valve_calls)

    return calls, TrvDriverState(tuple((part, value, at) for part, (value, at) in after.items()))


async def apply_calls(guard: WriteGuard, calls: Iterable[ServiceCall], room: str | None) -> int:
    """Send through the guard. In Observe mode nothing is sent. Returns how many calls went out."""
    sent = 0
    for c in calls:
        if await guard.call(c.domain, c.service, c.data, room=room, reason=c.reason):
            sent += 1
    return sent
