"""Tempera binary sensors: would the boiler fire, and is Tempera in control."""
from __future__ import annotations

from typing import TYPE_CHECKING

from .const import DOMAIN

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant


async def async_setup_entry(hass: "HomeAssistant", entry: "ConfigEntry", async_add_entities) -> None:
    from homeassistant.components.binary_sensor import BinarySensorEntity
    from homeassistant.helpers.device_registry import DeviceInfo

    coord = hass.data[DOMAIN][entry.entry_id]

    class Base(BinarySensorEntity):
        _attr_should_poll = False

        def __init__(self, key: str, name: str) -> None:
            self._attr_unique_id = f"{DOMAIN}_{key}"
            self._attr_name = f"Tempera {name}"
            self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, "hub")}, name="Tempera", manufacturer="Tempera")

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

    async_add_entities([BoilerWouldFire(), Observing(), Problem()])
