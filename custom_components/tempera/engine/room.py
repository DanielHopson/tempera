"""Room decision engine. Pure functions over plain data: no Home Assistant, no I/O.

`decide_house` is the entry point. It returns a Decision per room plus the next RoomState and the events
to log. Whether a Decision is acted on is the write guard's business, not this module's.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from enum import Enum
from typing import Any

from .models import Event, EventKind

DAY_KEYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
DAY_MODES = ("single", "weekday_weekend", "weekday_sat_sun", "seven")  # how many different days the editor shows
NO_EVENT = 9999.0
MIN_NONZERO_OPEN = 3.0  # a TRV can lose calibration below about 3% open, so never send 1-2%


DIAL_CHOICES = ("follow", "ignore", "lock")


class RoomMode(str, Enum):
    COMFORT = "comfort"
    ECO = "eco"
    BOOST = "boost"
    FROST = "frost"
    TRICKLE = "trickle"
    SETPOINT = "setpoint"  # a schedule step with a fixed temperature (not a named level)


class Context(str, Enum):
    HOME = "home"
    AWAY = "away"
    HOLIDAY = "holiday"


# ---------------------------------------------------------------- configuration


# Named levels a step can point at. Boost is manual only, so it is not allowed in a schedule.
STEP_LEVELS = ("comfort", "eco", "frost")
# Modes people create themselves. No dots (they are used in paths) and never a number.
CUSTOM_NAME = re.compile(r"[A-Za-z][A-Za-z0-9 _-]{0,23}")
RESERVED_NAMES = ("comfort", "eco", "frost", "boost", "trickle", "setpoint")


def valid_mode_name(name: str) -> bool:
    return bool(CUSTOM_NAME.fullmatch(name)) and name == name.strip() and name.lower() not in ("nan", "inf", "infinity")
STEP_MIN_TEMP, STEP_MAX_TEMP = 4.0, 30.0


@dataclass(frozen=True)
class Step:
    """One temperature step in a day timeline. It holds until the next step starts.

    `target` is either a named level ("comfort", "eco", "frost"), resolved through the temperature matrix
    for the current context, or a fixed temperature in degrees C.
    """

    start: int  # minutes since midnight
    target: str | float

    @classmethod
    def parse(cls, start: str, target: str | float | int) -> "Step":
        h, m = start.split(":")[:2]
        mins = int(h) * 60 + int(m)
        if not 0 <= mins < 1440:
            raise ValueError(f"step time out of range: {start}")
        if isinstance(target, bool):
            raise ValueError("step target must be a level or a temperature")
        if isinstance(target, (int, float)):
            value = float(target)
        else:
            text = str(target).strip()
            if text.lower() in STEP_LEVELS:
                return cls(mins, text.lower())
            try:
                value = float(text)
            except ValueError:
                # A mode someone created; the config loader checks that it exists.
                if valid_mode_name(text) and text.lower() not in RESERVED_NAMES:
                    return cls(mins, text)
                raise ValueError(f"not a mode or a temperature: {target!r}") from None
        if not STEP_MIN_TEMP <= value <= STEP_MAX_TEMP:
            raise ValueError(f"step temperature {value:g} outside {STEP_MIN_TEMP:g}-{STEP_MAX_TEMP:g}")
        return cls(mins, value)




def _mins(text: str) -> int:
    h, m = str(text).split(":")[:2]
    value = int(h) * 60 + int(m)
    if not (0 <= int(m) < 60 and 0 <= value <= 1440):
        raise ValueError(f"time out of range: {text}")
    return value


@dataclass(frozen=True)
class TimeRange:
    """From `start` to `end`, hold `target` (a named level or a temperature)."""

    start: int  # minutes since midnight
    end: int  # 1440 = midnight at the end of the day; more than that runs on into the next day
    target: str | float = "comfort"

    @classmethod
    def parse(cls, start: str, end: str, target: str | float | int = "comfort") -> "TimeRange":
        a, b = _mins(start), _mins(end) or 1440
        if a >= 1440 or b == a:
            raise ValueError(f"range {start}-{end} must end after it starts")
        if b < a:  # overnight, for example 22:00 to 07:00
            b += 1440
        return cls(a, b, Step.parse("00:00", target).target)


# keys: mon..sun and bank_holiday
DayRanges = dict[str, list[TimeRange]]


def check_ranges(day: str, ranges: list[TimeRange]) -> list[TimeRange]:
    """Sorted by start; overlapping ranges are refused."""
    out = sorted(ranges, key=lambda r: r.start)
    for a, b in zip(out, out[1:]):
        if b.start < a.end:
            raise ValueError(f"{day}: time ranges overlap")
    return out

# {"comfort": {"home": 20.0, "away": 17.0, "holiday": 12.0}, ...}
TempMatrix = dict[str, dict[str, float]]

DEFAULT_MATRIX: TempMatrix = {
    "comfort": {"home": 20.0, "away": 17.0, "holiday": 12.0},
    "eco": {"home": 14.0, "away": 12.0, "holiday": 12.0},
    "boost": {"home": 22.0, "away": 19.0, "holiday": 19.0},
    "frost": {"home": 12.0, "away": 12.0, "holiday": 12.0},
}


@dataclass(frozen=True)
class PresenceRule:
    sources: tuple[str, ...]
    match: str = "any"  # "any" | "all"


@dataclass(frozen=True)
class StayRule:
    """When a room used only some of the time is in use. It follows its times then, and is unused otherwise.

    With `days` it repeats like a calendar appointment: those weekdays (0 = Monday), every `every_weeks`
    weeks counted from the week of `anchor`. Without `days` it is the older two-weekend pattern, where the
    anchor is a Saturday on which a stay starts and the period is in days.
    """

    anchor: date
    period_days: int = 14
    days: tuple[int, ...] = ()
    every_weeks: int = 1
    first_day_evening_only: bool = True
    last_day_morning_only: bool = True
    bank_holidays: bool = True  # stretch over a bank holiday next to the stay
    skip: tuple[date, ...] = ()
    extra: tuple[date, ...] = ()

    def covers(self, d: date) -> bool:
        """True when `d` is one of the chosen days, before bank holidays are considered."""
        if d in self.extra:
            return True
        if d in self.skip or d.weekday() not in self.days:
            return False
        monday = d - timedelta(days=d.weekday())
        first = self.anchor - timedelta(days=self.anchor.weekday())
        return ((monday - first).days // 7) % self.every_weeks == 0


@dataclass(frozen=True)
class HubParams:
    house_temps: TempMatrix = field(default_factory=lambda: DEFAULT_MATRIX)
    coast_minutes: float = 30.0
    coast_outdoor_temp: float = 8.0
    trickle_target: float = 18.0
    trickle_lead_minutes: float = 60.0
    trickle_hysteresis: float = 0.3
    holiday_return_margin: float = 1.5  # warm-up time is multiplied by this for a return from holiday
    holiday_return_max_hours: float = 12.0  # never start longer than this before the return
    holiday_return_grace_minutes: float = 120.0  # ignore presence sensors this long after the return time
    preheat_cap_minutes: float = 150.0
    preheat_horizon_minutes: float = 180.0
    cold_outdoor_below: float = 3.0
    cold_multiplier: float = 1.5
    unknown_temp_lead_minutes: float = 60.0
    boost_hold_minutes: float = 120.0
    cutout_margin: float = 1.0  # no comfort heating when outdoor >= comfort - margin
    cutout_smoothing_hours: float = 6.0  # that outdoor temperature is averaged over about this long
    # Forecast-aware: when the forecast high for today is at or above this, preheat is skipped.
    forecast_skip_preheat_high: float | None = None
    # Which day's ranges a weekday bank holiday uses: "mon".."sun", or "own" for the bank_holiday list.
    bank_holiday_follows: str = "sun"
    # How hard to chase savings: see HEATING_STYLES.
    heating_style: str = "balanced"
    # Rooms due to start warming within this many minutes of another join it. None: from the style.
    team_window_minutes: float | None = None


# style: (warm-up time multiplier, degrees a room may drop by stopping early, boiler teamwork minutes)
HEATING_STYLES = {"comfort": (1.15, 0.1, 0.0), "balanced": (1.0, 0.3, 15.0), "save": (0.95, 0.5, 20.0)}
MAX_EARLY_STOP_MIN = 90.0


@dataclass(frozen=True)
class RoomConfig:
    room_id: str
    name: str
    # Time ranges for each day. Outside every range the room holds `base`.
    ranges: DayRanges = field(default_factory=dict)
    base: str | float = "eco"
    bank_holiday_follows: str | None = None  # None: use the house setting
    presence: PresenceRule | None = None  # None: follow the schedule only
    stay_rule: StayRule | None = None
    skip_dates: tuple[date, ...] = ()  # days on which the times are ignored and the room stays at base
    day_mode: str | None = None  # how the editor groups days; the engine reads `ranges` only
    temp_overrides: TempMatrix = field(default_factory=dict)  # room override of the house matrix
    minutes_per_degree: float = 25.0
    # Time the radiators take to start giving heat, added in proportion to the first degree of shortfall.
    dead_time_minutes: float = 0.0
    # Presence must last this long to count, and is remembered this long after it ends.
    presence_on_delay_min: float = 0.0
    presence_off_delay_min: float = 0.0
    # Eco temperature once nobody has been home for a long time (or on holiday). None: no change.
    long_absence_temp: float | None = None
    # Limits on what may be chosen. max_temp also caps every setpoint; min_temp applies to what people
    # choose on the cards, so away and holiday setbacks can still go lower.
    min_temp: float | None = None
    max_temp: float | None = None
    trickle_enabled: bool = True
    # tolerance (deadband): heat below setpoint - lower, stop at setpoint + upper. Demand is decided in
    # degrees, never from a valve percentage, so it does not depend on the outdoor temperature.
    tolerance_lower: float = 0.3
    tolerance_upper: float = 0.0
    coast_margin: float = 0.0  # stop early when temp + margin >= setpoint and rising
    # TPI
    coef_int: float = 0.6
    coef_ext: float = 0.01
    # Valve policy while the room is calling. "decisive": open to call_open_pct (room cold: valves wide
    # open, room warm: valves shut; overshoot is handled by early stop). "proportional": TPI sizing, never
    # below min_open_pct. A calling room never sends less than min_open_pct, and never 1-2%.
    valve_policy: str = "decisive"
    call_open_pct: float = 100.0
    min_open_pct: float = 30.0
    # TRVs that must report open before this room can call the boiler; 0 means all of them
    min_open_trvs: int = 1
    # valve limits per mode: {"comfort": (10, 100)}; applied only when the valve is open
    valve_limits: dict[str, tuple[float, float]] = field(default_factory=dict)
    # an unmet presence rule drops to this mode
    unoccupied_mode: str = "eco"  # any temperature type except boost
    window_open_delay_min: float = 3.0
    window_close_delay_min: float = 1.0
    # quiet for longer than this and the backups are used instead (see engine/sources.py)
    stale_after_min: float = 240.0
    stale_trv_after_min: float = 720.0
    quiet_warn_min: float = 1440.0  # flag a main sensor that has said nothing for this long
    default_on_percent: float = 10.0  # valve % used when no usable temperature is available
    # Learned from real runs (engine/learning.py); "suggest" waits for Apply, "auto" moves a little each day.
    learning: str = "suggest"  # off | suggest | auto
    mpd_per_outdoor_deg: float | None = None  # warm-up time against outside temperature (replaces cold_multiplier)
    cooling_rate: float | None = None  # share of the indoor-outdoor gap lost per hour; sets the early stop
    # A turn of a radiator valve's own dial: "follow" holds that temperature until the next change,
    # "ignore" puts it back, "lock" also turns on the valve's child lock.
    dial: str = "follow"


# ---------------------------------------------------------------- runtime


@dataclass(frozen=True)
class RoomInputs:
    current_temp: float | None
    outdoor_temp: float
    context: Context = Context.HOME
    presence: dict[str, bool] = field(default_factory=dict)
    workday: bool = True
    bank_holiday_today: bool = False
    bank_holiday_tomorrow: bool = False
    bank_holiday_yesterday: bool = False
    long_absence: bool = False
    slope_per_hour: float | None = None
    sensor_note: str | None = None  # a sensor problem worth showing (from engine/sources.py)
    window_open: bool = False
    forecast_outdoor: float | None = None
    forecast_high: float | None = None
    free_gain_per_hour: float = 0.0  # warming expected with no heating (sun), from what has been learned
    ignore_presence: bool = False  # around a return from holiday, when nobody has been seen yet
    return_to: str | float | None = None  # warm to this now, ready for the return
    return_at: datetime | None = None
    mode_name: str | None = None  # a house mode is deciding this room
    house_mode: bool = False  # a house mode is on (whether or not it changes this room)
    paused_until: datetime | None = None  # all heating is off for a while
    outdoor_smoothed: float | None = None  # used to decide that it is too warm to heat
    settling: bool = False  # just started: sensors have not all reported yet


@dataclass(frozen=True)
class RoomState:
    mode: RoomMode | None = None
    demand: bool = False
    off: bool = False  # turned off by a person; frost protection only until turned on again
    demand_since: datetime | None = None
    boost_until: datetime | None = None
    override_temp: float | None = None  # a temporary temperature chosen by a person
    override_until: datetime | None = None
    override_mode: str | None = None  # a temperature type chosen by a person; follows its temperature
    override_advance: bool = False  # the hold is the next scheduled setting, started early
    preheat_latched: bool = False
    trickle_on: bool = False
    window_open_since: datetime | None = None
    window_closed_since: datetime | None = None
    window_effective_open: bool = False
    setpoint: float | None = None  # last setpoint decided, so step-to-step changes are logged
    presence_held: bool | None = None  # debounced presence; None until first seen
    presence_changing_since: datetime | None = None  # when the raw value started to differ

    def to_dict(self) -> dict[str, Any]:
        def dt(v: datetime | None) -> str | None:
            return v.isoformat() if v else None

        return {
            "mode": self.mode.value if self.mode else None,
            "demand": self.demand,
            "off": self.off,
            "demand_since": dt(self.demand_since),
            "boost_until": dt(self.boost_until),
            "override_temp": self.override_temp,
            "override_until": dt(self.override_until),
            "override_mode": self.override_mode,
            "override_advance": self.override_advance,
            "preheat_latched": self.preheat_latched,
            "trickle_on": self.trickle_on,
            "window_open_since": dt(self.window_open_since),
            "window_closed_since": dt(self.window_closed_since),
            "window_effective_open": self.window_effective_open,
            "setpoint": self.setpoint,
            "presence_held": self.presence_held,
            "presence_changing_since": dt(self.presence_changing_since),
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "RoomState":
        def dt(v: str | None) -> datetime | None:
            return datetime.fromisoformat(v) if v else None

        return cls(
            mode=RoomMode(raw["mode"]) if raw.get("mode") else None,
            demand=raw.get("demand", False),
            off=raw.get("off", False),
            demand_since=dt(raw.get("demand_since")),
            boost_until=dt(raw.get("boost_until")),
            override_temp=raw.get("override_temp"),
            override_until=dt(raw.get("override_until")),
            override_mode=raw.get("override_mode"),
            override_advance=raw.get("override_advance", False),
            preheat_latched=raw.get("preheat_latched", False),
            trickle_on=raw.get("trickle_on", False),
            window_open_since=dt(raw.get("window_open_since")),
            window_closed_since=dt(raw.get("window_closed_since")),
            window_effective_open=raw.get("window_effective_open", False),
            setpoint=raw.get("setpoint"),
            presence_held=raw.get("presence_held"),
            presence_changing_since=dt(raw.get("presence_changing_since")),
        )


@dataclass(frozen=True)
class Decision:
    room_id: str
    mode: RoomMode
    context: Context
    setpoint: float
    demand: bool
    valve_pct: float
    reason: str
    message: str
    numbers: dict[str, Any]
    state: RoomState
    events: tuple[Event, ...] = ()


# ---------------------------------------------------------------- schedule helpers


def day_ranges(cfg: RoomConfig, hub: HubParams, d: date, bank_holiday: bool) -> list[TimeRange]:
    """The ranges that start on one day."""
    if d in cfg.skip_dates:
        return []
    key = DAY_KEYS[d.weekday()]
    if bank_holiday:
        follows = cfg.bank_holiday_follows or hub.bank_holiday_follows
        key = "bank_holiday" if follows == "own" else follows
    return cfg.ranges.get(key, [])


def day_steps(
    cfg: RoomConfig, hub: HubParams, d: date, bank_holiday: bool, prev_bank_holiday: bool = False
) -> list[Step]:
    """One day as a timeline that always starts at 00:00, including what runs on from the night before."""
    today = day_ranges(cfg, hub, d, bank_holiday)
    night = [
        TimeRange(0, r.end - 1440, r.target)
        for r in day_ranges(cfg, hub, d - timedelta(days=1), prev_bank_holiday) if r.end > 1440
    ]
    points = {0} | {p for r in (*night, *today) for p in (r.start, r.end) if p < 1440}
    steps: list[Step] = []
    for p in sorted(points):
        # the day's own ranges win over the night before
        target = next((r.target for group in (today, night) for r in group if r.start <= p < r.end), cfg.base)
        if not steps or steps[-1].target != target:
            steps.append(Step(p, target))
    return steps


def timeline(
    cfg: RoomConfig, hub: HubParams, now: datetime, bank_holiday_today: bool, bank_holiday_tomorrow: bool,
    bank_holiday_yesterday: bool = False,
) -> tuple[Step, list[tuple[float, Step]]]:
    """(the step in force now, the steps still to come as (minutes from now, step))."""
    now_min = now.hour * 60 + now.minute + now.second / 60.0
    today = day_steps(cfg, hub, now.date(), bank_holiday_today, bank_holiday_yesterday)
    current = [st for st in today if st.start <= now_min][-1]
    upcoming = [(st.start - now_min, st) for st in today if st.start > now_min]
    tomorrow = now.date() + timedelta(days=1)
    later = day_steps(cfg, hub, tomorrow, bank_holiday_tomorrow, bank_holiday_today)
    upcoming += [(1440 - now_min + st.start, st) for st in later]
    return current, upcoming


def minutes_to_next_change(
    cfg: RoomConfig, hub: HubParams, now: datetime, bank_holiday_today: bool, bank_holiday_tomorrow: bool,
    bank_holiday_yesterday: bool = False,
) -> float | None:
    """Minutes until the times ask for something different, or None if nothing changes by the end of
    tomorrow."""
    current, upcoming = timeline(cfg, hub, now, bank_holiday_today, bank_holiday_tomorrow, bank_holiday_yesterday)
    return next((mins for mins, st in upcoming if st.target != current.target), None)


def next_setting(
    cfg: RoomConfig, hub: HubParams, now: datetime, bank_holiday_today: bool, bank_holiday_tomorrow: bool,
    bank_holiday_yesterday: bool = False,
) -> tuple[float | str, float | None] | None:
    """For Advance: (the next different setting, minutes until the one after it), or None if the times
    do not change before the end of tomorrow. The second value is None if nothing follows it."""
    current, upcoming = timeline(cfg, hub, now, bank_holiday_today, bank_holiday_tomorrow, bank_holiday_yesterday)
    changes = iter(upcoming)
    target = next((st.target for _mins, st in changes if st.target != current.target), None)
    if target is None:
        return None
    return target, next((mins for mins, st in changes if st.target != target), None)


def stay_active(
    rule: StayRule | None, now: datetime, workday: bool, bank_holiday_tomorrow: bool,
    bank_holiday_yesterday: bool = False,
) -> bool:
    """True when the room should be treated as in use."""
    if rule is None:
        return True
    bh = (not workday) and now.weekday() < 5
    bht = bank_holiday_tomorrow
    if not rule.days:
        k = (now.date() - rule.anchor).days % rule.period_days
        morning = (k == 13 and bh) or k == 0 or k == 1 or (k == 2 and bh)
        evening = (k == 12 and bht) or k == 13 or k == 0 or (k == 1 and bht)
        return morning if now.hour < 12 else evening

    day = now.date()
    step = timedelta(days=1)
    stretch = rule.bank_holidays
    before, here, after = rule.covers(day - step), rule.covers(day), rule.covers(day + step)
    in_today = here
    if stretch and not in_today:
        # a bank holiday next to the stay, or the evening before one that starts it
        in_today = (bh and (before or after)) or (bht and after)
    if not in_today:
        return False
    in_before = before or (stretch and bank_holiday_yesterday and (here or rule.covers(day - 2 * step)))
    in_before = in_before or (stretch and bh and rule.covers(day - 2 * step) and not here)
    in_before = in_before or (stretch and bh and here)  # arrived the evening before a bank holiday
    in_after = after or (stretch and bht and (here or before))
    if not in_before and not in_after:
        return True  # a single day is the whole day
    if rule.first_day_evening_only and not in_before and now.hour < 12:
        return False
    if rule.last_day_morning_only and not in_after and now.hour >= 12:
        return False
    return True


def presence_raw(cfg: RoomConfig, inp: RoomInputs) -> bool:
    if cfg.presence is None or not cfg.presence.sources:
        return True
    states = [bool(inp.presence.get(s, False)) for s in cfg.presence.sources]
    return all(states) if cfg.presence.match == "all" else any(states)


def debounce_presence(cfg: RoomConfig, inp: RoomInputs, state: RoomState, now: datetime) -> RoomState:
    """Safe to apply more than once for the same `now`."""
    raw = presence_raw(cfg, inp)
    if state.presence_held is None or raw == state.presence_held:
        return replace(state, presence_held=raw, presence_changing_since=None)
    since = state.presence_changing_since or now
    delay = cfg.presence_on_delay_min if raw else cfg.presence_off_delay_min
    if (now - since) >= timedelta(minutes=delay):
        return replace(state, presence_held=raw, presence_changing_since=None)
    return replace(state, presence_changing_since=since)


def with_long_absence(cfg: RoomConfig, inp: RoomInputs) -> RoomConfig:
    """Swap in the deeper Eco temperature when the house has been empty for a long time or is on holiday."""
    if cfg.long_absence_temp is None or not (inp.long_absence or inp.context is Context.HOLIDAY):
        return cfg
    eco = {c.value: cfg.long_absence_temp for c in Context}
    return replace(cfg, temp_overrides={**cfg.temp_overrides, "eco": eco})


def resolve_temp(cfg: RoomConfig, hub: HubParams, mode: str, context: Context) -> float:
    """Room override of (mode, context), else the house value."""
    room = cfg.temp_overrides.get(mode, {}).get(context.value)
    if room is not None:
        return room
    return hub.house_temps[mode][context.value]


# ---------------------------------------------------------------- wanted (pass 1)


@dataclass(frozen=True)
class StepEval:
    """Where a step-timeline room stands right now."""

    target: float  # what the timeline says right now
    effective: float  # after preheat, coast, presence and outdoor cutout
    mode: RoomMode
    code: str  # step | preheat | coast | cutout | unoccupied
    next_target: float | None  # the next different temperature, if any
    next_mins: float  # minutes until it (NO_EVENT if none)
    rise_mins: float  # minutes until the next rise (NO_EVENT if none)
    lead: float
    pre: bool
    coast: bool
    presence_ok: bool
    cold_ok: bool
    wanted: bool
    window_on: bool  # the timeline is holding above Eco
    level: str | None = None  # the name of the mode in force, if it is a named one


@dataclass(frozen=True)
class Wanted:
    wanted: bool
    window_on: bool
    mins: float
    presence_ok: bool
    cold_ok: bool
    coast: bool
    pre: bool
    lead: float
    comfort: float
    step: StepEval


def _step_temp(cfg: RoomConfig, hub: HubParams, target: str | float, context: Context) -> float:
    """A named level resolves through the matrix for the context. A fixed temperature is used as it is at
    home, and capped at the context's Comfort when the house is Away."""
    if isinstance(target, str):
        return resolve_temp(cfg, hub, target, context)
    if context is Context.HOME:
        return target
    return min(target, resolve_temp(cfg, hub, "comfort", context))


