"""Boiler engine: decides when to call for heat. Pure, with persisted timers. No Home Assistant."""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any

from .models import Event, EventKind


EXTERNAL_START = "(started outside Tempera)"
COMMAND_SETTLE_S = 30.0  # how long the switch has to show what it was last told


@dataclass(frozen=True)
class BoilerConfig:
    switch_entity: str | None = None  # chosen in setup; None = nothing to switch (shadow only)
    activation_threshold: int = 1  # rooms asking for heat before the boiler fires
    start_delay_s: float = 30.0
    min_run_min: float = 5.0  # short-cycle protection on by default
    min_gap_min: float = 5.0
    keep_alive_s: float = 300.0
    heartbeat_timeout_s: float = 600.0
    min_valve_pct: float = 80.0  # a room counts only once a valve reports at least this far open
    short_run_min: float = 10.0  # a run shorter than this is a short cycle
    # the boiler's relay turns itself off after this long without Home Assistant; 0: it has no such cut-off
    offline_cutoff_min: float = 0.0


@dataclass(frozen=True)
class DemandSource:
    """A room, or an external source such as another thermostat, that may ask for heat."""

    source_id: str
    active: bool
    valve_pct: float | None = None  # None: not valve-controlled, count as soon as active
    commanded_pct: float | None = None  # if the room was asked to open less than min_valve_pct, that is enough


