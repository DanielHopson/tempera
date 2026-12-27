"""TRV driver: turns a room Decision into service calls. Pure planning; sending goes via the WriteGuard.

Valve control uses the TRV's opening/closing degree numbers: opening = valve %, closing = 100 - valve %
(confirmed against the live idle TRVs: opening 0, closing 100).
"""
from __future__ import annotations

from dataclasses import dataclass, replace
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


@dataclass(frozen=True)
class TrvDriverState:
    last_sent_at: datetime | None = None


@dataclass(frozen=True)
class DriverSettings:
    resend_seconds: float = 300.0  # periodic resend so a TRV that missed a command recovers
    setpoint_tolerance: float = 0.1
    # "room_setpoint": set the TRV to the decision setpoint (what the existing setup does).
    # "max_when_demand": set max_temp while the valve should be open, min_temp when closed, so the
    # TRV's own sensor can never override the valve %. To be chosen after watching it in Observe.
    setpoint_strategy: str = "room_setpoint"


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
    pct = int(round(decision.valve_pct))
    opening, closing = float(pct), float(100 - pct)
    resend_due = (
        state.last_sent_at is None
        or (now - state.last_sent_at).total_seconds() >= settings.resend_seconds
    )

    if decision.numbers.get("holding") and trv.opening_number:
        target = trv.max_temp  # held open while the boiler runs: the TRV's own sensor must not shut it
    elif settings.setpoint_strategy == "max_when_demand" and trv.opening_number:
        target = trv.max_temp if pct > 0 else trv.min_temp
    else:
        target = decision.setpoint

    mode_calls: list[ServiceCall] = []
    if live.hvac_mode != "heat":
        mode_calls.append(
            ServiceCall("climate", "set_hvac_mode", {"entity_id": trv.climate_id, "hvac_mode": "heat"}, "ensure heat mode")
        )
    temp_calls: list[ServiceCall] = []
    if resend_due or live.target is None or abs(live.target - target) >= settings.setpoint_tolerance:
        temp_calls.append(
            ServiceCall(
                "climate", "set_temperature", {"entity_id": trv.climate_id, "temperature": target},
                f"{decision.mode.value} setpoint",
            )
        )

    valve_calls: list[ServiceCall] = []
    if trv.opening_number and trv.closing_number:
        if resend_due or live.opening is None or abs(live.opening - opening) >= 1:
            valve_calls.append(
                ServiceCall("number", "set_value", {"entity_id": trv.opening_number, "value": opening}, "valve opening")
            )
        if resend_due or live.closing is None or abs(live.closing - closing) >= 1:
            valve_calls.append(
                ServiceCall("number", "set_value", {"entity_id": trv.closing_number, "value": closing}, "valve closing")
            )

    # Closing: shut the valve first, then change the setpoint. Opening: setpoint first, then the valve.
    closing_now = live.opening is not None and opening < live.opening
    calls = (valve_calls + mode_calls + temp_calls) if closing_now else (mode_calls + temp_calls + valve_calls)

    new_state = replace(state, last_sent_at=now) if (calls and resend_due) else state
    return calls, new_state


async def apply_calls(guard: WriteGuard, calls: Iterable[ServiceCall], room: str | None) -> int:
    """Send through the guard. In Observe mode nothing is sent. Returns how many calls went out."""
    sent = 0
    for c in calls:
        if await guard.call(c.domain, c.service, c.data, room=room, reason=c.reason):
            sent += 1
    return sent