def _step_mode(target: str | float) -> RoomMode:
    return RoomMode(target) if target in STEP_LEVELS else RoomMode.SETPOINT


def warm_up_minutes(cfg: RoomConfig, hub: HubParams, gap: float, outdoor: float) -> float:
    """Minutes this room takes to warm by `gap` degrees with this weather outside."""
    mult = hub.cold_multiplier if outdoor < hub.cold_outdoor_below else 1.0
    mpd = cfg.minutes_per_degree
    if cfg.mpd_per_outdoor_deg is not None:  # learned: the line already covers cold days
        mult = 1.0
        mpd = max(5.0, min(180.0, mpd + cfg.mpd_per_outdoor_deg * (outdoor - 7.0)))
    mult *= HEATING_STYLES[hub.heating_style][0]
    dead = cfg.dead_time_minutes * max(0.0, min(gap, 1.0))
    return max(0.0, dead + gap * mpd * mult)


def return_target(
    cfg: RoomConfig, hub: HubParams, at: datetime, bank_holiday: bool, bank_holiday_next: bool,
    bank_holiday_prev: bool = False,
) -> str | float:
    """What the schedule says at the moment of the return: a temperature type or a number."""
    return timeline(cfg, hub, at, bank_holiday, bank_holiday_next, bank_holiday_prev)[0].target


