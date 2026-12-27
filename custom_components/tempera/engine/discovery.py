"""Room discovery from registry snapshots. No Home Assistant imports.

The glue layer converts the HA area/device/entity registries into the plain records below; this module
decides what is a room, which entities belong to it and where its temperature should come from.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


@dataclass(frozen=True)
class AreaInfo:
    area_id: str
    name: str


@dataclass(frozen=True)
class DeviceInfo:
    device_id: str
    area_id: str | None = None


@dataclass(frozen=True)
class EntityInfo:
    entity_id: str
    platform: str
    device_id: str | None = None
    area_id: str | None = None  # the entity's own area, if it has one
    device_class: str | None = None
    hvac_modes: tuple[str, ...] = ()
    available: bool = True
    disabled: bool = False


class TempSourceKind(str, Enum):
    THERMOMETER = "thermometer"
    TRV = "trv"
    NEEDS_SENSOR = "needs_sensor"


@dataclass
class TempSource:
    kind: TempSourceKind
    entity_ids: list[str] = field(default_factory=list)
    why: str = ""


@dataclass
class RoomCandidate:
    area_id: str
    name: str
    trvs: list[str]
    thermometers: list[str]
    windows: list[str]
    temp_source: TempSource
    # Rooms with a TRV are pre-selected. Others (for example a kitchen heated by open radiators) are
    # offered but left for the user to tick.
    suggested: bool


def effective_area(entity: EntityInfo, devices: dict[str, DeviceInfo]) -> str | None:
    """An entity's own area wins, otherwise its device's area."""
    if entity.area_id:
        return entity.area_id
    if entity.device_id and entity.device_id in devices:
        return devices[entity.device_id].area_id
    return None


def is_trv(entity: EntityInfo) -> bool:
    """A heat-only climate entity. Excludes heat/cool units such as a car or an air conditioner."""
    if not entity.entity_id.startswith("climate."):
        return False
    modes = set(entity.hvac_modes)
    not_heat_only = {"cool", "heat_cool", "dry", "fan_only"}
    return "heat" in modes and not (modes & not_heat_only)


def discover(
    areas: list[AreaInfo],
    devices: list[DeviceInfo],
    entities: list[EntityInfo],
    ignore_platforms: set[str] | frozenset[str],
    own_platform: str = "tempera",
) -> list[RoomCandidate]:
    dev = {d.device_id: d for d in devices}
    usable = [
        e
        for e in entities
        if not e.disabled and e.platform != own_platform and e.platform not in ignore_platforms
    ]

    trvs_by_area: dict[str, list[EntityInfo]] = {}
    for e in usable:
        if is_trv(e):
            area = effective_area(e, dev)
            if area:
                trvs_by_area.setdefault(area, []).append(e)

    trv_devices = {e.device_id for group in trvs_by_area.values() for e in group if e.device_id}

    rooms: list[RoomCandidate] = []
    for area in sorted(areas, key=lambda a: a.name.lower()):
        trvs = sorted(trvs_by_area.get(area.area_id, []), key=lambda e: e.entity_id)

        thermometers = [
            e
            for e in usable
            if e.entity_id.startswith("sensor.")
            and e.device_class == "temperature"
            and e.device_id not in trv_devices  # a TRV's own sensor is the TRV reading, not a thermometer
            and effective_area(e, dev) == area.area_id
        ]
        thermometers.sort(key=lambda e: e.entity_id)
        windows = sorted(
            e.entity_id
            for e in usable
            if e.entity_id.startswith("binary_sensor.")
            and e.device_class in ("window", "door", "opening")
            and effective_area(e, dev) == area.area_id
        )

        if not trvs and not thermometers:
            continue  # nothing temperature-related in this area

        live_thermometers = [e.entity_id for e in thermometers if e.available]
        if live_thermometers:
            source = TempSource(
                TempSourceKind.THERMOMETER,
                live_thermometers[:1],
                "area thermometer" + (" (first of several; change if wrong)" if len(live_thermometers) > 1 else ""),
            )
        elif trvs:
            source = TempSource(
                TempSourceKind.TRV,
                [e.entity_id for e in trvs],
                "TRV fallback: no thermometer in the area"
                + (" (unavailable thermometer ignored)" if thermometers else ""),
            )
        else:
            source = TempSource(
                TempSourceKind.NEEDS_SENSOR,
                [],
                "no working thermometer and no TRV: pick a sensor",
            )

        rooms.append(
            RoomCandidate(
                area_id=area.area_id,
                name=area.name,
                trvs=[e.entity_id for e in trvs],
                thermometers=[e.entity_id for e in thermometers],
                windows=windows,
                temp_source=source,
                suggested=bool(trvs),
            )
        )
    return rooms
