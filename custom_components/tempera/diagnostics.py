"""The download behind "Download diagnostics": settings, state and recent events, without user ids."""
from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING, Any

from .const import DOMAIN
from .engine.config_io import config_to_dict

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant


def build(coord) -> dict[str, Any]:
    now = coord._now()
    return {
        "config": config_to_dict(coord.config),
        "problems": coord.problems(),
        "failure": coord.failure,
        "locks": sorted(coord.locks),
        "boiler": {**coord.boiler_state.to_dict(), "actual_on": coord.actual_boiler_on},
        "house": {k: v for k, v in coord.house.to_dict().items() if k != "bookings"},
        "rooms": {
            rid: {"decision": None if d is None else {
                      "mode": d.mode.value, "setpoint": d.setpoint, "demand": d.demand,
                      "valve_pct": d.valve_pct, "reason": d.reason},
                  "valves": [{"entity": t.climate_id, "state": getattr(coord._state(t.climate_id), "state", None),
                              "opening": coord._num(t.opening_number)} for t in b.trvs]}
            for rid, (_c, b) in coord.config.rooms.items() for d in [coord.decisions.get(rid)]
        },
        "events": [{"time": e.ts.isoformat(), "kind": e.kind.value, "room": e.room, "message": e.message}
                   for e in coord.events.query(since=now - timedelta(days=2))][-500:],
    }


async def async_get_config_entry_diagnostics(hass: "HomeAssistant", entry: "ConfigEntry") -> dict[str, Any]:
    return build(hass.data[DOMAIN][entry.entry_id])