def return_lead_minutes(
    cfg: RoomConfig, hub: HubParams, target: str | float, cur: float | None, outdoor: float,
) -> float:
    """How long before a return to start. A house left for days is cold right through, hence the margin."""
    temp = _step_temp(cfg, hub, target, Context.HOME)
    minutes = (hub.unknown_temp_lead_minutes if cur is None
               else warm_up_minutes(cfg, hub, temp - cur, outdoor))
    return min(hub.holiday_return_max_hours * 60.0, minutes * hub.holiday_return_margin)


def evaluate_steps(cfg: RoomConfig, hub: HubParams, inp: RoomInputs, state: RoomState, now: datetime) -> StepEval:
    ctx = inp.context
    cur_step, upcoming = timeline(cfg, hub, now, inp.bank_holiday_today, inp.bank_holiday_tomorrow,
                                  inp.bank_holiday_yesterday)
    eco_t = resolve_temp(cfg, hub, "eco", ctx)
    spec: str | float = cur_step.target
    target = _step_temp(cfg, hub, spec, ctx)

    nxt: tuple[float, Step, float] | None = None
    rise = NO_EVENT
    for mins, st in upcoming:
        t = _step_temp(cfg, hub, st.target, ctx)
        if nxt is None and abs(t - target) > 1e-9:
            nxt = (mins, st, t)
        if rise >= NO_EVENT and t > target + 1e-9:
            rise = mins

    out = inp.outdoor_temp
    cur = inp.current_temp
    lead = 0.0
    pre = coast = False
    eff_spec, eff = spec, target
    code = "step"
    if nxt is not None:
        n_mins, n_step, n_temp = nxt
        if n_temp > target + 1e-9:  # a rise: start early enough to be there on time
            lead_out = inp.forecast_outdoor if inp.forecast_outdoor is not None else out
            if cur is None:
                lead = hub.unknown_temp_lead_minutes
            else:
                gain = inp.free_gain_per_hour * min(2.0, n_mins / 60.0)
                lead = min(hub.preheat_cap_minutes, warm_up_minutes(cfg, hub, n_temp - cur - gain, lead_out))
            skip = (
                hub.forecast_skip_preheat_high is not None
                and inp.forecast_high is not None
                and inp.forecast_high >= hub.forecast_skip_preheat_high
            )
            pre = n_mins <= hub.preheat_horizon_minutes and (n_mins <= lead or state.preheat_latched) and not skip
            if pre:
                eff_spec, eff, code = n_step.target, n_temp, "preheat"
        else:  # a drop: stop heating early and let the residual heat carry the room
            if cfg.cooling_rate and cur is not None:  # stop as early as this room's heat loss allows
                allowed_drop = HEATING_STYLES[hub.heating_style][1]
                early = min(MAX_EARLY_STOP_MIN, allowed_drop * 60.0 / (cfg.cooling_rate * max(cur - out, 1.0)))
                coast = n_mins <= early and cur >= target - 0.3
            else:
                coast = now.hour >= 12 and n_mins <= hub.coast_minutes and out >= hub.coast_outdoor_temp
            if coast:
                eff_spec, eff, code = n_step.target, n_temp, "coast"

    if inp.return_to is not None:  # nothing else counts: the aim is the temperature at the return
        eff_spec, eff, code = inp.return_to, _step_temp(cfg, hub, inp.return_to, ctx), "return"
        pre = coast = False

    elif inp.mode_name is not None and code == "step":
        code = "house_mode"

    mode = _step_mode(eff_spec)
    ok = inp.ignore_presence or debounce_presence(cfg, inp, state, now).presence_held
    if cfg.stay_rule is not None and not stay_active(
            cfg.stay_rule, now, inp.workday, inp.bank_holiday_tomorrow, inp.bank_holiday_yesterday):
        ok = False
    if not ok:
        lowered = min(eff, resolve_temp(cfg, hub, cfg.unoccupied_mode, ctx))
        if lowered < eff - 1e-9:
            eff, mode, code = lowered, _step_mode(cfg.unoccupied_mode), "unoccupied"

    cold_ok = True
    if code != "unoccupied" and eff > eco_t + 1e-9:
        warm = out if inp.outdoor_smoothed is None else inp.outdoor_smoothed
        cold_ok = warm < eff - hub.cutout_margin
        if not cold_ok:
            eff, mode, code = eco_t, RoomMode.ECO, "cutout"

    wanted = (ok and cold_ok and not coast and (ctx is not Context.HOLIDAY or inp.house_mode)
              and eff > eco_t + 1e-9 and not state.off)
    return StepEval(
        target=target,
        effective=eff,
        mode=mode,
        code=code,
        next_target=nxt[2] if nxt else None,
        next_mins=nxt[0] if nxt else NO_EVENT,
        rise_mins=rise,
        lead=lead,
        pre=pre,
        coast=coast,
        presence_ok=ok,
        cold_ok=cold_ok,
        wanted=wanted,
        window_on=target > eco_t + 1e-9,
        level=(cfg.unoccupied_mode if code == "unoccupied" else "eco" if code == "cutout"
               else eff_spec if isinstance(eff_spec, str) else None),
    )


