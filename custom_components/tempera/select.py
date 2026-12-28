"""The house mode as a dropdown."""
from __future__ import annotations

from typing import TYPE_CHECKING

from .const import DOMAIN
from .control import entity_base

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant


async def async_setup_entry(hass: "HomeAssistant", entry: "ConfigEntry", async_add_entities) -> None:
    from homeassistant.components.select import SelectEntity

    coord = hass.data[DOMAIN][entry.entry_id]

    class HouseMode(entity_base(), SelectEntity):
        def __init__(self) -> None:
            self._attr_options = ["Schedule", *(m["name"] for m in coord.config.house_modes)]
            self._setup("select", coord, "house_mode", "Heating mode")

        @property
        def current_option(self):
            return coord.mode_name(coord.mode_id)

        async def async_select_option(self, option: str) -> None:
            mode = coord.find_mode(option)
            await self._check_mode(mode)
            if mode != coord.mode_id:
                await coord.async_house_mode(mode, who="the mode list")

    async_add_entities([HouseMode()])
