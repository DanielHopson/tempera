"""When the current house mode ends. With no mode on, setting it starts Holiday."""
from __future__ import annotations

from typing import TYPE_CHECKING

from .const import DOMAIN
from .control import entity_base

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant


async def async_setup_entry(hass: "HomeAssistant", entry: "ConfigEntry", async_add_entities) -> None:
    from homeassistant.components.datetime import DateTimeEntity
    from homeassistant.exceptions import HomeAssistantError

    coord = hass.data[DOMAIN][entry.entry_id]

    class ModeEnd(entity_base(), DateTimeEntity):
        def __init__(self) -> None:
            self._setup("datetime", coord, "holiday_return", "Heating mode end")

        @property
        def native_value(self):
            return coord.house.until

        async def async_set_value(self, value) -> None:
            mode = coord.house.mode
            try:
                if mode == "schedule":  # setting a time with no mode on means going away until then
                    mode = coord.find_mode("holiday")
                await self._check_mode(mode)
                await coord.async_house_mode(mode, value, who="the end time")
            except ValueError as err:
                raise HomeAssistantError(f"Tempera: {err}") from err

    async_add_entities([ModeEnd()])
