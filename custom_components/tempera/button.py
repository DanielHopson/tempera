"""One-press actions: a voice assistant sees these as scenes ("activate advance lounge")."""
from __future__ import annotations

from typing import TYPE_CHECKING

from .const import DOMAIN
from .control import entity_base
from .engine.entities import house_buttons, room_key

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant


async def async_setup_entry(hass: "HomeAssistant", entry: "ConfigEntry", async_add_entities) -> None:
    from homeassistant.components.button import ButtonEntity
    from homeassistant.exceptions import HomeAssistantError

    coord = hass.data[DOMAIN][entry.entry_id]

    class RoomButton(entity_base(), ButtonEntity):
        def __init__(self, rid: str, name: str, what: str) -> None:
            self._rid, self._what = rid, what
            self._setup("button", coord, room_key(rid, what), f"{what.capitalize()} {name}",
                        coord.config.rooms[rid][1].area_id)

        async def async_press(self) -> None:
            await self._check([self._rid], "boost" if self._what == "boost" else "temporary")
            try:
                if self._what == "boost":
                    await coord.async_boost(self._rid)
                elif self._what == "advance":
                    # pressing a button twice must not undo it, unlike the toggle on the cards
                    state = coord.room_states.get(self._rid)
                    if not (state and state.override_advance and state.override_until):
                        await coord.async_advance(self._rid, who="a button")
                else:
                    await coord.async_boost(self._rid, cancel=True)
                    await coord.async_set_temperature(self._rid, None, who="a button")
            except ValueError as err:
                raise HomeAssistantError(f"Tempera: {err}") from err

    class HouseButton(entity_base(), ButtonEntity):
        def __init__(self, mode: str, name: str) -> None:
            self._mode = mode
            self._setup("button", coord, f"house_{mode}", name)

        async def async_press(self) -> None:
            await self._check_mode(self._mode)
            # pressing the mode that is already on keeps its end time
            if self._mode == "schedule" or coord.house.mode != self._mode:
                await coord.async_house_mode(self._mode, who="a button")

    entities = [HouseButton(mode, name) for mode, name in house_buttons(coord.config.house_modes)]
    for rid, (cfg, _b) in coord.config.rooms.items():
        entities += [RoomButton(rid, cfg.name, what) for what in ("advance", "boost", "resume")]
    async_add_entities(entities)