def _step_message(name: str, se: StepEval, out: float) -> str:
    if se.code == "house_mode":
        return f"{name}: house mode"
    if se.code == "return":
        return f"{name}: warming up ready for the return"
    if se.code == "preheat":
        return f"{name}: preheating, needs about {se.lead:.0f} min and the next step is in {se.next_mins:.0f} min"
    if se.code == "coast":
        return f"{name}: coasting down early, mild outside ({out:g}°C), next step in {se.next_mins:.0f} min"
    if se.code == "cutout":
        return f"{name}: outdoor {out:g}°C is warm enough, no heating above eco"
    if se.code == "unoccupied":
        return f"{name}: nobody it follows is home"
    nxt = ""
    if se.next_target is not None and se.next_mins < NO_EVENT:
        nxt = f", next change to {_fmt(se.next_target)}°C in {se.next_mins:.0f} min"
    return f"{name}: schedule step{nxt}"


def evaluate_wanted(cfg: RoomConfig, hub: HubParams, inp: RoomInputs, state: RoomState, now: datetime) -> Wanted:
    se = evaluate_steps(with_long_absence(cfg, inp), hub, inp, state, now)
    return Wanted(
        wanted=se.wanted,
        window_on=se.window_on,
        mins=se.next_mins,
        presence_ok=se.presence_ok,
        cold_ok=se.cold_ok,
        coast=se.coast,
        pre=se.pre,
        lead=se.lead,
        comfort=se.target,
        step=se,
    )


