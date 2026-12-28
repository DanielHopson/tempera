"""Floors and the order rooms are shown in. Pure.

Tempera follows Home Assistant's floors until the person arranges their own. A room's `floor` is None to
follow its area, "" for no floor, or a floor id. Rooms keep the order they have in the config."""
from __future__ import annotations


def parse_floors(raw) -> list[dict[str, str]]:
    out, seen = [], set()
    for f in raw or []:
        fid, name = str(f.get("id", "")).strip(), str(f.get("name", "")).strip()
        if not fid or not name or fid in seen:
            raise ValueError("each floor needs a name and its own id")
        seen.add(fid)
        out.append({"id": fid, "name": name})
    return out


def arrange(rooms, floors, ha_floors, area_floor) -> list[tuple[str, str | None]]:
    """(room id, floor name) in the order to show them, from [(room id, area id, floor)].

    Rooms with no floor come last."""
    shown = list(floors or ha_floors)
    place = {f["id"]: (i, f["name"]) for i, f in enumerate(shown)}
    out = []
    for n, (rid, area, floor) in enumerate(rooms):
        fid = area_floor.get(area) if floor is None else floor
        i, name = place.get(fid, (len(shown), None))
        out.append((i, n, rid, name))
    return [(rid, name) for _i, _n, rid, name in sorted(out, key=lambda x: x[:2])]


def floor_members(rooms, floors, ha_floors, area_floor) -> list[tuple[str, str, list[str]]]:
    """(floor id, name, room ids) for each floor that has a room, from [(room id, area id, floor)]."""
    out = []
    for f in (floors or ha_floors):
        members = [rid for rid, area, floor in rooms
                   if (area_floor.get(area) if floor is None else floor) == f["id"]]
        if members:
            out.append((f["id"], f["name"], members))
    return out
