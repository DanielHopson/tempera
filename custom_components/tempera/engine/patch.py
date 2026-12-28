"""Change individual settings without re-sending the whole config. Pure.

A patch mirrors the stored config, except that rooms are keyed by id:
  {"rooms": {"lounge": {"max_temp": 21, "ranges": {"sat": [["08:00", "22:00", "comfort"]]}}},
   "params": {"house_temps": {"comfort": {"home": 19.5}}}, "boiler": {"min_run_min": 10},
   "remove_rooms": ["office"]}
Objects merge, lists are replaced, and null removes a setting (back to its default).
Anything unrecognised is refused, so a typo never passes silently.
"""
from __future__ import annotations

import copy
from typing import Any

from .config_io import INHERITABLE, config_from_dict, config_to_dict, full_room_dict

SECTIONS = ("hub", "params", "boiler", "driver", "watchdog", "health", "antibounce")
CONTEXT_KEYS = ("home", "away", "holiday")
FIXED_KEYS = {
    "presence": ("sources", "match"),
    "temp_source": ("kind", "entities", "extra"),
    "stay_rule": ("anchor", "period_days", "days", "every_weeks", "first_day_evening_only",
                  "last_day_morning_only", "bank_holidays", "skip", "extra"),
}
TRV_KEYS = ("climate", "opening_number", "closing_number")
LIST_KEYS = ("skip_dates",)
OPTIONAL_NUMBERS = ("min_temp", "max_temp", "long_absence_temp", "oil_litres_per_hour", "forecast_skip_preheat_high",
                    "team_window_minutes", "mpd_per_outdoor_deg", "cooling_rate")


def _number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _check_type(path: str, key: str, old: Any, new: Any) -> None:
    if new is None:
        return
    if key in LIST_KEYS:
        ok = isinstance(new, list)
    elif isinstance(old, bool):
        ok = isinstance(new, bool)
    elif _number(old) or key in OPTIONAL_NUMBERS:
        ok = _number(new)
    elif isinstance(old, (list, dict)):
        ok = isinstance(new, type(old))
    else:
        ok = True
    if not ok:
        raise ValueError(f"{path}: wrong kind of value {new!r}")
    if key == "mode" and new not in ("observe", "active"):
        raise ValueError(f"{path}: must be 'observe' or 'active'")


def _known(path: str, given: Any, allowed) -> None:
    if not isinstance(given, dict):
        raise ValueError(f"{path}: expected an object")
    unknown = set(given) - set(allowed)
    if unknown:
        raise ValueError(f"{path}: unknown setting {sorted(unknown)}; choose from {sorted(allowed)}")


def _merge(target: dict, patch: dict) -> None:
    for key, value in patch.items():
        if value is None:
            target.pop(key, None)
        elif isinstance(value, dict) and isinstance(target.get(key), dict):
            _merge(target[key], value)
        else:
            target[key] = copy.deepcopy(value)


def _check_temps(path: str, table: Any) -> None:
    if not isinstance(table, dict):
        raise ValueError(f"{path}: expected an object")
    for mode, cols in table.items():
        if cols is None:
            continue
        _known(f"{path}.{mode}", cols, CONTEXT_KEYS)
        for k, v in cols.items():
            if v is not None and not _number(v):
                raise ValueError(f"{path}.{mode}.{k}: must be a number")


def _check_room(rid: str, patch: dict, current: dict, allowed: set, modes: set) -> None:
    path = f"rooms.{rid}"
    _known(path, patch, allowed)
    if patch.get("id", rid) != rid:
        raise ValueError(f"{path}: a room's id cannot be changed")
    for key, value in patch.items():
        _check_type(f"{path}.{key}", key, current.get(key), value)
        if value is not None and key in FIXED_KEYS:
            _known(f"{path}.{key}", value, FIXED_KEYS[key])
        if key == "trvs" and value is not None:
            if not isinstance(value, list):
                raise ValueError(f"{path}.trvs: expected a list")
            for trv in value:
                _known(f"{path}.trvs", trv, TRV_KEYS)
        if key == "temp_overrides" and value is not None:
            _check_temps(f"{path}.temp_overrides", value)
            _known(f"{path}.temp_overrides", value, modes)


def apply_patch(config: dict[str, Any], patch: dict[str, Any], *, create_rooms: bool = False) -> dict[str, Any]:
    """A new config dict with the patch applied and validated. Raises ValueError."""
    _known("patch", patch, (*SECTIONS, "room_defaults", "groups", "floors", "house_modes", "rooms", "remove_rooms"))
    parsed = config_from_dict(config)
    current = config_to_dict(parsed)
    out = copy.deepcopy(current)
    template = full_room_dict(*config_from_dict({"rooms": [{"id": "x"}]}).rooms["x"])

    if patch.get("groups") is not None:
        if not isinstance(patch["groups"], list):
            raise ValueError("groups: expected a list")
        out["groups"] = copy.deepcopy(patch["groups"])
        kept = {g.get("id") for g in out["groups"]}
        for room in out["rooms"]:  # a deleted group lets its rooms go
            if room.get("group") not in kept:
                room.pop("group", None)
    if patch.get("floors") is not None:
        if not isinstance(patch["floors"], list):
            raise ValueError("floors: expected a list")
        out["floors"] = copy.deepcopy(patch["floors"])
    if patch.get("house_modes") is not None:  # the whole list, like groups
        if not isinstance(patch["house_modes"], list):
            raise ValueError("house_modes: expected a list")
        out["house_modes"] = copy.deepcopy(patch["house_modes"])
    if patch.get("room_defaults") is not None:
        _known("room_defaults", patch["room_defaults"], INHERITABLE)
        _merge(out["room_defaults"], patch["room_defaults"])

    for section in SECTIONS:
        changes = patch.get(section)
        if changes is None:
            continue
        _known(section, changes, current[section])
        for key, value in changes.items():
            _check_type(f"{section}.{key}", key, current[section].get(key), value)
        if "house_temps" in changes:
            table = changes["house_temps"]
            _check_temps("params.house_temps", table)
        _merge(out[section], changes)

    rooms = {r["id"]: r for r in out["rooms"]}
    modes = set(out["params"].get("house_temps", {}))
    allowed = {"presence", "stay_rule", *template}

    remove = patch.get("remove_rooms") or []
    if not isinstance(remove, list):
        raise ValueError("remove_rooms: expected a list of room ids")
    for rid in remove:
        if rooms.pop(rid, None) is None:
            raise ValueError(f"there is no room called {rid!r}")

    changes = patch.get("rooms") or {}
    if not isinstance(changes, dict):
        raise ValueError("rooms: expected an object keyed by room id")
    for rid, change in changes.items():
        if rid not in rooms:
            if not create_rooms:
                raise ValueError(f"there is no room called {rid!r} (rooms: {sorted(rooms)})")
            rooms[rid] = {"id": rid}
        now = full_room_dict(*parsed.rooms[rid]) if rid in parsed.rooms else {}
        _check_room(rid, change, {**template, **now}, allowed, modes)
        # changing part of an inherited table starts from what the room uses now
        for key in ("ranges", "temp_overrides", "valve_limits", "stay_rule", "presence", "temp_source"):
            if isinstance(change.get(key), dict) and key not in rooms[rid] and now.get(key):
                rooms[rid][key] = copy.deepcopy(now[key])
        _merge(rooms[rid], change)

    out["rooms"] = list(rooms.values())
    try:
        return config_to_dict(config_from_dict(out))
    except ValueError:
        raise
    except Exception as err:  # anything else the loader trips over is still a bad patch
        raise ValueError(f"{type(err).__name__}: {err}") from err
