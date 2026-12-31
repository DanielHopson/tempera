"""Config (de)serialisation: JSON-friendly dicts <-> engine objects. Pure. No Home Assistant.

This is the one format used by storage, the import service and the example config in tools/.
"""
from __future__ import annotations

import copy

from dataclasses import dataclass, field
from datetime import date
from typing import Any

from .validate import BOILER, DRIVER, PARAMS, ROOM, check_numbers
from .antibounce import AntiBounceConfig
from .boiler import BoilerConfig
from .driver import DriverSettings, TrvConfig
from .health import HealthConfig
from .layout import parse_floors
from .watchdog import WatchdogConfig
from .modes import default_modes, parse_modes
from .room import (
    DIAL_CHOICES,
    DAY_MODES,
    HEATING_STYLES,
    DEFAULT_MATRIX,
    HubParams,
    PresenceRule,
    RoomConfig,
    StayRule,
    DAY_KEYS,
    Step,
    RESERVED_NAMES,
    valid_mode_name,
    TimeRange,
    check_ranges,
)


@dataclass(frozen=True)
class RoomBinding:
    """Where a room's inputs come from and what it drives. Everything is an entity id."""

    room_id: str
    area_id: str | None = None
    mode: str = "observe"  # "observe" | "active"
    trvs: tuple[TrvConfig, ...] = ()
    temp_kind: str = "needs_sensor"  # thermometer | trv | needs_sensor
    temp_entities: tuple[str, ...] = ()
    temp_extra: tuple[str, ...] = ()  # further sensors to fall back on, besides the TRVs
    window_entities: tuple[str, ...] = ()
    # While the hub is Active but this room is still Observe (being migrated), the room's demand comes
    # from this entity instead: a climate (hvac_action heating) or a switch/binary sensor/boolean (on).
    legacy_demand_entity: str | None = None
    group: str | None = None  # id of the group this room belongs to
    floor: str | None = None  # None: follow the area's floor; "": no floor


@dataclass(frozen=True)
class HubSettings:
    mode: str = "observe"
    outdoor_entity: str | None = None
    weather_entity: str | None = None  # optional: its hourly forecast is used for the graphs
    workday_entity: str | None = None
    long_absence_entity: str | None = None  # on => rooms with a long-absence temperature use it
    anyone_home_entity: str | None = None  # off => Away context
    holiday_entity: str | None = None  # on => Holiday context
    oil_litres_per_hour: float | None = None
    ignore_platforms: tuple[str, ...] = ()
    event_retention_days: int = 90


@dataclass(frozen=True)
class FullConfig:
    hub: HubSettings
    params: HubParams
    boiler: BoilerConfig
    driver: DriverSettings
    rooms: dict[str, tuple[RoomConfig, RoomBinding]] = field(default_factory=dict)
    # Settings every room uses unless it (or its group) says otherwise.
    room_defaults: dict[str, Any] = field(default_factory=dict)
    # [{"id", "name", "share": [...SHARED], "settings": {...}}]; a room joins with "group": id
    groups: tuple[dict[str, Any], ...] = ()
    # [{"id", "name"}] in the order shown; empty follows Home Assistant's floors
    floors: tuple[dict[str, str], ...] = ()
    # thresholds for the fault checks and the boiler suggestions
    watchdog: WatchdogConfig = WatchdogConfig()
    health: HealthConfig = HealthConfig()
    antibounce: AntiBounceConfig = AntiBounceConfig()
    # house modes people maintain (engine/modes.py)
    house_modes: tuple[dict[str, Any], ...] = ()


# What a group can share, and the room settings that go with each.
SHARED = {
    "times": ("ranges", "base", "day_mode", "bank_holiday_follows"),
    "temperatures": ("temp_overrides", "long_absence_temp", "min_temp", "max_temp"),
    "presence": ("presence", "presence_on_delay_min", "presence_off_delay_min", "unoccupied_mode"),
    "heating": (
        "minutes_per_degree", "dead_time_minutes", "trickle_enabled", "tolerance_lower", "tolerance_upper",
        "coast_margin", "coef_int", "coef_ext", "valve_policy", "call_open_pct", "min_open_pct", "min_open_trvs",
        "valve_limits", "window_open_delay_min", "window_close_delay_min", "stale_after_min", "stale_trv_after_min", "quiet_warn_min",
        "default_on_percent", "learning", "mpd_per_outdoor_deg", "cooling_rate", "dial",
    ),
}
INHERITABLE = tuple(k for keys in SHARED.values() for k in keys)


