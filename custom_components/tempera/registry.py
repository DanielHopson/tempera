"""Builds the plain discovery snapshot from Home Assistant's registries, and turns discovery results
into room configs. Home Assistant imports are deferred so the module imports without HA."""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .const import DOMAIN
from .engine.entities import expected, room_device, zone_device
from .engine.discovery import AreaInfo, DeviceInfo, EntityInfo, RoomCandidate, discover

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant


def snapshot(hass: "HomeAssistant") -> tuple[list[AreaInfo], list[DeviceInfo], list[EntityInfo]]:
    from homeassistant.helpers import area_registry as ar
    from homeassistant.helpers import device_registry as dr
    from homeassistant.helpers import entity_registry as er

    areas = [AreaInfo(a.id, a.name) for a in ar.async_get(hass).async_list_areas()]
    devices = [DeviceInfo(d.id, d.area_id) for d in dr.async_get(hass).devices.values()]
    entities: list[EntityInfo] = []
    for e in er.async_get(hass).entities.values():
        st = hass.states.get(e.entity_id)
        modes: tuple[str, ...] = ()
        if e.domain == "climate" and st is not None:
            modes = tuple(str(getattr(m, "value", m)) for m in st.attributes.get("hvac_modes", ()))
        entities.append(
            EntityInfo(
                entity_id=e.entity_id,
                platform=e.platform,
                device_id=e.device_id,
                area_id=e.area_id,
                device_class=e.device_class or e.original_device_class,
                hvac_modes=modes,
                available=st is not None and st.state != "unavailable",
                disabled=e.disabled_by is not None,
            )
        )
    return areas, devices, entities


def find_valve_numbers(hass: "HomeAssistant", climate_id: str) -> tuple[str | None, str | None, bool]:
    """Opening/closing degree number entities on the same device as a TRV. The third value is True if
    either is disabled in the entity registry (they are disabled by default on the SONOFF TRVZB)."""
    from homeassistant.helpers import entity_registry as er

    reg = er.async_get(hass)
    trv = reg.async_get(climate_id)
    if trv is None or trv.device_id is None:
        return None, None, False
    opening = closing = None
    disabled = False
    for e in er.async_entries_for_device(reg, trv.device_id, include_disabled_entities=True):
        if e.domain != "number":
            continue
        name = e.entity_id
        if "opening_degree" in name:
            opening = e.entity_id
        elif "closing_degree" in name:
            closing = e.entity_id
        else:
            continue
        disabled = disabled or e.disabled_by is not None
    return opening, closing, disabled


def trv_extras(hass: "HomeAssistant", climate_id: str) -> tuple[str | None, str | None]:
    """(child lock switch, battery sensor) on the same device as a radiator valve."""
    from homeassistant.helpers import entity_registry as er

    registry = er.async_get(hass)
    entry = registry.async_get(climate_id)
    if entry is None or entry.device_id is None:
        return None, None
    lock = battery = None
    for other in er.async_entries_for_device(registry, entry.device_id):
        if other.domain == "switch" and "child_lock" in f"{other.entity_id} {other.translation_key} {other.unique_id}":
            lock = other.entity_id
        elif other.domain == "sensor" and (other.device_class or other.original_device_class) == "battery":
            battery = other.entity_id
    return lock, battery


def floor_layout(hass: "HomeAssistant") -> tuple[list[dict[str, str]], dict[str, str]]:
    """Home Assistant's floors in order, and which floor each area is on."""
    from homeassistant.helpers import area_registry as ar
    from homeassistant.helpers import floor_registry as fr

    floors = [{"id": f.floor_id, "name": f.name} for f in fr.async_get(hass).async_list_floors()]
    areas = {a.id: a.floor_id for a in ar.async_get(hass).async_list_areas() if a.floor_id}
    return floors, areas