@dataclass(frozen=True)
class BoilerState:
    on: bool = False
    on_since: datetime | None = None
    off_since: datetime | None = None
    pending_since: datetime | None = None
    last_command_at: datetime | None = None
    last_tick: datetime | None = None
    on_sources: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        def dt(v: datetime | None) -> str | None:
            return v.isoformat() if v else None

        return {
            "on": self.on,
            "on_since": dt(self.on_since),
            "off_since": dt(self.off_since),
            "pending_since": dt(self.pending_since),
            "last_command_at": dt(self.last_command_at),
            "last_tick": dt(self.last_tick),
            "on_sources": list(self.on_sources),
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "BoilerState":
        def dt(v: str | None) -> datetime | None:
            return datetime.fromisoformat(v) if v else None

        return cls(
            on=raw.get("on", False),
            on_since=dt(raw.get("on_since")),
            off_since=dt(raw.get("off_since")),
            pending_since=dt(raw.get("pending_since")),
            last_command_at=dt(raw.get("last_command_at")),
            last_tick=dt(raw.get("last_tick")),
            on_sources=tuple(raw.get("on_sources", ())),
        )


@dataclass(frozen=True)
class BoilerResult:
    command: str | None  # "on" | "off" | None
    keep_alive: bool
    state: BoilerState
    events: tuple[Event, ...] = ()
    reason: str = ""


def counted_sources(cfg: BoilerConfig, sources: list[DemandSource]) -> list[str]:
    def needed(s: DemandSource) -> float:
        asked = cfg.min_valve_pct if s.commanded_pct is None else s.commanded_pct
        return max(1.0, min(cfg.min_valve_pct, asked))

    return [s.source_id for s in sources if s.active and (s.valve_pct is None or s.valve_pct >= needed(s))]


def tick(
    cfg: BoilerConfig,
    state: BoilerState,
    now: datetime,
    sources: list[DemandSource],
    actual_on: bool | None = None,
) -> BoilerResult:
    """Advance the boiler by one step. `actual_on` is the real switch state when Tempera is Active;
    in Observe mode pass None and the engine follows its own virtual state."""
    events: list[Event] = []
    counted = counted_sources(cfg, sources)
    want = len(counted) >= cfg.activation_threshold

    # Reconcile with the real switch (restart, or someone flipped it by hand).
    settling = state.last_command_at is not None and (now - state.last_command_at).total_seconds() < COMMAND_SETTLE_S
    if actual_on is not None and actual_on != state.on and not settling:  # our own command may still be on its way
        events.append(
            Event(now, EventKind.SAFETY, f"Boiler switch was {'on' if actual_on else 'off'} outside Tempera; resynced",
                  None, "resync", {"state_on": state.on, "actual_on": actual_on})
        )
        state = replace(
            state,
            on=actual_on,
            on_since=now if actual_on else None,
            off_since=None if actual_on else now,
            pending_since=None,
            on_sources=(EXTERNAL_START,) if actual_on else (),
        )
    state = replace(state, last_tick=now)

    command: str | None = None
    keep_alive = False
    reason = ""

    if want:
        if not state.on:
            pending = state.pending_since or now
            delay_ok = (now - pending).total_seconds() >= cfg.start_delay_s
            gap_ok = state.off_since is None or (now - state.off_since) >= timedelta(minutes=cfg.min_gap_min)
            if delay_ok and gap_ok:
                command, reason = "on", "demand"
                state = replace(state, on=True, on_since=now, off_since=None, pending_since=None,
                                last_command_at=now, on_sources=tuple(counted))
                events.append(
                    Event(now, EventKind.BOILER_ON,
                          f"Boiler fired: {', '.join(counted)} asked for heat ({len(counted)} of threshold {cfg.activation_threshold})",
                          None, "demand", {"sources": counted, "threshold": cfg.activation_threshold}))
            else:
                state = replace(state, pending_since=pending)
                reason = "waiting for start delay" if not delay_ok else "waiting for minimum gap"
        else:
            state = replace(state, pending_since=None, on_sources=tuple(counted) or state.on_sources)
            if state.last_command_at is None or (now - state.last_command_at).total_seconds() >= cfg.keep_alive_s:
                command, keep_alive, reason = "on", True, "keep-alive"
                state = replace(state, last_command_at=now)
    else:
        state = replace(state, pending_since=None)
        if state.on:
            ran = (now - state.on_since) if state.on_since else timedelta(0)
            unknown = state.on_sources == (EXTERNAL_START,)  # we did not see it start: no min-run to honour
            if unknown or ran >= timedelta(minutes=cfg.min_run_min):
                run_min = 0.0 if unknown else ran.total_seconds() / 60.0
                command, reason = "off", "no demand"
                short = (not unknown) and run_min < cfg.short_run_min
                events.append(
                    Event(now, EventKind.BOILER_OFF,
                          f"Boiler stopped after {run_min:.0f} min: no room asking for heat" + (" (short cycle)" if short else ""),
                          None, "no_demand",
                          {"run_minutes": round(run_min, 2), "short": short, "unknown_start": unknown,
                           "sources": list(state.on_sources)}))
                state = replace(state, on=False, on_since=None, off_since=now, last_command_at=now, on_sources=())
            else:
                reason = "holding for minimum run time"

    return BoilerResult(command, keep_alive, state, tuple(events), reason)


def heartbeat_expired(cfg: BoilerConfig, state: BoilerState, now: datetime) -> bool:
    """True if the engine has stopped ticking while the boiler is on: the glue should switch it off."""
    return bool(state.on and state.last_tick and (now - state.last_tick).total_seconds() > cfg.heartbeat_timeout_s)


def end_after_outage(
    cfg: BoilerConfig, state: BoilerState, end: datetime,
) -> tuple[BoilerState, tuple[Event, ...]]:
    """Close a run that was on when Tempera stopped being able to see it, at the time it ended."""
    if not state.on or state.on_since is None:
        return state, ()
    unknown = state.on_sources == (EXTERNAL_START,)
    run_min = 0.0 if unknown else max(0.0, (end - state.on_since).total_seconds() / 60.0)
    short = (not unknown) and run_min < cfg.short_run_min
    event = Event(end, EventKind.BOILER_OFF,
                  f"Boiler taken as stopped after {run_min:.0f} min: Home Assistant was not running", None, "outage",
                  {"run_minutes": round(run_min, 2), "short": short, "unknown_start": unknown,
                   "sources": list(state.on_sources)})
    return replace(state, on=False, on_since=None, off_since=end, pending_since=None, last_command_at=None,
                   on_sources=()), (event,)
