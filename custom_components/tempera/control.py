"""Shared by the controllable entities (thermostats, buttons, mode): names, devices and who may use them."""
from __future__ import annotations

from .const import DOMAIN


def entity_base():
    """The mixin, built here so this module imports without Home Assistant."""
    from homeassistant.exceptions import HomeAssistantError
    from homeassistant.helpers import entity_registry as er
    from homeassistant.util import slugify

    class Control:
        _attr_should_poll = False

        def _setup(self, platform: str, coord, key: str, name: str, area: str | None = None) -> None:
            """No device: Home Assistant would put its name in front, and the name is what gets spoken."""
            self.coord = coord
            self._attr_unique_id = f"{DOMAIN}_{key}"
            self._attr_name = name  # no "Tempera" in front: this is what is said to a voice assistant
            self.entity_id = f"{platform}.{slugify('tempera ' + name)}"
            self._area = area

        @property
        def available(self) -> bool:
            return self.coord.healthy

        async def async_added_to_hass(self) -> None:
            self.async_on_remove(self.coord.async_add_listener(self.async_write_ha_state))
            entry = self.registry_entry
            if self._area and entry and not entry.area_id:  # so voice assistants know which room it is
                er.async_get(self.hass).async_update_entity(self.entity_id, area_id=self._area)

        async def _person(self):
            """The signed-in person behind this call, or None for a voice assistant or automation."""
            uid = self._context.user_id if self._context else None
            user = await self.hass.auth.async_get_user(uid) if uid else None
            return None if user is None or user.system_generated else user

        async def _check_mode(self, mode_id: str) -> None:
            user = await self._person()
            if user is not None and self.coord.cards_locked:
                raise HomeAssistantError("Tempera: changes from cards are locked")
            if user is not None and not self.coord.may_mode(user.id, user.is_admin, mode_id):
                raise HomeAssistantError("Tempera: you may not switch that heating mode")

        async def _check(self, rooms, action: str = "temporary") -> None:
            """A signed-in person is held to their card permissions. Voice assistants and automations,
            which arrive as a system user or none, are not."""
            user = await self._person()
            if user is None:
                return
            if self.coord.cards_locked:
                raise HomeAssistantError("Tempera: changes from cards are locked")
            for rid in rooms:
                if action not in self.coord.can(user.id, user.is_admin, rid):
                    raise HomeAssistantError(f"Tempera: you may not change {self.coord.config.rooms[rid][0].name}")

    return Control
