"""Which entities and devices the configuration should have. Pure.

The platforms build their ids from here, and setup removes anything registered that is no longer listed, so
deleting a room, group or floor leaves nothing behind."""
from __future__ import annotations

HUB_SENSORS = ("last_decision", "boiler_starts_today", "boiler_run_today", "actual_boiler_starts_today",
               "actual_boiler_run_today", "oil_today")
HUB_BINARY = ("boiler_would_fire", "observe_mode", "problem", "low_battery")
ROOM_KEYS = ("mode", "setpoint", "demand", "climate", "advance", "boost", "resume")
HUB_CONTROLS = ("house_mode", "holiday_return", "dial_lock", "card_lock", "lock_everything")


def zone_climate_key(kind: str, zone_id: str) -> str:
    return f"{kind}:{zone_id}_climate"


def room_key(rid: str, what: str) -> str:
    return f"{rid}_{what}"


def zone_key(kind: str, zone_id: str) -> str:
    """A group or floor's "calling for heat". The colon keeps it apart from any room id."""
    return f"{kind}:{zone_id}_demand"


def room_device(rid: str) -> str:
    return f"room_{rid}"


def zone_device(kind: str, zone_id: str) -> str:
    return f"{kind}:{zone_id}"


def house_buttons(modes) -> list[tuple[str, str]]:
    """(mode id, button name); a button is spoken to as "activate <name>"."""
    return [("schedule", "Heating schedule"), *((m["id"], f"Heating {m['name']}") for m in modes)]


def expected(room_ids, zones, modes=()) -> tuple[set[str], set[str]]:
    """(entity keys, device keys) for these rooms and [(kind, id, name, room ids)] zones."""
    keys = {*HUB_SENSORS, *HUB_BINARY, *HUB_CONTROLS}
    keys.update(f"house_{mode}" for mode, _name in house_buttons(modes))
    devices = {"hub"}
    for rid in room_ids:
        keys.update(room_key(rid, what) for what in ROOM_KEYS)
        devices.add(room_device(rid))
    for kind, zone_id, _name, _rooms in zones:
        keys.add(zone_key(kind, zone_id))
        keys.add(zone_climate_key(kind, zone_id))
        devices.add(zone_device(kind, zone_id))
    return keys, devices