# ---------------------------------------------------------------- the decision (pass 2)


BLIND_MINUTES_PER_HOUR = 15


def _fmt(t: float) -> str:
    return f"{t:g}"


def _fallback_valve(cfg) -> float:
    """Opening for a calling room with no usable temperature: decisive rooms stay all or nothing."""
    return cfg.call_open_pct if cfg.valve_policy == "decisive" else cfg.default_on_percent


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def _window_state(cfg: RoomConfig, inp: RoomInputs, state: RoomState, now: datetime) -> RoomState:
    """Debounce window open/close with their own delays."""
    if inp.window_open:
        since = state.window_open_since or now
        eff = state.window_effective_open or (now - since) >= timedelta(minutes=cfg.window_open_delay_min)
        return replace(state, window_open_since=since, window_closed_since=None, window_effective_open=eff)
    closed = state.window_closed_since or now
    eff = state.window_effective_open and (now - closed) < timedelta(minutes=cfg.window_close_delay_min)
    return replace(
        state,
        window_open_since=None,
        window_closed_since=closed if state.window_effective_open else None,
        window_effective_open=eff,
    )


def decide(
    cfg: RoomConfig,
    hub: HubParams,
    inp: RoomInputs,
    state: RoomState,
    now: datetime,
    others_calling: bool,
    wanted: Wanted | None = None,
) -> Decision:
    cfg = with_long_absence(cfg, inp)
    state = debounce_presence(cfg, inp, state, now)
    w = wanted or evaluate_wanted(cfg, hub, inp, state, now)
    events: list[Event] = []
    numbers: dict[str, Any] = {
        "current": inp.current_temp,
        "outdoor": inp.outdoor_temp,
        "window_on": w.window_on,
        "level": w.step.level,
        "minutes_to_edge": None if w.mins >= NO_EVENT else round(w.mins, 1),
        "scheduled": w.comfort,
        "rise_minutes": None if w.step.rise_mins >= NO_EVENT else round(w.step.rise_mins, 1),
        "rise_lead_minutes": None if w.step.rise_mins >= NO_EVENT or w.step.rise_mins > w.mins + 1e-9
        else round(w.lead),
        "lead_minutes": round(w.lead, 1),
    }
    out = inp.outdoor_temp
    cur = inp.current_temp
    state = _window_state(cfg, inp, state, now)

    # Boost: holds for its period, then the schedule resumes.
    boost_active = state.boost_until is not None and now < state.boost_until
    if state.boost_until is not None and not boost_active:
        state = replace(state, boost_until=None)

    if state.override_until is not None and now >= state.override_until:
        state = clear_override(state)
    # An advance that turned the heating down must not stop the warm-up for the next warm time.
    if (state.override_advance and w.step.code == "preheat"
            and w.step.effective > (state.override_temp or 0.0) + 1e-9):
        state = clear_override(state)
    manual = state.override_temp is not None and state.override_until is not None

    paused = inp.paused_until is not None and now < inp.paused_until
    trickle = False
    if cfg.trickle_enabled and not paused and not manual and not state.off and not w.wanted and not w.window_on and w.presence_ok and w.cold_ok:
        lead_mins = w.step.rise_mins
        if inp.context is not Context.HOLIDAY and others_calling and lead_mins <= hub.trickle_lead_minutes:
            if cur is not None and (
                cur < hub.trickle_target or (state.trickle_on and cur < hub.trickle_target + hub.trickle_hysteresis)
            ):
                trickle = True

    # Choose the mode and say why, in plain English.
    step_setpoint: float | None = None
    if state.window_effective_open:
        mode, code = RoomMode.FROST, "window_open"
        msg = f"{cfg.name}: window open, frost protection"
    elif paused:
        mode, code = RoomMode.FROST, "paused"
        msg = f"{cfg.name}: heating off until {inp.paused_until:%a %H:%M}, frost protection"
    elif boost_active:
        mode, code = RoomMode.BOOST, "boost"
        msg = f"{cfg.name}: boost until {state.boost_until:%H:%M}"
    elif manual:
        mode, code = RoomMode.SETPOINT, "manual"
        step_setpoint = state.override_temp
        kind = state.override_mode
        if kind in hub.house_temps:  # a chosen type: use its temperature as it is now
            step_setpoint = resolve_temp(cfg, hub, kind, Context.HOME)
        what = f"{kind} ({_fmt(step_setpoint)}°C)" if kind else f"{_fmt(step_setpoint)}°C"
        verb = "advanced to" if state.override_advance else "set to"
        msg = f"{cfg.name}: {verb} {what} until {state.override_until:%H:%M}"
    elif state.off:
        mode, code = RoomMode.FROST, "off"
        msg = f"{cfg.name}: turned off, frost protection"
    elif inp.context is Context.HOLIDAY and not inp.house_mode:
        mode, code = RoomMode.ECO, "holiday"
        msg = f"{cfg.name}: holiday, eco"
    elif trickle:
        mode, code = RoomMode.TRICKLE, "trickle"
        msg = f"{cfg.name}: keeping warm at {_fmt(hub.trickle_target)}°C, another room is calling for heat and this one warms up soon"
    else:
        mode, code = w.step.mode, w.step.code
        step_setpoint = w.step.effective
        msg = _step_message(cfg.name, w.step, out)
        if code == "house_mode":
            msg = f"{cfg.name}: {inp.mode_name}"

    # Setpoint
    if mode is RoomMode.TRICKLE:
        setpoint = hub.trickle_target
    elif step_setpoint is not None:
        setpoint = step_setpoint
    else:
        setpoint = resolve_temp(cfg, hub, mode.value, inp.context)
    if cfg.max_temp is not None:
        setpoint = min(setpoint, cfg.max_temp)

    # Demand with deadband and early stop
    demand = False
    early_stop = False
    valve = 0.0
    safety_note = None
    if cur is None:
        heating = mode is not RoomMode.ECO and mode is not RoomMode.FROST
        # Blind heating is for frost safety only: nothing new while sensors may still be arriving, and
        # after that for part of each hour rather than without end.
        demand = heating and (state.demand if inp.settling else now.minute < BLIND_MINUTES_PER_HOUR)
        valve = _fallback_valve(cfg) if demand else 0.0
        safety_note = "no usable room temperature"
    else:
        low = setpoint - cfg.tolerance_lower
        high = setpoint + cfg.tolerance_upper
        if cur < low:
            demand = True
        elif cur >= high:
            demand = False
        else:
            demand = state.demand  # inside the band: keep doing what we were doing
        if (
            demand
            and cfg.coast_margin > 0
            and inp.slope_per_hour is not None
            and inp.slope_per_hour > 0
            and cur + cfg.coast_margin >= setpoint
        ):
            demand, early_stop = False, True
        if demand:
            tpi = _clamp(cfg.coef_int * (setpoint - cur) + cfg.coef_ext * (setpoint - out), 0.0, 1.0)
            numbers["tpi"] = round(tpi, 3)
            valve = cfg.call_open_pct if cfg.valve_policy == "decisive" else tpi * 100.0
        safety_note = inp.sensor_note

    if valve > 0:
        valve = max(valve, cfg.min_open_pct)
        kind = (state.override_mode if manual else w.step.level) if mode is RoomMode.SETPOINT else mode.value
        lo, hi = cfg.valve_limits.get(kind) or cfg.valve_limits.get(mode.value) or (0.0, 100.0)
        valve = _clamp(valve, lo, hi)
        if valve < MIN_NONZERO_OPEN:
            valve = MIN_NONZERO_OPEN

    numbers["level"] = w.step.level if step_setpoint is not None and code != "manual" else None
    numbers.update({"setpoint": setpoint, "demand": demand, "valve_pct": round(valve, 1)})
    if safety_note:
        numbers["safety"] = safety_note

    # Events: only on change
    step_changed = state.setpoint is not None and abs(state.setpoint - setpoint) > 0.05
    if state.mode != mode or step_changed:
        events.append(
            Event(now, EventKind.PRESET_CHANGE, f"{msg} → {_fmt(setpoint)}°C", cfg.room_id, code, dict(numbers))
        )
    if demand and not state.demand:
        events.append(
            Event(now, EventKind.DEMAND_START, f"{cfg.name} asks for heat ({cur:g} vs {_fmt(setpoint)}°C)" if cur is not None else f"{cfg.name} asks for heat (no temperature)", cfg.room_id, code, dict(numbers))
        )
    if not demand and state.demand:
        mins = (now - state.demand_since).total_seconds() / 60.0 if state.demand_since else 0.0
        events.append(
            Event(
                now,
                EventKind.DEMAND_STOP,
                f"{cfg.name} stops asking for heat after {mins:.0f} min" + (" (residual heat will finish the job)" if early_stop else ""),
                cfg.room_id,
                "early_stop" if early_stop else code,
                {**numbers, "demand_minutes": round(mins, 2)},
            )
        )
    if early_stop:
        events.append(Event(now, EventKind.EARLY_STOP, f"{cfg.name}: early stop at {cur:g} (margin {cfg.coast_margin:g}, target {_fmt(setpoint)})", cfg.room_id, "early_stop", dict(numbers)))
    if safety_note and state.mode != mode:
        events.append(Event(now, EventKind.SAFETY, f"{cfg.name}: {safety_note}", cfg.room_id, "safety", dict(numbers)))

    new_state = replace(
        state,
        mode=mode,
        demand=demand,
        demand_since=(state.demand_since or now) if demand else None,
        preheat_latched=w.pre,
        trickle_on=mode is RoomMode.TRICKLE,
        setpoint=setpoint,
    )
    return Decision(cfg.room_id, mode, inp.context, setpoint, demand, valve, code, msg, numbers, new_state, tuple(events))


