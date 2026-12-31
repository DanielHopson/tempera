"""A thermostat for each room, group and floor, for dashboards and voice assistants.

`heat` follows the schedule; `off` is frost protection until turned on again. Setting a temperature holds it
until the next scheduled change."""
from __future__ import annotations

from typing import TYPE_CHECKING

from .const import DOMAIN
from .control import entity_base
from .engine.entities import room_key, zone_climate_key
from .engine.room import RoomMode

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant


async def async_setup_entry(hass: "HomeAssistant", entry: "ConfigEntry", async_add_entities) -> None:
    from homeassistant.components.climate import (
        ClimateEntity, ClimateEntityFeature, HVACAction, HVACMode,
    )
    from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature

    coord = hass.data[DOMAIN][entry.entry_id]
    # Home Assistant renamed these in 2026; older versions only know the old names.
    native = hasattr(ClimateEntity, "native_current_temperature")

    class Thermostat(entity_base(), ClimateEntity):
        if native:
            _attr_native_temperature_unit = UnitOfTemperature.CELSIUS
        else:
            _attr_temperature_unit = UnitOfTemperature.CELSIUS
        _attr_hvac_modes = [HVACMode.HEAT, HVACMode.OFF]
        _attr_target_temperature_step = 0.5
        _enable_turn_on_off_backwards_compatibility = False
        _attr_supported_features = (ClimateEntityFeature.TARGET_TEMPERATURE | ClimateEntityFeature.PRESET_MODE
                                    | ClimateEntityFeature.TURN_ON | ClimateEntityFeature.TURN_OFF)

        def rooms(self) -> list[str]:
            raise NotImplementedError

        def _known(self) -> list[str]:
            return [r for r in self.rooms() if r in coord.decisions]

        def _mean(self, values) -> float | None:
            values = [v for v in values if v is not None]
            return round(sum(values) / len(values), 1) if values else None

        @property
        def available(self) -> bool:
            return coord.healthy and bool(self._known())

        def _current(self):
            return self._mean(coord.decisions[r].numbers.get("current") for r in self._known())

        def _target(self):
            return self._mean(coord.decisions[r].setpoint for r in self._known())

        if native:
            native_current_temperature = property(_current)
            native_target_temperature = property(_target)
        else:
            current_temperature = property(_current)
            target_temperature = property(_target)

        @property
        def min_temp(self):
            limits = [coord.config.rooms[r][0].min_temp for r in self.rooms()]
            return min((5.0 if v is None else v for v in limits), default=5.0)

        @property
        def max_temp(self):
            limits = [coord.config.rooms[r][0].max_temp for r in self.rooms()]
            return max((30.0 if v is None else v for v in limits), default=30.0)

        @property
        def hvac_mode(self):
            states = [coord.room_states.get(r) for r in self.rooms()]
            all_off = bool(states) and all(s is not None and s.off for s in states)
            return HVACMode.OFF if all_off or coord.mode_id == "off" else HVACMode.HEAT

        @property
        def hvac_action(self):
            if any(coord.decisions[r].demand for r in self._known()):
                return HVACAction.HEATING
            return HVACAction.OFF if self.hvac_mode == HVACMode.OFF else HVACAction.IDLE

        @property
        def preset_modes(self):
            return ["none", *(n for n in coord.config.params.house_temps if n != "frost")]

        @property
        def preset_mode(self):
            found = set()
            for r in self._known():
                d, st = coord.decisions[r], coord.room_states.get(r)
                if d.mode is RoomMode.BOOST:
                    found.add("boost")
                else:
                    found.add((st.override_mode if st and st.override_until else None) or "none")
            return found.pop() if len(found) == 1 else "none"

        async def async_set_temperature(self, **kwargs) -> None:
            if kwargs.get("hvac_mode") is not None:
                await self.async_set_hvac_mode(kwargs["hvac_mode"])
            temp = kwargs.get(ATTR_TEMPERATURE)
            if temp is None:
                return
            await self._check(self.rooms())
            for rid in self.rooms():
                rcfg = coord.config.rooms[rid][0]
                low = 5.0 if rcfg.min_temp is None else rcfg.min_temp
                high = 30.0 if rcfg.max_temp is None else rcfg.max_temp
                await coord.async_room_off([rid], False, who="a thermostat")
                await coord.async_set_temperature(rid, max(low, min(high, temp)), who="a thermostat",
                                                  until_next=True)

        async def async_set_hvac_mode(self, hvac_mode) -> None:
            await self._check(self.rooms())
            off = hvac_mode == HVACMode.OFF
            if not off and coord.mode_id == "off":
                await coord.async_house_mode("schedule", who="a thermostat")
            await coord.async_room_off(self.rooms(), off, who="a thermostat")

        async def async_turn_on(self) -> None:
            await self.async_set_hvac_mode(HVACMode.HEAT)

        async def async_turn_off(self) -> None:
            await self.async_set_hvac_mode(HVACMode.OFF)

        async def async_set_preset_mode(self, preset_mode: str) -> None:
            await self._check(self.rooms(), "boost" if preset_mode == "boost" else "temporary")
            for rid in self.rooms():
                if preset_mode == "boost":
                    await coord.async_boost(rid)
                    continue
                await coord.async_boost(rid, cancel=True)
                if preset_mode == "none":
                    await coord.async_set_temperature(rid, None, who="a thermostat")
                else:
                    await coord.async_set_temperature(rid, None, who="a thermostat", until_next=True,
                                                      mode=preset_mode)

    class RoomThermostat(Thermostat):
        def __init__(self, rid: str, name: str) -> None:
            self._rid = rid
            self._setup("climate", coord, room_key(rid, "climate"), f"{name} heating",
                        coord.config.rooms[rid][1].area_id)

        def rooms(self) -> list[str]:
            return [self._rid]

    class ZoneThermostat(Thermostat):
        def __init__(self, kind: str, zone_id: str, name: str) -> None:
            self._zone = (kind, zone_id)
            self._setup("climate", coord, zone_climate_key(kind, zone_id), f"{name} heating")

        def rooms(self) -> list[str]:
            return next((z[3] for z in coord.zones() if z[:2] == self._zone), [])

    entities = [RoomThermostat(rid, cfg.name) for rid, (cfg, _b) in coord.config.rooms.items()]
    entities += [ZoneThermostat(kind, zone_id, name) for kind, zone_id, name, _rooms in coord.zones()]
    async_add_entities(entities)