def _layer(where: str, raw: Any, allowed) -> dict[str, Any]:
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ValueError(f"{where}: expected an object")
    unknown = set(raw) - set(allowed)
    if unknown:
        raise ValueError(f"{where}: unknown setting {sorted(unknown)}")
    return {k: v for k, v in raw.items() if v is not None}


def parse_groups(raw: Any) -> list[dict[str, Any]]:
    out, seen = [], set()
    for g in raw or []:
        gid, name = str(g.get("id", "")).strip(), str(g.get("name", "")).strip()
        if not gid or not name or gid in seen:
            raise ValueError("each group needs a name and its own id")
        seen.add(gid)
        share = list(g.get("share", ["times"]))
        if set(share) - set(SHARED):
            raise ValueError(f"{name}: a group can share {', '.join(SHARED)}")
        settings = _layer(f"{name} group", g.get("settings"), INHERITABLE)
        out.append({"id": gid, "name": name, "share": share, "settings": settings})
    return out


def layers_for(defaults: dict, groups: list | tuple, group_id: str | None) -> dict[str, Any]:
    """What a room inherits: the house defaults, then what its group shares."""
    out = dict(defaults)
    for g in groups:
        if g["id"] == group_id:
            shared = {k for name in g["share"] for k in SHARED[name]}
            out.update({k: v for k, v in g["settings"].items() if k in shared})
    return out


def _hhmm(m: int) -> str:
    return f"{m // 60:02d}:{m % 60:02d}"


DAY_NAMES = (*DAY_KEYS, "bank_holiday")


def ranges_from_dict(raw: dict[str, list[list]]) -> dict[str, list[TimeRange]]:
    """{"mon": [["07:00", "08:00", "comfort"], ["21:00", "22:00", 18.5]]}"""
    unknown = set(raw) - set(DAY_NAMES)
    if unknown:
        raise ValueError(f"unknown day: {sorted(unknown)}")
    return {day: check_ranges(day, [TimeRange.parse(*row) for row in rows]) for day, rows in raw.items()}


def ranges_to_dict(r: dict[str, list[TimeRange]]) -> dict[str, list[list]]:
    return {day: [[_hhmm(x.start), _hhmm(x.end % 1440), x.target] for x in rows] for day, rows in r.items()}


def _follows(value: Any) -> str | None:
    if value in (None, ""):
        return None
    if value not in (*DAY_KEYS, "own"):
        raise ValueError(f"bank_holiday_follows must be a day or 'own', not {value!r}")
    return value


def _dates(raw: Any) -> tuple[date, ...]:
    return tuple(sorted({date.fromisoformat(d) for d in raw or []}))


def _stay(name: str, raw: dict[str, Any]) -> StayRule:
    days = tuple(sorted(set(raw.get("days") or [])))
    every = raw.get("every_weeks", 1)
    if any(isinstance(d, bool) or not isinstance(d, int) or not 0 <= d <= 6 for d in days):
        raise ValueError(f"{name}: repeat days are numbers 0 (Monday) to 6 (Sunday)")
    if isinstance(every, bool) or not isinstance(every, int) or not 1 <= every <= 52:
        raise ValueError(f"{name}: repeat every 1 to 52 weeks")
    period = raw.get("period_days", 14)
    if not days and (not isinstance(period, int) or period < 3):
        raise ValueError(f"{name}: the stay must repeat every 3 days or more")
    return StayRule(
        date.fromisoformat(raw["anchor"]), period, days, every,
        bool(raw.get("first_day_evening_only", True)), bool(raw.get("last_day_morning_only", True)),
        bool(raw.get("bank_holidays", True)), _dates(raw.get("skip")), _dates(raw.get("extra")),
    )


