"""Tempera binary sensors: would the boiler fire, and is Tempera in control."""
from __future__ import annotations

from typing import TYPE_CHECKING

from .const import DOMAIN
from .engine.entities import room_key, zone_key
from .registry import device_info

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant


async def async_setup_entry(hass: "HomeAssistant", entry: "ConfigEntry", async_add_entities) -> None:
    from homeassistant.util import slugify
    from homeassistant.components.binary_sensor import BinarySensorEntity

    coord = hass.data[DOMAIN][entry.entry_id]

    class Base(BinarySensorEntity):
        _attr_should_poll = False

        def __init__(self, key: str, name: str, device=None) -> None:
            self._attr_unique_id = f"{DOMAIN}_{key}"
            self._attr_name = f"Tempera {name}"
            # keep ids as sensor.tempera_..., without the area Home Assistant would put in front
            self.entity_id = f"binary_sensor.{slugify(self._attr_name)}"
            self._attr_device_info = device or device_info(hass)

        @property
        def available(self) -> bool:
            return coord.healthy

        async def async_added_to_hass(self) -> None:
            self.async_on_remove(coord.async_add_listener(self.async_write_ha_state))

    class BoilerWouldFire(Base):
        def __init__(self) -> None:
            super().__init__("boiler_would_fire", "boiler would fire")

        @property
        def is_on(self):
            return coord.boiler_would_fire

        @property
        def extra_state_attributes(self):
            return {"actual_boiler_on": coord.actual_boiler_on, "hub_mode": coord.config.hub.mode,
                    "sources": list(coord.boiler_state.on_sources)}

    class Observing(Base):
        def __init__(self) -> None:
            super().__init__("observe_mode", "observe mode")

        @property
        def is_on(self):
            return coord.config.hub.mode != "active"

    class Problem(Base):
        """On while a valve, TRV or room looks faulty. Use it to send yourself an alert."""

        _attr_device_class = "problem"

        def __init__(self) -> None:
            super().__init__("problem", "problem")

        @property
        def is_on(self):
            return bool(coord.problems())

        @property
        def extra_state_attributes(self):
            return {"problems": coord.problems()}

    class LowBattery(Base):
        """On while a radiator valve battery is low. Kept apart from "problem" so it cannot hide a fault."""

        _attr_device_class = "battery"

        def __init__(self) -> None:
            super().__init__("low_battery", "low battery")

        @property
        def is_on(self):
            return bool(coord.low_batteries())

        @property
        def extra_state_attributes(self):
            return {"low": coord.low_batteries()}

    class RoomCalling(Base):
        """On while the room wants heat (in Observe: would want it)."""

        _attr_device_class = "heat"

        def __init__(self, rid: str, name: str) -> None:
            super().__init__(room_key(rid, "demand"), f"{name} calling for heat", device_info(hass, coord, rid))
            self._rid = rid

        @property
        def is_on(self):
            d = coord.decisions.get(self._rid)
            return d.demand if d else None

    class ZoneCalling(Base):
        """On while any room in a group or on a floor wants heat."""

        _attr_device_class = "heat"

        def __init__(self, kind: str, zone_id: str, name: str) -> None:
            super().__init__(zone_key(kind, zone_id), f"{name} {kind} calling for heat",
                             device_info(hass, coord, zone=(kind, zone_id, name)))
            self._zone = (kind, zone_id)

        def _rooms(self) -> list[str]:
            return next((z[3] for z in coord.zones() if z[:2] == self._zone), [])

        @property
        def is_on(self):
            return any(coord.decisions[r].demand for r in self._rooms() if r in coord.decisions)

        @property
        def extra_state_attributes(self):
            names = {r: coord.config.rooms[r][0].name for r in self._rooms()}
            return {"rooms": list(names.values()),
                    "calling": [n for r, n in names.items() if r in coord.decisions and coord.decisions[r].demand]}

    entities = [BoilerWouldFire(), Observing(), Problem(), LowBattery()]
    entities += [RoomCalling(rid, cfg.name) for rid, (cfg, _b) in coord.config.rooms.items()]
    entities += [ZoneCalling(kind, zone_id, name) for kind, zone_id, name, _rooms in coord.zones()]
    async_add_entities(entities)
