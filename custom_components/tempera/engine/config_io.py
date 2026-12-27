"""Config (de)serialisation: JSON-friendly dicts <-> engine objects. Pure. No Home Assistant.

This is the one format used by storage, the import service and the example config in tools/.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any

from .boiler import BoilerConfig
from .driver import DriverSettings, TrvConfig
from .room import (
    DEFAULT_MATRIX,
    HubParams,
    PresenceRule,
    RoomConfig,
    RoomMode,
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
    window_entities: tuple[str, ...] = ()
    # While the hub is Active but this room is still Observe (being migrated), the room's demand comes
    # from this entity instead: a climate (hvac_action heating) or a switch/binary sensor/boolean (on).
    legacy_demand_entity: str | None = None


@dataclass(frozen=True)
class HubSettings:
    mode: str = "observe"
    outdoor_entity: str | None = None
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


def room_from_dict(raw: dict[str, Any]) -> tuple[RoomConfig, RoomBinding]:
    rid = raw["id"]
    old = {"schedule", "steps"} & set(raw)
    if old:  # refuse rather than load a room that would silently never heat
        raise ValueError(f"{raw.get('name', rid)}: {sorted(old)} is no longer used, give time ranges instead")
    presence = None
    if raw.get("presence"):
        presence = PresenceRule(tuple(raw["presence"]["sources"]), raw["presence"].get("match", "any"))
    stay = None
    if raw.get("stay_rule"):
        stay = StayRule(date.fromisoformat(raw["stay_rule"]["anchor"]), raw["stay_rule"].get("period_days", 14))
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
        unoccupied_mode=RoomMode(raw.get("unoccupied_mode", "eco")),
        window_open_delay_min=raw.get("window_open_delay_min", 3.0),
        window_close_delay_min=raw.get("window_close_delay_min", 1.0),
        stale_after_min=raw.get("stale_after_min", 60.0),
        default_on_percent=raw.get("default_on_percent", 10.0),
    )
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
        window_entities=tuple(raw.get("windows", [])),
        legacy_demand_entity=raw.get("legacy_demand_entity"),
    )
    return cfg, binding


def room_to_dict(cfg: RoomConfig, b: RoomBinding) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": cfg.room_id,
        "name": cfg.name,
        "area_id": b.area_id,
        "mode": b.mode,
        "trvs": [
            {"climate": t.climate_id, "opening_number": t.opening_number, "closing_number": t.closing_number}
            for t in b.trvs
        ],
        "temp_source": {"kind": b.temp_kind, "entities": list(b.temp_entities)},
        "windows": list(b.window_entities),
        "legacy_demand_entity": b.legacy_demand_entity,
        "ranges": ranges_to_dict(cfg.ranges),
        "base": cfg.base,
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
        "unoccupied_mode": cfg.unoccupied_mode.value,
        "window_open_delay_min": cfg.window_open_delay_min,
        "window_close_delay_min": cfg.window_close_delay_min,
        "stale_after_min": cfg.stale_after_min,
        "default_on_percent": cfg.default_on_percent,
    }
    if cfg.presence:
        out["presence"] = {"sources": list(cfg.presence.sources), "match": cfg.presence.match}
    if cfg.stay_rule:
        out["stay_rule"] = {"anchor": cfg.stay_rule.anchor.isoformat(), "period_days": cfg.stay_rule.period_days}
    return out


_HUB_FIELDS = {
    "outdoor_entity", "workday_entity", "long_absence_entity", "anyone_home_entity",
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
    for target in used:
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
    matrix = _matrix(p.get("house_temps", {}))
    param_fields = {k: v for k, v in p.items() if k != "house_temps"}
    if "bank_holiday_follows" in param_fields:
        param_fields["bank_holiday_follows"] = _follows(param_fields["bank_holiday_follows"]) or "sun"
    params = HubParams(house_temps=matrix, **param_fields)
    boiler = BoilerConfig(**raw.get("boiler", {}))
    driver = DriverSettings(**raw.get("driver", {}))
    rooms: dict[str, tuple[RoomConfig, RoomBinding]] = {}
    for r in raw.get("rooms", []):
        cfg, binding = room_from_dict(r)
        _check_modes(cfg, matrix)
        if force_observe and binding.mode != "observe":
            binding = RoomBinding(**{**binding.__dict__, "mode": "observe"})
        rooms[cfg.room_id] = (cfg, binding)
    return FullConfig(hub, params, boiler, driver, rooms)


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
        "rooms": [room_to_dict(cfg, b) for cfg, b in c.rooms.values()],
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
