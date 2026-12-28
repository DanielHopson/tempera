"""Who may change what from the dashboard cards, and the limits they must stay within. Pure.

Stored separately from the heating config:
  {"groups": {"Boys": ["user-id", ...]},
   "grants": [{"who": "everyone" | "user:<id>" | "group:<name>", "rooms": "all" | [room ids], "can": [...]}]}
Grants only add. Admins can always do everything.
"""
from __future__ import annotations

import copy
from typing import Any

from .config_io import DAY_NAMES, config_from_dict, full_room_dict
from .room import STEP_LEVELS, STEP_MAX_TEMP, STEP_MIN_TEMP, RoomConfig

COMPONENTS = ("boost", "temporary", "levels", "times")
MANUAL_ONLY = ("boost", "frost")  # set by the system, not edited from a card
MAX_OVERRIDE_MINUTES = 24 * 60


def default_permissions() -> dict[str, Any]:
    """Everyone may boost, as the rooms page already allows. Nothing else."""
    return {"groups": {}, "grants": [{"who": "everyone", "rooms": "all", "can": ["boost"]}]}


def allowed(perms: dict[str, Any] | None, user_id: str | None, is_admin: bool, room_id: str) -> set[str]:
    if is_admin:
        return set(COMPONENTS)
    if user_id is None:
        return set()
    perms = default_permissions() if perms is None else perms
    whos = {"everyone", f"user:{user_id}"}
    whos |= {f"group:{name}" for name, members in perms.get("groups", {}).items() if user_id in members}
    out: set[str] = set()
    for g in perms.get("grants", []):
        if g.get("who") in whos and (g.get("rooms") == "all" or room_id in g.get("rooms", [])):
            out |= set(g.get("can", [])) & set(COMPONENTS)
    return out


def validate_permissions(raw: dict[str, Any]) -> dict[str, Any]:
    """A clean copy, or ValueError."""
    groups = {}
    for name, members in (raw.get("groups") or {}).items():
        name = str(name).strip()
        if not name or not isinstance(members, list):
            raise ValueError("each group needs a name and a list of users")
        groups[name] = [str(m) for m in members]
    grants = []
    for g in raw.get("grants") or []:
        who, rooms, can = str(g.get("who", "")), g.get("rooms", "all"), g.get("can", [])
        if not (who == "everyone" or who.startswith("user:") or (who.startswith("group:") and who[6:] in groups)):
            raise ValueError(f"unknown user or group: {who!r}")
        if rooms != "all" and not isinstance(rooms, list):
            raise ValueError("rooms must be 'all' or a list")
        if not isinstance(can, list) or set(can) - set(COMPONENTS):
            raise ValueError(f"permissions must be from {', '.join(COMPONENTS)}")
        grants.append({"who": who, "rooms": rooms, "can": list(can)})
    return {"groups": groups, "grants": grants}


def limits(cfg: RoomConfig) -> tuple[float, float]:
    """The lowest and highest temperature a person may choose for a room."""
    lo = STEP_MIN_TEMP if cfg.min_temp is None else cfg.min_temp
    hi = STEP_MAX_TEMP if cfg.max_temp is None else cfg.max_temp
    return lo, hi


def check_temp(cfg: RoomConfig, value: Any, what: str = "temperature") -> float:
    lo, hi = limits(cfg)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not lo <= value <= hi:
        raise ValueError(f"{cfg.name}: {what} must be between {lo:g} and {hi:g}°C")
    return float(value)


def edit_room(
    config: dict[str, Any], room_id: str, *, levels: dict[str, Any] | None = None,
    ranges: dict[str, list] | None = None,
) -> dict[str, Any]:
    """A copy of the config dict with one room's home levels and/or day ranges changed.

    Raises KeyError for an unknown room and ValueError for anything outside the room's limits.
    """
    out = copy.deepcopy(config)
    room = next((r for r in out.get("rooms", []) if r["id"] == room_id), None)
    if room is None:
        raise KeyError(room_id)
    parsed = config_from_dict(out)
    cfg = parsed.rooms[room_id][0]
    effective = full_room_dict(*parsed.rooms[room_id])  # includes what it inherits
    house = parsed.params.house_temps
    if levels:
        editable = [m for m in house if m not in MANUAL_ONLY]
        if set(levels) - set(editable):
            raise ValueError(f"only these temperature types can be changed: {', '.join(editable)}")
        new = {k: check_temp(cfg, v, f"{k} temperature") for k, v in levels.items()}
        current = {m: cfg.temp_overrides.get(m, {}).get("home", house[m]["home"]) for m in ("comfort", "eco")}
        current.update(new)
        if current["eco"] > current["comfort"]:
            raise ValueError(f"{cfg.name}: eco cannot be warmer than comfort")
        overrides = room.setdefault("temp_overrides", copy.deepcopy(effective["temp_overrides"]))
        for mode, value in new.items():
            overrides.setdefault(mode, {})["home"] = value
    if ranges:
        if set(ranges) - set(DAY_NAMES):
            raise ValueError("unknown day")
        for day, rows in ranges.items():
            clean = []
            for row in rows:
                start, end, target = row
                if str(target).strip().lower() in STEP_LEVELS:
                    target = str(target).strip().lower()
                elif str(target).strip() not in house:
                    target = check_temp(cfg, float(target), "a time range")
                clean.append([start, end, target])
            room.setdefault("ranges", copy.deepcopy(effective["ranges"]))[day] = clean
    config_from_dict(out)  # rejects overlaps and bad times
    return out