def start_boost(state: RoomState, hub: HubParams, now: datetime) -> RoomState:
    return replace(state, boost_until=now + timedelta(minutes=hub.boost_hold_minutes),
                   override_temp=None, override_until=None, override_mode=None, override_advance=False)


def clear_override(state: RoomState) -> RoomState:
    return replace(state, override_temp=None, override_until=None, override_mode=None, override_advance=False)


def start_override(
    state: RoomState, temp: float, minutes: float, now: datetime, mode: str | None = None, advance: bool = False,
) -> RoomState:
    return replace(state, override_temp=temp, override_until=now + timedelta(minutes=minutes), boost_until=None,
                   override_mode=mode, override_advance=advance)


def decide_house(
    rooms: dict[str, tuple[RoomConfig, RoomInputs, RoomState]],
    hub: HubParams,
    now: datetime,
) -> dict[str, Decision]:
    """Decide each room, then again for keep-warm (trickle), which depends on who else is calling for heat."""
    rooms = {rid: (cfg, inp, debounce_presence(cfg, inp, st, now)) for rid, (cfg, inp, st) in rooms.items()}
    first = {rid: evaluate_wanted(cfg, hub, inp, st, now) for rid, (cfg, inp, st) in rooms.items()}
    window = hub.team_window_minutes
    if window is None:
        window = HEATING_STYLES[hub.heating_style][2]
    if window > 0 and any(w.pre for w in first.values()):  # boiler teamwork: join a warm-up already starting
        for rid, (cfg, inp, st) in list(rooms.items()):
            w = first[rid]
            se = w.step
            if (not w.pre and se.next_target is not None and se.next_target > se.target
                    and se.next_mins <= w.lead + window and w.lead > 0):
                st = replace(st, preheat_latched=True)
                rooms[rid] = (cfg, inp, st)
                first[rid] = evaluate_wanted(cfg, hub, inp, st, now)
    out = {rid: decide(cfg, hub, inp, st, now, False, first[rid]) for rid, (cfg, inp, st) in rooms.items()}
    # Only rooms calling in their own right count, so keep-warm rooms cannot keep each other or the boiler going.
    calling = {rid for rid, d in out.items() if d.demand}
    for rid, (cfg, inp, st) in rooms.items():
        if calling - {rid}:
            out[rid] = decide(cfg, hub, inp, st, now, True, first[rid])
    return out
