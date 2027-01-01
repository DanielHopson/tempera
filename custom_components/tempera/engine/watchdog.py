"""Watchdog: catches a room or the boiler calling for heat without the house warming up.

Pure and persistable. No Home Assistant imports. It looks at what actually happened (temperature rise and
the valve's reported opening), so it catches any cause: a bad setting, a stuck TRV, a closed radiator valve.

Three checks per room, all logged with the numbers:
- stall: calling for a long time, temperature flat, valves almost shut. The room's valves are forced open.
- no_rise: calling for a long time, temperature flat, valves open. Logged only (the cause is elsewhere).
- valve_mismatch: the TRV's reported opening differs from what was commanded for too long.
And one for the boiler: on for a long time while every calling room is flat.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any

from .models import Event, EventKind


@dataclass(frozen=True)
class WatchdogConfig:
    stall_minutes: float = 45.0  # calling this long before a flat temperature counts
    rise_window_min: float = 30.0  # the temperature must rise by min_rise within this window
    min_rise: float = 0.1  # degrees
    stalled_valve_pct: float = 5.0  # valves under this while calling and flat is a stall
    mismatch_points: float = 5.0  # reported vs commanded opening
    mismatch_minutes: float = 5.0


@dataclass(frozen=True)
class RoomWatch:
    calling_since: datetime | None = None
    ref_temp: float | None = None
    ref_at: datetime | None = None
    flat: bool = False  # the last full window saw no rise
    stalled: bool = False
    no_rise_logged: bool = False
    mismatch_since: datetime | None = None
    mismatch_logged: bool = False

    def to_dict(self) -> dict[str, Any]:
        def dt(v: datetime | None) -> str | None:
            return v.isoformat() if v else None

        return {
            "calling_since": dt(self.calling_since),
            "ref_temp": self.ref_temp,
            "ref_at": dt(self.ref_at),
            "flat": self.flat,
            "stalled": self.stalled,
            "no_rise_logged": self.no_rise_logged,
            "mismatch_since": dt(self.mismatch_since),
            "mismatch_logged": self.mismatch_logged,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "RoomWatch":
        def dt(v: str | None) -> datetime | None:
            return datetime.fromisoformat(v) if v else None

        return cls(
            calling_since=dt(raw.get("calling_since")),
            ref_temp=raw.get("ref_temp"),
            ref_at=dt(raw.get("ref_at")),
            flat=raw.get("flat", False),
            stalled=raw.get("stalled", False),
            no_rise_logged=raw.get("no_rise_logged", False),
            mismatch_since=dt(raw.get("mismatch_since")),
            mismatch_logged=raw.get("mismatch_logged", False),
        )


@dataclass(frozen=True)
class WatchResult:
    state: RoomWatch
    events: tuple[Event, ...] = ()
    force_open: bool = False  # the glue should send the room's call-open opening whatever the decision said
    note: str | None = None  # a short line for the panel while something is wrong


def check_room(
    cfg: WatchdogConfig,
    state: RoomWatch,
    now: datetime,
    room_id: str,
    name: str,
    calling: bool,
    temp: float | None,
    commanded_pct: float,
    actual_pct: float | None,
) -> WatchResult:
    """One step for one room. `actual_pct` is the TRVs' reported opening (None: not known)."""
    events: list[Event] = []

    # --- commanded vs actual
    if actual_pct is not None and abs(actual_pct - commanded_pct) > cfg.mismatch_points:
        since = state.mismatch_since or now
        state = replace(state, mismatch_since=since)
        if not state.mismatch_logged and (now - since).total_seconds() / 60.0 >= cfg.mismatch_minutes:
            events.append(
                Event(now, EventKind.SAFETY,
                      f"{name}: valve reports {actual_pct:.0f}% open but {commanded_pct:.0f}% was commanded",
                      room_id, "valve_mismatch", {"commanded": commanded_pct, "actual": actual_pct})
            )
            state = replace(state, mismatch_logged=True)
    else:
        state = replace(state, mismatch_since=None, mismatch_logged=False)

    # --- stall / no rise
    if not calling or temp is None:
        cleared = replace(state, calling_since=None, ref_temp=None, ref_at=None, flat=False,
                          stalled=False, no_rise_logged=False)
        if state.stalled:
            events.append(Event(now, EventKind.SAFETY, f"{name}: no longer calling, stall cleared",
                                room_id, "stall_cleared", {}))
        return WatchResult(cleared, tuple(events), False, None)

    calling_since = state.calling_since or now
    ref_temp, ref_at = state.ref_temp, state.ref_at
    if ref_temp is None or ref_at is None:
        ref_temp, ref_at = temp, now
    ref_temp = min(ref_temp, temp)  # rise is measured from the coldest reading
    state = replace(state, calling_since=calling_since, ref_temp=ref_temp, ref_at=ref_at)

    if (now - ref_at).total_seconds() / 60.0 >= cfg.rise_window_min:
        rose = temp - ref_temp
        if rose >= cfg.min_rise:
            if state.stalled:
                events.append(Event(now, EventKind.SAFETY, f"{name}: warming again (+{rose:.1f}°C), stall cleared",
                                    room_id, "stall_cleared", {"rise": round(rose, 2)}))
            state = replace(state, flat=False, stalled=False, no_rise_logged=False)
        else:
            state = replace(state, flat=True)
        state = replace(state, ref_temp=temp, ref_at=now)  # roll the window

    calling_min = (now - calling_since).total_seconds() / 60.0
    valve = actual_pct if actual_pct is not None else commanded_pct
    numbers = {"calling_minutes": round(calling_min, 1), "temp": temp, "valve_pct": round(valve, 1)}
    if state.flat and calling_min >= cfg.stall_minutes:
        if valve < cfg.stalled_valve_pct:
            if not state.stalled:
                events.append(
                    Event(now, EventKind.SAFETY,
                          f"{name}: calling for {calling_min:.0f} min with the temperature flat and valves only "
                          f"{valve:.0f}% open; forcing the valves open",
                          room_id, "stall", numbers))
            state = replace(state, stalled=True)
        elif not state.no_rise_logged:
            events.append(
                Event(now, EventKind.SAFETY,
                      f"{name}: calling for {calling_min:.0f} min and the temperature is not rising "
                      f"(valves {valve:.0f}% open): check the radiator, TRV and boiler",
                      room_id, "no_rise", numbers))
            state = replace(state, no_rise_logged=True)

    note = None
    if state.stalled:
        note = f"stalled: calling {calling_min:.0f} min, flat, valves {valve:.0f}% open"
    elif state.no_rise_logged:
        note = f"not warming: calling {calling_min:.0f} min with valves {valve:.0f}% open"
    return WatchResult(state, tuple(events), state.stalled, note)


def check_boiler(
    cfg: WatchdogConfig,
    now: datetime,
    boiler_on_since: datetime | None,
    calling: dict[str, RoomWatch],
    already_flagged: bool,
) -> tuple[bool, Event | None]:
    """(flagged, event). Flag when the boiler has run `stall_minutes` and every calling room is flat."""
    if boiler_on_since is None or not calling:
        return False, None
    ran = (now - boiler_on_since).total_seconds() / 60.0
    flat = ran >= cfg.stall_minutes and all(w.flat for w in calling.values())
    if flat and not already_flagged:
        rooms = ", ".join(sorted(calling))
        return True, Event(now, EventKind.SAFETY,
                           f"Boiler has run {ran:.0f} min and no calling room is warming up ({rooms})",
                           None, "boiler_stall", {"run_minutes": round(ran, 1), "rooms": sorted(calling)})
    return flat, None
