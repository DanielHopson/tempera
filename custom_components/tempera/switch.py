"""House-wide locks, for when you do not want the heating changed: radiator dials, cards, or both."""
from __future__ import annotations

from typing import TYPE_CHECKING

from .const import DOMAIN
from .control import entity_base

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant


async def async_setup_entry(hass: "HomeAssistant", entry: "ConfigEntry", async_add_entities) -> None:
    from homeassistant.components.switch import SwitchEntity
    from homeassistant.exceptions import HomeAssistantError

    coord = hass.data[DOMAIN][entry.entry_id]

    class Lock(entity_base(), SwitchEntity):
        _attr_icon = "mdi:lock"

        def __init__(self, key: str, name: str, which: tuple[str, ...]) -> None:
            self._which = which
            self._setup("switch", coord, key, name)

        @property
        def is_on(self):
            return all(n in coord.locks for n in self._which)

        @property
        def extra_state_attributes(self):
            until = [coord.locks[n] for n in self._which if coord.locks.get(n)]
            return {"until": min(until).isoformat() if until else None}

        async def _set(self, on: bool) -> None:
            user = await self._person()  # a voice assistant or automation is not a person
            if user is not None and not coord.is_tempera_admin(user.id, user.is_admin):
                raise HomeAssistantError("Tempera: only an administrator may lock or unlock the heating")
            await coord.async_lock(on, self._which)

        async def async_turn_on(self, **kwargs) -> None:
            await self._set(True)

        async def async_turn_off(self, **kwargs) -> None:
            await self._set(False)

    async_add_entities([Lock("dial_lock", "Radiator lock", ("dials",)), Lock("card_lock", "Card lock", ("cards",)),
                        Lock("lock_everything", "Lock everything", ("dials", "cards"))])
