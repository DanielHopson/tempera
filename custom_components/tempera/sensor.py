"""Read-only Tempera sensors. In Observe mode these show what Tempera WOULD do."""
from __future__ import annotations

from typing import TYPE_CHECKING

from .const import DOMAIN
from .engine.entities import room_key
from .registry import device_info

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant


async def async_setup_entry(hass: "HomeAssistant", entry: "ConfigEntry", async_add_entities) -> None:
    from homeassistant.util import slugify
    from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
    from homeassistant.const import UnitOfTemperature

    coord = hass.data[DOMAIN][entry.entry_id]

    class Base(SensorEntity):
        _attr_should_poll = False

        def __init__(self, key: str, name: str, device=None) -> None:
            self._attr_unique_id = f"{DOMAIN}_{key}"
            self._attr_name = f"Tempera {name}"
            # keep ids as sensor.tempera_..., without the area Home Assistant would put in front
            self.entity_id = f"sensor.{slugify(self._attr_name)}"
            self._attr_device_info = device or device_info(hass)

        @property
        def available(self) -> bool:
            return coord.healthy

        async def async_added_to_hass(self) -> None:
            self.async_on_remove(coord.async_add_listener(self.async_write_ha_state))

    class RoomMode(Base):
        def __init__(self, rid: str, name: str) -> None:
            super().__init__(room_key(rid, "mode"), f"{name} mode", device_info(hass, coord, rid))
            self._rid = rid

        @property
        def native_value(self):
            d = coord.decisions.get(self._rid)
            return d.mode.value if d else None

        @property
        def extra_state_attributes(self):
            d = coord.decisions.get(self._rid)
            if not d:
                return {}
            return {"observe_only": coord.config.rooms[self._rid][1].mode != "active", "reason": d.reason,
                    "message": d.message, "demand": d.demand, "valve_pct": round(d.valve_pct, 1), **d.numbers}

    class RoomSetpoint(Base):
        _attr_device_class = SensorDeviceClass.TEMPERATURE
        _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS

        def __init__(self, rid: str, name: str) -> None:
            super().__init__(room_key(rid, "setpoint"), f"{name} setpoint", device_info(hass, coord, rid))
            self._rid = rid

        @property
        def native_value(self):
            d = coord.decisions.get(self._rid)
            return d.setpoint if d else None

    class LastDecision(Base):
        def __init__(self) -> None:
            super().__init__("last_decision", "last decision")

        @property
        def native_value(self):
            ev = coord.events.query(limit=1)
            return ev[0].message[:250] if ev else None

        @property
        def extra_state_attributes(self):
            return {"recent": [f"{e.ts:%H:%M} {e.message}" for e in coord.events.query(limit=15)],
                    "hub_mode": coord.config.hub.mode, "suggestion": coord.last_suggestion}

    class Today(Base):
        _attr_state_class = SensorStateClass.TOTAL_INCREASING

        def __init__(self, key: str, name: str, attr: str, unit: str | None) -> None:
            super().__init__(key, name)
            self._attr = attr
            self._attr_native_unit_of_measurement = unit

        @property
        def native_value(self):
            if self._attr == "litres":
                return coord.litres_today()
            day = coord.today()
            return round(getattr(day, self._attr), 1) if day else 0

    entities = [LastDecision(),
                Today("boiler_starts_today", "boiler starts today (would)", "boiler_starts", None),
                Today("boiler_run_today", "boiler run today (would)", "boiler_run_minutes", "min"),
                Today("actual_boiler_starts_today", "actual boiler starts today", "actual_boiler_starts", None),
                Today("actual_boiler_run_today", "actual boiler run today", "actual_boiler_run_minutes", "min"),
                Today("oil_today", "estimated oil today (would)", "litres", "L")]
    for rid, (cfg, _b) in coord.config.rooms.items():
        entities += [RoomMode(rid, cfg.name), RoomSetpoint(rid, cfg.name)]
    async_add_entities(entities)
