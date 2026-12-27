"""Anti-bounce: spot boiler short-cycling and propose small, capped changes. Pure. No Home Assistant."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from .boiler import BoilerConfig
from .models import Event, EventKind


@dataclass(frozen=True)
class AntiBounceConfig:
    mode: str = "suggest"  # "off" | "suggest" | "auto"
    window_hours: float = 2.0
    trigger_count: int = 3
    short_gap_min: float = 10.0
    deadband_step: float = 0.1
    deadband_cap: float = 0.5
    min_run_step: float = 3.0
    min_run_cap: float = 15.0
    min_gap_step: float = 5.0
    min_gap_cap: float = 20.0
    start_delay_step: float = 30.0
    start_delay_cap: float = 120.0
    relax_after_hours: float = 24.0


@dataclass(frozen=True)
class Adjustment:
    target: str  # a room id, or "boiler"
    field: str  # tolerance_upper | min_run_min | min_gap_min | start_delay_s
    old: float
    new: float
    message: str


def _cycles(events: list[Event], now: datetime, window: timedelta, short_run: float, short_gap: float):
    evs = sorted(
        (
            e
            for e in events
            if e.kind in (EventKind.BOILER_ON, EventKind.BOILER_OFF)
            and not e.data.get("actual")
            and e.ts >= now - window
        ),
        key=lambda e: e.ts,
    )
    short = 0
    last_off: datetime | None = None
    for e in evs:
        if e.kind is EventKind.BOILER_OFF:
            if e.data.get("run_minutes", 1e9) < short_run:
                short += 1
            last_off = e.ts
        elif last_off is not None and (e.ts - last_off) < timedelta(minutes=short_gap):
            short += 1
    return short


def analyse(
    events: list[Event],
    now: datetime,
    ab: AntiBounceConfig,
    boiler: BoilerConfig,
    room_tolerance_upper: dict[str, float],
) -> Adjustment | None:
    """Return the next small step to try if the boiler is bouncing, else None."""
    if ab.mode == "off":
        return None
    window = timedelta(hours=ab.window_hours)
    short = _cycles(events, now, window, boiler.short_run_min, ab.short_gap_min)
    if short < ab.trigger_count:
        return None

    # Cause: the room that asked for heat most often in the window.
    starts = Counter(e.room for e in events if e.kind is EventKind.DEMAND_START and e.room and e.ts >= now - window)
    culprit = starts.most_common(1)[0][0] if starts else None
    why = f"{short} short boiler cycles in {ab.window_hours:g} h" + (f"; {culprit} asked for heat {starts[culprit]} times" if culprit else "")

    if culprit is not None:
        cur = room_tolerance_upper.get(culprit, 0.0)
        if cur < ab.deadband_cap - 1e-9:
            new = min(ab.deadband_cap, round(cur + ab.deadband_step, 3))
            return Adjustment(culprit, "tolerance_upper", cur, new, f"{why}: widen {culprit} upper tolerance {cur:g} → {new:g}")
    if boiler.min_run_min < ab.min_run_cap:
        new = min(ab.min_run_cap, boiler.min_run_min + ab.min_run_step)
        return Adjustment("boiler", "min_run_min", boiler.min_run_min, new, f"{why}: raise minimum run {boiler.min_run_min:g} → {new:g} min")
    if boiler.min_gap_min < ab.min_gap_cap:
        new = min(ab.min_gap_cap, boiler.min_gap_min + ab.min_gap_step)
        return Adjustment("boiler", "min_gap_min", boiler.min_gap_min, new, f"{why}: raise minimum gap {boiler.min_gap_min:g} → {new:g} min")
    if boiler.start_delay_s < ab.start_delay_cap:
        new = min(ab.start_delay_cap, boiler.start_delay_s + ab.start_delay_step)
        return Adjustment("boiler", "start_delay_s", boiler.start_delay_s, new, f"{why}: raise start delay {boiler.start_delay_s:g} → {new:g} s")
    return None


def apply_boiler(cfg: BoilerConfig, adj: Adjustment) -> BoilerConfig:
    if adj.target != "boiler":
        return cfg
    return replace(cfg, **{adj.field: adj.new})


def relax(
    events: list[Event],
    now: datetime,
    ab: AntiBounceConfig,
    current: BoilerConfig,
    baseline: BoilerConfig,
) -> Adjustment | None:
    """After a clean spell, step one boiler setting back towards its baseline."""
    window = timedelta(hours=ab.relax_after_hours)
    if _cycles(events, now, window, current.short_run_min, ab.short_gap_min) > 0:
        return None
    for f, step in (("start_delay_s", ab.start_delay_step), ("min_gap_min", ab.min_gap_step), ("min_run_min", ab.min_run_step)):
        cur, base = getattr(current, f), getattr(baseline, f)
        if cur > base + 1e-9:
            new = max(base, cur - step)
            return Adjustment("boiler", f, cur, new, f"no short cycles for {ab.relax_after_hours:g} h: relax {f} {cur:g} → {new:g}")
    return None
