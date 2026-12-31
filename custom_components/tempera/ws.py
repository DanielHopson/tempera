"""Websocket API used by the Tempera panels. Reads are open to any logged-in user; everything that
changes configuration is checked here on the backend, not just hidden in the UI."""
from __future__ import annotations

from datetime import date, datetime
from typing import TYPE_CHECKING

from . import api
from .const import DOMAIN
from .engine.config_io import SHARED, builtin_room, config_to_dict
from .engine.permissions import validate_permissions

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant


LOCKED = "Changes from cards are locked"


def async_register(hass: "HomeAssistant") -> None:
    import voluptuous as vol
    from homeassistant.components import websocket_api
    from homeassistant.util import dt as dt_util

    def _admin_ok(connection, coord) -> bool:
        u = connection.user
        return api.has_admin_access(u.is_admin, u.id, coord.storage.config.get("admin_users", []))

    def _entry_id(hass_: "HomeAssistant") -> str:
        return next(iter(hass_.data[DOMAIN]))

    def _view(coord, connection) -> dict:
        u = connection.user
        return coord.panel_state(_admin_ok(connection, coord), u.id, u.is_admin)

    def _may(coord, connection, msg, component: str) -> bool:
        """Checked here, not just hidden in the card."""
        u = connection.user
        if msg["room_id"] not in coord.config.rooms:
            connection.send_error(msg["id"], "not_found", "Unknown room")
            return False
        if component in coord.can(u.id, u.is_admin, msg["room_id"]):
            return True
        connection.send_error(msg["id"], "unauthorized", LOCKED if coord.cards_locked else "You are not allowed to change that in this room")
        return False

    def _need_coord(hass_, connection, msg):
        coord = api.get_coordinator(hass_)
        if coord is None:
            connection.send_error(msg["id"], "not_ready", "Tempera is not set up")
        return coord

    def _need_admin(hass_, connection, msg):
        coord = _need_coord(hass_, connection, msg)
        if coord is None:
            return None
        if not _admin_ok(connection, coord):
            connection.send_error(msg["id"], "unauthorized", "Tempera admin access required")
            return None
        return coord

    @websocket_api.websocket_command({vol.Required("type"): "tempera/state"})
    @websocket_api.async_response
    async def ws_state(hass_, connection, msg):
        coord = _need_coord(hass_, connection, msg)
        if coord:
            connection.send_result(msg["id"], _view(coord, connection))

    @websocket_api.websocket_command(
        {vol.Required("type"): "tempera/boost", vol.Required("room_id"): str, vol.Optional("cancel", default=False): bool}
    )
    @websocket_api.async_response
    async def ws_boost(hass_, connection, msg):
        coord = _need_coord(hass_, connection, msg)
        if coord and _may(coord, connection, msg, "boost"):
            try:
                await coord.async_boost(msg["room_id"], msg["cancel"])
            except ValueError as err:
                connection.send_error(msg["id"], "invalid", str(err))
                return
            connection.send_result(msg["id"], _view(coord, connection))

    @websocket_api.websocket_command({
        vol.Required("type"): "tempera/set_temperature", vol.Required("room_id"): str,
        vol.Required("temperature"): vol.Any(None, vol.Coerce(float)), vol.Optional("minutes", default=60): vol.Coerce(float),
        vol.Optional("until_next", default=False): bool,
        vol.Optional("mode"): str,
    })
    @websocket_api.async_response
    async def ws_set_temperature(hass_, connection, msg):
        coord = _need_coord(hass_, connection, msg)
        if not (coord and _may(coord, connection, msg, "temporary")):
            return
        try:
            await coord.async_set_temperature(msg["room_id"], msg["temperature"], msg["minutes"], connection.user.name or "a card",
                                              msg["until_next"], msg.get("mode"))
        except ValueError as err:
            connection.send_error(msg["id"], "invalid", str(err))
            return
        connection.send_result(msg["id"], _view(coord, connection))

    @websocket_api.websocket_command(
        {vol.Required("type"): "tempera/room_off", vol.Required("room_id"): str, vol.Required("off"): bool}
    )
    @websocket_api.async_response
    async def ws_room_off(hass_, connection, msg):
        coord = _need_coord(hass_, connection, msg)
        if coord and _may(coord, connection, msg, "temporary"):
            await coord.async_room_off([msg["room_id"]], msg["off"], connection.user.name or "a card")
            connection.send_result(msg["id"], _view(coord, connection))

    def _when(text: str | None):
        """A time without a zone is Home Assistant's local time."""
        if not text:
            return None
        value = datetime.fromisoformat(text)
        return value if value.tzinfo else value.replace(tzinfo=dt_util.get_default_time_zone())

    async def _house_action(connection, msg, coord, mode: str, action) -> None:
        u = connection.user
        try:
            if not coord.may_mode(u.id, u.is_admin, coord.find_mode(mode)):
                connection.send_error(msg["id"], "unauthorized", LOCKED if coord.cards_locked else "You may not switch that heating mode")
                return
            await action(u.name or "a card")
        except ValueError as err:
            connection.send_error(msg["id"], "invalid", str(err))
            return
        connection.send_result(msg["id"], _view(coord, connection))

    @websocket_api.websocket_command({
        vol.Required("type"): "tempera/house_mode", vol.Required("mode"): str, vol.Optional("until"): str,
    })
    @websocket_api.async_response
    async def ws_house_mode(hass_, connection, msg):
        coord = _need_coord(hass_, connection, msg)
        if coord:
            await _house_action(connection, msg, coord, msg["mode"], lambda who: coord.async_house_mode(
                msg["mode"], _when(msg.get("until")), who))

    @websocket_api.websocket_command({
        vol.Required("type"): "tempera/book_mode", vol.Required("mode"): str, vol.Required("start"): str,
        vol.Required("end"): str,
    })
    @websocket_api.async_response
    async def ws_book_mode(hass_, connection, msg):
        coord = _need_coord(hass_, connection, msg)
        if coord:
            await _house_action(connection, msg, coord, msg["mode"], lambda who: coord.async_book_mode(
                msg["mode"], _when(msg["start"]), _when(msg["end"]), who))

    @websocket_api.websocket_command({vol.Required("type"): "tempera/pause", vol.Required("minutes"): vol.Coerce(float)})
    @websocket_api.async_response
    async def ws_pause(hass_, connection, msg):
        coord = _need_coord(hass_, connection, msg)
        if coord:
            await _house_action(connection, msg, coord, "off", lambda who: coord.async_pause(msg["minutes"], who))

    @websocket_api.websocket_command({vol.Required("type"): "tempera/unpause"})
    @websocket_api.async_response
    async def ws_unpause(hass_, connection, msg):
        coord = _need_coord(hass_, connection, msg)
        if coord:
            await _house_action(connection, msg, coord, "off", lambda who: coord.async_resume_heating(who))

    @websocket_api.websocket_command({vol.Required("type"): "tempera/cancel_booking", vol.Required("booking"): str})
    @websocket_api.async_response
    async def ws_cancel_booking(hass_, connection, msg):
        coord = _need_coord(hass_, connection, msg)
        if not coord:
            return
        booked = next((b for b in coord.house.bookings if b.id == msg["booking"]), None)
        if booked is None:
            connection.send_error(msg["id"], "not_found", "There is no such booking")
            return
        await _house_action(connection, msg, coord, booked.mode,
                            lambda who: coord.async_cancel_booking(booked.id, who))

    @websocket_api.websocket_command({vol.Required("type"): "tempera/advance", vol.Required("room_id"): str})
    @websocket_api.async_response
    async def ws_advance(hass_, connection, msg):
        coord = _need_coord(hass_, connection, msg)
        if not (coord and _may(coord, connection, msg, "temporary")):
            return
        try:
            await coord.async_advance(msg["room_id"], connection.user.name or "a card")
        except ValueError as err:
            connection.send_error(msg["id"], "invalid", str(err))
            return
        connection.send_result(msg["id"], _view(coord, connection))

    @websocket_api.websocket_command({
        vol.Required("type"): "tempera/edit_room", vol.Required("room_id"): str,
        vol.Optional("levels"): {str: vol.Coerce(float)}, vol.Optional("ranges"): {str: list},
    })
    @websocket_api.async_response
    async def ws_edit_room(hass_, connection, msg):
        coord = _need_coord(hass_, connection, msg)
        if not coord:
            return
        for key, component in (("levels", "levels"), ("ranges", "times")):
            if msg.get(key) and not _may(coord, connection, msg, component):
                return
        try:
            await coord.async_edit_room(msg["room_id"], levels=msg.get("levels"), ranges=msg.get("ranges"),
                                        who=connection.user.name or "a card")
        except KeyError:
            connection.send_error(msg["id"], "not_found", "Unknown room")
            return
        except (TypeError, ValueError) as err:
            connection.send_error(msg["id"], "invalid", str(err))
            return
        connection.send_result(msg["id"], _view(coord, connection))

    @websocket_api.websocket_command({
        vol.Required("type"): "tempera/day", vol.Optional("room_id"): str,
        vol.Optional("offset", default=0): vol.All(int, vol.Range(min=-13, max=7)),
    })
    @websocket_api.async_response
    async def ws_day(hass_, connection, msg):
        coord = _need_coord(hass_, connection, msg)
        if not coord:
            return
        rooms = [msg["room_id"]] if "room_id" in msg else list(coord.config.rooms)
        if any(r not in coord.config.rooms for r in rooms):
            connection.send_error(msg["id"], "not_found", "Unknown room")
            return
        connection.send_result(msg["id"], {r: await coord.room_day(r, msg["offset"]) for r in rooms})

    @websocket_api.websocket_command({
        vol.Required("type"): "tempera/skip", vol.Required("room_id"): str, vol.Required("date"): str,
        vol.Optional("skip", default=True): bool,
    })
    @websocket_api.async_response
    async def ws_skip(hass_, connection, msg):
        coord = _need_coord(hass_, connection, msg)
        if not (coord and _may(coord, connection, msg, "times")):
            return
        try:
            await coord.async_skip(msg["room_id"], date.fromisoformat(msg["date"]), msg["skip"],
                                   connection.user.name or "a card")
        except ValueError as err:
            connection.send_error(msg["id"], "invalid", str(err))
            return
        connection.send_result(msg["id"], _view(coord, connection))

    @websocket_api.websocket_command({vol.Required("type"): "tempera/get_permissions"})
    @websocket_api.require_admin
    @websocket_api.async_response
    async def ws_get_permissions(hass_, connection, msg):
        coord = _need_coord(hass_, connection, msg)
        if coord:
            connection.send_result(msg["id"], coord.permissions())

    @websocket_api.websocket_command({vol.Required("type"): "tempera/set_permissions", vol.Required("permissions"): dict})
    @websocket_api.require_admin
    @websocket_api.async_response
    async def ws_set_permissions(hass_, connection, msg):
        coord = _need_coord(hass_, connection, msg)
        if not coord:
            return
        try:
            coord.storage.config["permissions"] = validate_permissions(msg["permissions"])
        except (AttributeError, TypeError, ValueError) as err:
            connection.send_error(msg["id"], "invalid", str(err))
            return
        await coord.storage.async_save_config()
        connection.send_result(msg["id"], {"saved": True})

    @websocket_api.websocket_command({vol.Required("type"): "tempera/learning"})
    @websocket_api.async_response
    async def ws_learning(hass_, connection, msg):
        coord = _need_admin(hass_, connection, msg)
        if coord:
            connection.send_result(msg["id"], coord.learning_report())

    @websocket_api.websocket_command({
        vol.Required("type"): "tempera/learning_action",
        vol.Required("action"): vol.In(("apply", "undo", "relearn", "history", "off", "suggest", "auto")),
        vol.Required("scope"): str,
    })
    @websocket_api.async_response
    async def ws_learning_action(hass_, connection, msg):
        coord = _need_admin(hass_, connection, msg)
        if not coord:
            return
        action = msg["action"]
        try:
            rids = coord.learning_scope(msg["scope"])
            if action == "apply":
                done = await coord.async_apply_learning(rids)
            elif action == "undo":
                done = await coord.async_undo_learning(rids)
            elif action == "relearn":
                done = await coord.async_relearn(rids)
            elif action == "history":
                done = await coord.async_seed(rids)
            else:
                done = await coord.async_set_learning_mode(rids, action)
        except ValueError as err:
            connection.send_error(msg["id"], "refused", str(err))
            return
        await coord.async_refresh()
        connection.send_result(msg["id"], {"done": done, "report": coord.learning_report()})

    @websocket_api.websocket_command({vol.Required("type"): "tempera/get_config"})
    @websocket_api.async_response
    async def ws_get_config(hass_, connection, msg):
        coord = _need_admin(hass_, connection, msg)
        if coord:
            connection.send_result(msg["id"], {
                "config": config_to_dict(coord.config),
                "rev": coord.storage.config.get("rev", 0),
                "layout": dict(zip(("ha_floors", "area_floor"), coord.floor_source())),
                "admin_users": coord.storage.config.get("admin_users", []),
                "builtin": builtin_room(),
                "shared": {k: list(v) for k, v in SHARED.items()},
                "entities": [
                    {"id": st.entity_id, "name": st.name, "device_class": st.attributes.get("device_class")}
                    for st in sorted(hass_.states.async_all(), key=lambda st: st.entity_id)
                ],
            })

    @websocket_api.websocket_command(
        {vol.Required("type"): "tempera/save_config", vol.Required("config"): dict, vol.Optional("confirm_active", default=False): bool, vol.Optional("rev"): int}
    )
    @websocket_api.async_response
    async def ws_save_config(hass_, connection, msg):
        coord = _need_admin(hass_, connection, msg)
        if not coord:
            return
        if "rev" in msg and msg["rev"] != coord.storage.config.get("rev", 0):
            connection.send_error(msg["id"], "stale", "Settings were changed elsewhere since you opened this page. Reload it and try again.")
            return
        try:
            await api.save_config(hass_, coord, _entry_id(hass_), msg["config"],
                                  who=connection.user.name or "panel", confirm_active=msg["confirm_active"])
        except PermissionError:
            connection.send_error(msg["id"], "confirm_required", "This change would let Tempera control your heating. Confirm to continue.")
            return
        except ValueError as err:
            connection.send_error(msg["id"], "invalid_config", str(err))
            return
        connection.send_result(msg["id"], {"saved": True})

    @websocket_api.websocket_command({vol.Required("type"): "tempera/discover", vol.Optional("include_unsuggested", default=False): bool})
    @websocket_api.async_response
    async def ws_discover(hass_, connection, msg):
        coord = _need_admin(hass_, connection, msg)
        if coord:
            connection.send_result(msg["id"], await api.discover(hass_, coord, _entry_id(hass_), msg["include_unsuggested"]))

    @websocket_api.websocket_command(
        {vol.Required("type"): "tempera/events", vol.Optional("room"): str, vol.Optional("limit", default=100): vol.All(int, vol.Range(min=1, max=500))}
    )
    @websocket_api.async_response
    async def ws_events(hass_, connection, msg):
        coord = _need_admin(hass_, connection, msg)
        if coord:
            evs = coord.events.query(room=msg.get("room"), limit=msg["limit"])
            connection.send_result(msg["id"], [e.to_dict() for e in evs])

    @websocket_api.websocket_command({vol.Required("type"): "tempera/rollups", vol.Optional("days", default=14): vol.All(int, vol.Range(min=1, max=366))})
    @websocket_api.async_response
    async def ws_rollups(hass_, connection, msg):
        coord = _need_admin(hass_, connection, msg)
        if coord:
            days = sorted(coord.rollups.days.items(), reverse=True)[: msg["days"]]
            connection.send_result(msg["id"], [{"date": d.isoformat(), **r.to_dict()} for d, r in days])

    @websocket_api.websocket_command({vol.Required("type"): "tempera/users"})
    @websocket_api.require_admin
    @websocket_api.async_response
    async def ws_users(hass_, connection, msg):
        users = await hass_.auth.async_get_users()
        connection.send_result(msg["id"], [
            {"id": u.id, "name": u.name, "is_admin": u.is_admin}
            for u in users if u.is_active and not u.system_generated
        ])

    @websocket_api.websocket_command({vol.Required("type"): "tempera/set_admin_users", vol.Required("users"): [str]})
    @websocket_api.require_admin
    @websocket_api.async_response
    async def ws_set_admin_users(hass_, connection, msg):
        coord = _need_coord(hass_, connection, msg)
        if coord:
            coord.storage.config["admin_users"] = list(msg["users"])
            await coord.storage.async_save_config()
            connection.send_result(msg["id"], {"saved": True})

    for cmd in (ws_state, ws_house_mode, ws_book_mode, ws_cancel_booking, ws_pause, ws_unpause, ws_boost, ws_room_off, ws_advance, ws_get_config, ws_learning, ws_learning_action, ws_save_config, ws_discover, ws_events, ws_rollups, ws_users, ws_set_admin_users,
                ws_set_temperature, ws_edit_room, ws_get_permissions, ws_set_permissions, ws_day, ws_skip):
        websocket_api.async_register_command(hass, cmd)