def rooms_from_discovery(hass: "HomeAssistant", ignore: set[str], include_unsuggested: bool = False) -> tuple[list[dict[str, Any]], list[str]]:
    """Room config dicts (importable format) for discovered rooms, plus warnings."""
    areas, devices, entities = snapshot(hass)
    candidates: list[RoomCandidate] = discover(areas, devices, entities, ignore)
    rooms: list[dict[str, Any]] = []
    warnings: list[str] = []
    for c in candidates:
        if not c.suggested and not include_unsuggested:
            continue
        trvs = []
        for climate_id in c.trvs:
            opening, closing, disabled = find_valve_numbers(hass, climate_id)
            if disabled:
                warnings.append(f"{c.name}: valve opening/closing number entities for {climate_id} are disabled; enable them for valve control")
            trvs.append({"climate": climate_id, "opening_number": opening, "closing_number": closing})
        rooms.append(
            {
                "id": c.area_id,
                "name": c.name,
                "area_id": c.area_id,
                "mode": "observe",
                "trvs": trvs,
                "temp_source": {"kind": c.temp_source.kind.value, "entities": c.temp_source.entity_ids},
                "windows": c.windows,
                "ranges": {},
            }
        )
        if c.temp_source.kind.value == "needs_sensor":
            warnings.append(f"{c.name}: needs a temperature sensor")
    return rooms, warnings


def _via_hub(coord) -> dict:
    """How a room or zone device points at the house device. Newer Home Assistant wants its registry id."""
    hub_id = getattr(coord, "hub_device_id", None)
    return {"via_device_id": hub_id} if hub_id else {"via_device": (DOMAIN, "hub")}


def register_hub(hass: "HomeAssistant", entry_id: str) -> str | None:
    """Create the house device before anything points at it. None where ids are not supported."""
    from inspect import signature

    from homeassistant.helpers import device_registry as dr

    registry = dr.async_get(hass)
    if "via_device_id" not in signature(registry.async_get_or_create).parameters:
        return None
    return registry.async_get_or_create(config_entry_id=entry_id, identifiers={(DOMAIN, "hub")},
                                        name="Tempera", manufacturer="Tempera").id


def device_info(hass: "HomeAssistant", coord=None, room_id: str | None = None, zone: tuple | None = None):
    """The device an entity belongs to: the house, one room, or one group or floor."""
    from homeassistant.helpers import area_registry as ar
    from homeassistant.helpers.device_registry import DeviceInfo

    hub = (DOMAIN, "hub")
    via = _via_hub(coord)
    if room_id is not None:
        cfg, binding = coord.config.rooms[room_id]
        area = ar.async_get(hass).async_get_area(binding.area_id) if binding.area_id else None
        extra = {"suggested_area": area.name} if area else {}
        return DeviceInfo(identifiers={(DOMAIN, room_device(room_id))}, name=f"Tempera {cfg.name}",
                          manufacturer="Tempera", model="Room", **via, **extra)
    if zone is not None:
        kind, zone_id, name = zone
        return DeviceInfo(identifiers={(DOMAIN, zone_device(kind, zone_id))}, name=f"Tempera {name} {kind}",
                          manufacturer="Tempera", model=kind.title(), **via)
    return DeviceInfo(identifiers={hub}, name="Tempera", manufacturer="Tempera")


def remove_stale(hass: "HomeAssistant", entry_id: str, coord) -> None:
    """Remove the entities and devices of rooms, groups and floors that are gone."""
    from homeassistant.helpers import device_registry as dr
    from homeassistant.helpers import entity_registry as er

    keys, devices = expected(coord.config.rooms, coord.zones(), coord.config.house_modes)
    entities = er.async_get(hass)
    for item in er.async_entries_for_config_entry(entities, entry_id):
        if item.unique_id.removeprefix(f"{DOMAIN}_") not in keys:
            entities.async_remove(item.entity_id)
    registry = dr.async_get(hass)
    for device in dr.async_entries_for_config_entry(registry, entry_id):
        if not any(domain == DOMAIN and key in devices for domain, key in device.identifiers):
            registry.async_remove_device(device.id)