def _stay_dict(s: StayRule) -> dict[str, Any]:
    if not s.days:
        return {"anchor": s.anchor.isoformat(), "period_days": s.period_days}
    return {
        "anchor": s.anchor.isoformat(), "days": list(s.days), "every_weeks": s.every_weeks,
        "first_day_evening_only": s.first_day_evening_only, "last_day_morning_only": s.last_day_morning_only,
        "bank_holidays": s.bank_holidays, "skip": [d.isoformat() for d in s.skip],
        "extra": [d.isoformat() for d in s.extra],
    }


def _minutes(raw: dict[str, Any], key: str, default: float) -> float:
    value = raw.get(key)
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        raise ValueError(f"{raw.get('name', raw.get('id'))}: {key} must be a number of minutes above 0")
    return float(value)


def room_from_dict(raw: dict[str, Any]) -> tuple[RoomConfig, RoomBinding]:
    rid = raw["id"]
    check_numbers(f"{raw.get('name', rid)}: ", raw, ROOM)
    old = {"schedule", "steps"} & set(raw)
    if old:  # refuse rather than load a room that would silently never heat
        raise ValueError(f"{raw.get('name', rid)}: {sorted(old)} is no longer used, give time ranges instead")
    presence = None
    if raw.get("presence"):
        presence = PresenceRule(tuple(raw["presence"]["sources"]), raw["presence"].get("match", "any"))
    stay = None
    if raw.get("stay_rule"):
        stay = _stay(raw.get("name", rid), raw["stay_rule"])
    lo, hi = raw.get("min_temp"), raw.get("max_temp")
    if lo is not None and hi is not None and lo > hi:
        raise ValueError(f"{raw.get('name', rid)}: lowest temperature is above the highest")
    needed = raw.get("min_open_trvs", 1)
    if isinstance(needed, bool) or not isinstance(needed, int) or needed < 0:
        raise ValueError(f"{raw.get('name', rid)}: min_open_trvs must be a whole number, 0 for all")
    cfg = RoomConfig(
        room_id=rid,
        name=raw.get("name", rid),
        ranges=ranges_from_dict(raw.get("ranges", {})),
        base=Step.parse("00:00", raw.get("base", "eco")).target,
        bank_holiday_follows=_follows(raw.get("bank_holiday_follows")),
        presence=presence,
        stay_rule=stay,
        skip_dates=_dates(raw.get("skip_dates")),
        day_mode=raw.get("day_mode"),
        temp_overrides=raw.get("temp_overrides", {}),
        minutes_per_degree=raw.get("minutes_per_degree", 25.0),
        dead_time_minutes=raw.get("dead_time_minutes", 0.0),
        presence_on_delay_min=raw.get("presence_on_delay_min", 0.0),
        presence_off_delay_min=raw.get("presence_off_delay_min", 0.0),
        long_absence_temp=raw.get("long_absence_temp"),
        min_temp=raw.get("min_temp"),
        max_temp=raw.get("max_temp"),
        trickle_enabled=raw.get("trickle_enabled", True),
        tolerance_lower=raw.get("tolerance_lower", 0.3),
        tolerance_upper=raw.get("tolerance_upper", 0.0),
        coast_margin=raw.get("coast_margin", 0.0),
        coef_int=raw.get("coef_int", 0.6),
        coef_ext=raw.get("coef_ext", 0.01),
        valve_policy=raw.get("valve_policy", "decisive"),
        call_open_pct=raw.get("call_open_pct", 100.0),
        min_open_pct=raw.get("min_open_pct", 30.0),
        min_open_trvs=needed,
        valve_limits={k: (float(v[0]), float(v[1])) for k, v in raw.get("valve_limits", {}).items()},
        unoccupied_mode=str(raw.get("unoccupied_mode", "eco")),
        window_open_delay_min=raw.get("window_open_delay_min", 3.0),
        window_close_delay_min=raw.get("window_close_delay_min", 1.0),
        stale_after_min=_minutes(raw, "stale_after_min", 240.0),
        stale_trv_after_min=_minutes(raw, "stale_trv_after_min", 720.0),
        quiet_warn_min=_minutes(raw, "quiet_warn_min", 1440.0),
        default_on_percent=raw.get("default_on_percent", 10.0),
        learning=raw.get("learning", "suggest"),
        mpd_per_outdoor_deg=raw.get("mpd_per_outdoor_deg"),
        cooling_rate=raw.get("cooling_rate"),
        dial=raw.get("dial", "follow"),
    )
    if cfg.dial not in DIAL_CHOICES:
        raise ValueError(f"{cfg.name}: the radiator dial is {', '.join(DIAL_CHOICES)}")
    if cfg.learning not in ("off", "suggest", "auto"):
        raise ValueError(f"{cfg.name}: learning is off, suggest or auto")
    for key in ("mpd_per_outdoor_deg", "cooling_rate"):
        value = getattr(cfg, key)
        if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float))):
            raise ValueError(f"{cfg.name}: {key} must be a number")
    temp = raw.get("temp_source", {})
    binding = RoomBinding(
        room_id=rid,
        area_id=raw.get("area_id"),
        mode=raw.get("mode", "observe"),
        trvs=tuple(
            TrvConfig(t["climate"], t.get("opening_number"), t.get("closing_number")) for t in raw.get("trvs", [])
        ),
        temp_kind=temp.get("kind", "needs_sensor"),
        temp_entities=tuple(temp.get("entities", [])),
        temp_extra=tuple(temp.get("extra", [])),
        window_entities=tuple(raw.get("windows", [])),
        legacy_demand_entity=raw.get("legacy_demand_entity"),
        group=raw.get("group"),
        floor=raw.get("floor"),
    )
    if cfg.day_mode not in (None, *DAY_MODES):
        raise ValueError(f"{cfg.name}: day_mode must be one of {', '.join(DAY_MODES)}")
    return cfg, binding


