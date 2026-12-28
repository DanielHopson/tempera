"""House modes that people create and maintain (Away, Holiday, Pet Sitter...). Pure.

"schedule" is the normal week and is not a mode that can be edited. A mode sets what some or all rooms do
instead. It may be built on another mode (changes there carry through) or on the schedule.

A setting for a room is one of:
  {"follow": "schedule"}                          the normal week
  {"target": "frost"} or {"target": 12.5}         one temperature type or number, all day
  {"ranges": [["07:00", "09:00", "comfort"]], "base": "eco"}   the same times every day
A mode gives them for the whole house ("house"), and for floors, groups and rooms."""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

from .room import Context, RoomConfig, Step, TimeRange, check_ranges

SCHEDULE = "schedule"
SCOPES = ("rooms", "groups", "floors")
DAY_NAMES = ("mon", "tue", "wed", "thu", "fri", "sat", "sun", "bank_holiday")


@dataclass(frozen=True)
class Effective:
    """A mode with everything it takes from its base filled in."""

    id: str
    name: str
    context: Context  # which column of the temperature table is used
    ignore_presence: bool
    chain: tuple[dict[str, Any], ...]  # this mode first, then what it is built on


def default_modes(holiday_entity: str | None = None) -> list[dict[str, Any]]:
    """What the fixed Away, Holiday and Off used to do, as ordinary modes."""
    holiday: dict[str, Any] = {"id": "holiday", "name": "Holiday", "context": "holiday", "house": {"target": "eco"}}
    if holiday_entity:
        holiday["entity"] = holiday_entity
    return [
        {"id": "away", "name": "Away", "context": "away", "nobody_home": True},
        holiday,
        {"id": "off", "name": "Off", "house": {"target": "frost"}},
    ]


def _setting(where: str, raw: Any, types) -> dict[str, Any] | None:
    if not raw:
        return None

    def target(value):
        value = Step.parse("00:00", value).target
        if isinstance(value, str) and value not in types:
            raise ValueError(f"{where}: there is no temperature type called {value!r}")
        return value

    if not isinstance(raw, dict):
        raise ValueError(f"{where}: expected an object")
    if raw.get("follow") == SCHEDULE:
        return {"follow": SCHEDULE}
    if "target" in raw:
        return {"target": target(raw["target"])}
    if "ranges" in raw:
        rows = [[str(a), str(b), target(t)] for a, b, t in raw["ranges"]]
        check_ranges(where, [TimeRange.parse(*row) for row in rows])
        return {"ranges": rows, "base": target(raw.get("base", "eco"))}
    raise ValueError(f"{where}: give follow, target or ranges")


def parse_modes(raw: Any, types) -> tuple[dict[str, Any], ...]:
    """Validate and tidy the configured modes. `types` are the temperature type names."""
    out: list[dict[str, Any]] = []
    ids, names = {SCHEDULE}, {SCHEDULE}
    autos = entities = 0
    seen_entities: set[str] = set()
    for m in raw or []:
        mid, name = str(m.get("id", "")).strip(), str(m.get("name", "")).strip()
        if not mid or not name or mid in ids or name.lower() in names:
            raise ValueError(f"each mode needs its own id and name ({name or mid!r})")
        ids.add(mid)
        names.add(name.lower())
        mode: dict[str, Any] = {"id": mid, "name": name, "base": m.get("base") or SCHEDULE}
        if m.get("context"):
            mode["context"] = Context(m["context"]).value
        if m.get("ignore_presence") is not None:
            mode["ignore_presence"] = bool(m["ignore_presence"])
        mode["ready_for_end"] = bool(m.get("ready_for_end", True))
        mode["nobody_home"] = bool(m.get("nobody_home", False))
        autos += mode["nobody_home"]
        entity = m.get("entity") or None
        if entity:
            if entity.split(".")[0] not in ("input_boolean", "switch", "binary_sensor"):
                raise ValueError(f"{name}: the linked switch must be an input_boolean, switch or binary_sensor")
            if entity in seen_entities:
                raise ValueError(f"{name}: {entity} is already linked to another mode")
            seen_entities.add(entity)
            mode["entity"] = entity
        who = m.get("who", "rooms")
        if who not in ("rooms", "everyone", "admins") and not (isinstance(who, list) and all(isinstance(u, str) for u in who)):
            raise ValueError(f"{name}: who is 'rooms', 'everyone', 'admins' or a list of users")
        mode["who"] = who
        house = _setting(f"{name}", m.get("house"), types)
        if house:
            mode["house"] = house
        for scope in SCOPES:
            table = {k: s for k, v in (m.get(scope) or {}).items() if (s := _setting(f"{name} {k}", v, types))}
            if table:
                mode[scope] = table
        out.append(mode)
    if autos > 1:
        raise ValueError("only one mode can start when nobody is home")
    by_id = {m["id"]: m for m in out}
    for mode in out:
        seen, at = set(), mode
        while at["base"] != SCHEDULE:
            if at["id"] in seen:
                raise ValueError(f"{mode['name']}: modes are built on each other in a circle")
            seen.add(at["id"])
            if at["base"] not in by_id:
                raise ValueError(f"{at['name']}: the mode it is built on does not exist")
            at = by_id[at["base"]]
    return tuple(out)


def effective(modes, mode_id: str) -> Effective | None:
    """None for the normal schedule, or a mode that no longer exists."""
    by_id = {m["id"]: m for m in modes}
    chain: list[dict[str, Any]] = []
    at = by_id.get(mode_id)
    while at is not None and at not in chain:
        chain.append(at)
        at = by_id.get(at.get("base"))
    if not chain:
        return None
    context = next((m["context"] for m in chain if "context" in m), "home")
    ignore = next((m["ignore_presence"] for m in chain if "ignore_presence" in m), False)
    return Effective(chain[0]["id"], chain[0]["name"], Context(context), ignore, tuple(chain))


def room_setting(mode: Effective, room_id: str, group_id: str | None, floor_id: str | None) -> dict[str, Any] | None:
    """What the mode says for this room, or None to follow the schedule.

    The mode's own settings beat its base's. Within one mode: room, then group, floor, whole house."""
    for m in mode.chain:
        for scope, key in (("rooms", room_id), ("groups", group_id), ("floors", floor_id)):
            found = m.get(scope, {}).get(key) if key else None
            if found:
                return None if found.get("follow") else found
        found = m.get("house")
        if found:
            return None if found.get("follow") else found
    return None


def apply(cfg: RoomConfig, setting: dict[str, Any] | None) -> RoomConfig:
    """The room's configuration while the mode is on."""
    if setting is None:
        return cfg
    if "target" in setting:
        ranges, base = {}, setting["target"]
    else:
        rows = [TimeRange.parse(*row) for row in setting["ranges"]]
        ranges, base = {day: rows for day in DAY_NAMES}, setting["base"]
    return replace(cfg, ranges=ranges, base=base, bank_holiday_follows="own", stay_rule=None, skip_dates=(),
                   trickle_enabled=False)


def used_types(modes) -> set[str]:
    found: set[str] = set()
    for m in modes:
        for s in [m.get("house"), *(v for scope in SCOPES for v in m.get(scope, {}).values())]:
            if not s:
                continue
            found.update(t for t in (s.get("target"), s.get("base"), *(r[2] for r in s.get("ranges", ())))
                         if isinstance(t, str))
    return found