def full_room_dict(cfg: RoomConfig, b: RoomBinding) -> dict[str, Any]:
    """Every setting as the room ends up using it, inherited ones included."""
    out: dict[str, Any] = {
        "id": cfg.room_id,
        "name": cfg.name,
        "area_id": b.area_id,
        "mode": b.mode,
        "trvs": [
            {"climate": t.climate_id, "opening_number": t.opening_number, "closing_number": t.closing_number}
            for t in b.trvs
        ],
        "temp_source": {"kind": b.temp_kind, "entities": list(b.temp_entities),
                        **({"extra": list(b.temp_extra)} if b.temp_extra else {})},
        "windows": list(b.window_entities),
        "legacy_demand_entity": b.legacy_demand_entity,
        "ranges": ranges_to_dict(cfg.ranges),
        "base": cfg.base,
        "day_mode": cfg.day_mode,
        "group": b.group,
        "floor": b.floor,
        "skip_dates": [d.isoformat() for d in cfg.skip_dates],
        "bank_holiday_follows": cfg.bank_holiday_follows,
        "dead_time_minutes": cfg.dead_time_minutes,
        "presence_on_delay_min": cfg.presence_on_delay_min,
        "presence_off_delay_min": cfg.presence_off_delay_min,
        "long_absence_temp": cfg.long_absence_temp,
        "min_temp": cfg.min_temp,
        "max_temp": cfg.max_temp,
        "temp_overrides": cfg.temp_overrides,
        "minutes_per_degree": cfg.minutes_per_degree,
        "trickle_enabled": cfg.trickle_enabled,
        "tolerance_lower": cfg.tolerance_lower,
        "tolerance_upper": cfg.tolerance_upper,
        "coast_margin": cfg.coast_margin,
        "coef_int": cfg.coef_int,
        "coef_ext": cfg.coef_ext,
        "valve_policy": cfg.valve_policy,
        "call_open_pct": cfg.call_open_pct,
        "min_open_pct": cfg.min_open_pct,
        "min_open_trvs": cfg.min_open_trvs,
        "valve_limits": {k: list(v) for k, v in cfg.valve_limits.items()},
        "unoccupied_mode": cfg.unoccupied_mode,
        "window_open_delay_min": cfg.window_open_delay_min,
        "window_close_delay_min": cfg.window_close_delay_min,
        "stale_after_min": cfg.stale_after_min,
        "stale_trv_after_min": cfg.stale_trv_after_min,
        "quiet_warn_min": cfg.quiet_warn_min,
        "default_on_percent": cfg.default_on_percent,
        "learning": cfg.learning,
        "mpd_per_outdoor_deg": cfg.mpd_per_outdoor_deg,
        "cooling_rate": cfg.cooling_rate,
        "dial": cfg.dial,
    }
    if cfg.presence:
        out["presence"] = {"sources": list(cfg.presence.sources), "match": cfg.presence.match}
    if cfg.stay_rule:
        out["stay_rule"] = _stay_dict(cfg.stay_rule)
    return out


def builtin_room() -> dict[str, Any]:
    """The values a room has when nothing sets them, for the settings screens."""
    full = full_room_dict(*room_from_dict({"id": "x"}))
    return {k: full.get(k) for k in INHERITABLE}


def room_to_dict(cfg: RoomConfig, b: RoomBinding, inherited: dict[str, Any] | None = None) -> dict[str, Any]:
    """What to store for a room: inheritable settings only where they differ from what it would inherit."""
    full = full_room_dict(cfg, b)
    base = full_room_dict(*room_from_dict({**(inherited or {}), "id": cfg.room_id}))
    out = {k: v for k, v in full.items() if k not in INHERITABLE or v != base.get(k)}
    if "presence" in base and "presence" not in full:
        out["presence"] = {"sources": [], "match": "any"}  # follows nobody, unlike what it would inherit
    for k in ("group", "day_mode", "floor"):
        if out.get(k, 0) is None and base.get(k) is None:
            del out[k]
    if not out.get("skip_dates"):
        out.pop("skip_dates", None)
    return out


_HUB_FIELDS = {
    "outdoor_entity", "weather_entity", "workday_entity", "long_absence_entity", "anyone_home_entity",
    "holiday_entity", "oil_litres_per_hour", "event_retention_days",
}


def _matrix(raw: dict[str, Any]) -> dict[str, dict[str, float]]:
    """The built-in modes plus any created ones, each with a temperature for home, away and holiday."""
    matrix = {m: dict(DEFAULT_MATRIX[m]) for m in DEFAULT_MATRIX}
    seen = {m.lower() for m in (*matrix, *RESERVED_NAMES)}
    for name, cols in raw.items():
        if name in matrix:
            matrix[name].update(cols)
            continue
        if not valid_mode_name(name):
            raise ValueError(f"mode name {name!r}: start with a letter; letters, numbers, spaces, - and _; up to 24")
        if name.lower() in seen:
            raise ValueError(f"mode name {name!r} is already used")
        seen.add(name.lower())
        home = cols.get("home")
        if isinstance(home, bool) or not isinstance(home, (int, float)) or not 4 <= home <= 30:
            raise ValueError(f"{name}: give a home temperature between 4 and 30")
        away = cols.get("away")
        away = min(home, matrix["comfort"]["away"]) if away is None else away
        holiday = cols.get("holiday")
        matrix[name] = {"home": float(home), "away": float(away), "holiday": float(away if holiday is None else holiday)}
    return matrix


def _check_modes(cfg: RoomConfig, matrix: dict) -> None:
    used = [cfg.base, *(r.target for rows in cfg.ranges.values() for r in rows)]
    if cfg.unoccupied_mode == "boost":
        raise ValueError(f"{cfg.name}: boost cannot be used when nobody is home")
    for target in (*used, cfg.unoccupied_mode):
        if isinstance(target, str) and target not in matrix:
            raise ValueError(f"{cfg.name}: there is no mode called {target!r}")


def config_from_dict(raw: dict[str, Any], *, force_observe: bool = False) -> FullConfig:
    """Parse a config dict. With force_observe the hub and every room are forced to Observe."""
    hub_raw = raw.get("hub", {})
    hub = HubSettings(
        mode="observe" if force_observe else hub_raw.get("mode", "observe"),
        ignore_platforms=tuple(hub_raw.get("ignore_platforms", ())),
        **{k: hub_raw[k] for k in _HUB_FIELDS if k in hub_raw},
    )
    p = raw.get("params", {})
    check_numbers("params.", p, PARAMS)
    check_numbers("boiler.", raw.get("boiler", {}), BOILER)
    check_numbers("driver.", raw.get("driver", {}), DRIVER)
    check_numbers("hub.", hub_raw, {"oil_litres_per_hour": (0, 100), "event_retention_days": (1, 3650)})
    matrix = _matrix(p.get("house_temps", {}))
    param_fields = {k: v for k, v in p.items() if k != "house_temps"}
    if "bank_holiday_follows" in param_fields:
        param_fields["bank_holiday_follows"] = _follows(param_fields["bank_holiday_follows"]) or "sun"
    params = HubParams(house_temps=matrix, **param_fields)
    if params.heating_style not in HEATING_STYLES:
        raise ValueError(f"heating_style must be one of {', '.join(HEATING_STYLES)}")
    boiler = BoilerConfig(**raw.get("boiler", {}))
    driver = DriverSettings(**raw.get("driver", {}))
    if driver.setpoint_strategy not in ("room_setpoint", "max_when_demand"):
        raise ValueError("driver.setpoint_strategy must be room_setpoint or max_when_demand")
    checks = {}
    for name, kind in (("watchdog", WatchdogConfig), ("health", HealthConfig), ("antibounce", AntiBounceConfig)):
        values = {k: v for k, v in (raw.get(name) or {}).items() if v is not None}
        for key, value in values.items():
            if key != "mode" and (isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0):
                raise ValueError(f"{name}.{key}: expected a number of 0 or more")
        checks[name] = kind(**values)
    defaults = _layer("room_defaults", raw.get("room_defaults"), INHERITABLE)
    groups = parse_groups(raw.get("groups"))
    if defaults:  # refuse a bad default even before any room uses it
        _check_modes(room_from_dict({**defaults, "id": "house defaults"})[0], matrix)
    rooms: dict[str, tuple[RoomConfig, RoomBinding]] = {}
    for r in raw.get("rooms", []):
        gid = r.get("group")
        if gid and gid not in {g["id"] for g in groups}:
            raise ValueError(f"{r.get('name', r['id'])}: there is no group {gid!r}")
        cfg, binding = room_from_dict({**layers_for(defaults, groups, gid), **r})
        _check_modes(cfg, matrix)
        if force_observe and binding.mode != "observe":
            binding = RoomBinding(**{**binding.__dict__, "mode": "observe"})
        rooms[cfg.room_id] = (cfg, binding)
    saved = raw.get("house_modes")
    house_modes = parse_modes(default_modes(hub.holiday_entity) if saved is None else saved, matrix)
    return FullConfig(hub, params, boiler, driver, rooms, defaults, tuple(groups), tuple(parse_floors(raw.get("floors"))),
                      house_modes=house_modes, **checks)


def config_to_dict(c: FullConfig) -> dict[str, Any]:
    from dataclasses import asdict

    hub = asdict(c.hub)
    hub["ignore_platforms"] = list(c.hub.ignore_platforms)
    params = asdict(c.params)
    return {
        "hub": hub,
        "params": params,
        "boiler": asdict(c.boiler),
        "driver": asdict(c.driver),
        "watchdog": asdict(c.watchdog),
        "health": asdict(c.health),
        "antibounce": asdict(c.antibounce),
        "room_defaults": dict(c.room_defaults),
        "groups": [dict(g) for g in c.groups],
        "floors": [dict(f) for f in c.floors],
        "house_modes": [copy.deepcopy(m) for m in c.house_modes],
        "rooms": [room_to_dict(cfg, b, layers_for(c.room_defaults, c.groups, b.group)) for cfg, b in c.rooms.values()],
    }


def activates_new(old: FullConfig, new: FullConfig) -> bool:
    """True if `new` puts the hub or any room into Active when it was not Active before."""
    if new.hub.mode == "active" and old.hub.mode != "active":
        return True
    for rid, (_cfg, b) in new.rooms.items():
        was = old.rooms.get(rid)
        if b.mode == "active" and (was is None or was[1].mode != "active"):
            return True
    return False
