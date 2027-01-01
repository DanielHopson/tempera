"""Tempera: area-based heating management for Home Assistant.

Home Assistant imports are deferred into the functions below so the pure engine in `engine/` can be
imported and unit tested without Home Assistant installed.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from .const import DOMAIN

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant, ServiceCall

PLATFORMS = ["sensor", "binary_sensor", "climate", "button", "select", "datetime", "switch"]


async def async_setup_entry(hass: "HomeAssistant", entry: "ConfigEntry") -> bool:
    """Load storage and start the coordinator. New installs are in Observe mode and write nothing."""
    from .coordinator import TemperaCoordinator
    from .registry import floor_layout, register_hub, remove_stale, trv_extras
    from .repairs_sync import sync_problems
    from .storage import TemperaStorage

    storage = TemperaStorage(hass)
    await storage.async_load()
    coord = TemperaCoordinator(hass, storage)
    coord.floor_source = lambda: floor_layout(hass)
    coord.trv_extras = lambda climate_id: trv_extras(hass, climate_id)
    coord.report_problems = lambda problems: sync_problems(hass, problems)
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coord
    remove_stale(hass, entry.entry_id, coord)
    coord.hub_device_id = register_hub(hass, entry.entry_id)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    await coord.async_start()
    _register_services(hass, entry)
    if not hass.data.get(f"{DOMAIN}_ws"):
        from . import ws

        ws.async_register(hass)
        hass.data[f"{DOMAIN}_ws"] = True
    from . import panel

    await panel.async_register(hass)
    return True


async def async_unload_entry(hass: "HomeAssistant", entry: "ConfigEntry") -> bool:
    ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    coord = hass.data.get(DOMAIN, {}).pop(entry.entry_id, None)
    if coord is not None:
        await coord.async_stop()
    if ok and not hass.data.get(DOMAIN):
        hass.services.async_remove(DOMAIN, "set_house_mode")
        hass.services.async_remove(DOMAIN, "pause_heating")
        hass.services.async_remove(DOMAIN, "resume_heating")
        hass.services.async_remove(DOMAIN, "correct_boiler_run")
        hass.services.async_remove(DOMAIN, "discover")
        hass.services.async_remove(DOMAIN, "import_config")
        hass.services.async_remove(DOMAIN, "get_config")
        hass.services.async_remove(DOMAIN, "update_config")
        from .repairs_sync import sync_problems

        sync_problems(hass, [])
        from . import panel

        panel.async_unregister(hass)
    return ok


def _register_services(hass: "HomeAssistant", entry: "ConfigEntry") -> None:
    import json
    from pathlib import Path

    import voluptuous as vol
    from homeassistant.core import SupportsResponse
    from homeassistant.exceptions import HomeAssistantError
    from homeassistant.helpers import config_validation as cv
    from homeassistant.helpers.service import async_register_admin_service

    from . import api

    async def _discover(call: "ServiceCall") -> None:
        await api.discover(hass, api.get_coordinator(hass), entry.entry_id, call.data.get("include_unsuggested", False))

    async def _import(call: "ServiceCall") -> None:
        raw = call.data.get("config")
        path = call.data.get("path")
        if raw is None and path:
            # HA's allow list does not cover the config folder itself, so accept files inside it too.
            inside = Path(hass.config.config_dir).resolve() in Path(path).resolve().parents
            if not (inside or hass.config.is_allowed_path(path)):
                raise HomeAssistantError(f"Tempera: {path} is not in an allowed folder (put it in your config folder)")
            try:
                raw = json.loads(await hass.async_add_executor_job(lambda: open(path, encoding="utf-8").read()))
            except Exception as err:
                raise HomeAssistantError(f"Tempera: could not read {path}: {err}") from err
        if raw is None:
            raise HomeAssistantError("Tempera: give either config or path")
        if not call.data.get("allow_active", False):
            # Safe by default: force Observe unless the caller says otherwise.
            raw = json.loads(json.dumps(raw))
            raw.setdefault("hub", {})["mode"] = "observe"
            for r in raw.get("rooms", []):
                r["mode"] = "observe"
        try:
            await api.save_config(hass, api.get_coordinator(hass), entry.entry_id, raw,
                                  who="import_config", confirm_active=call.data.get("allow_active", False))
        except (ValueError, PermissionError) as err:
            raise HomeAssistantError(str(err)) from err

    # Admin only: these change the whole configuration, which the card permissions must not be able to bypass.
    async def _get(call: "ServiceCall") -> dict:
        return api.read_config(api.get_coordinator(hass))

    async def _update(call: "ServiceCall") -> dict:
        try:
            return await api.update_config(
                hass, api.get_coordinator(hass), entry.entry_id,
                changes=call.data.get("changes"), permissions=call.data.get("permissions"),
                create_rooms=call.data["create_rooms"], allow_active=call.data["allow_active"],
                rev=call.data.get("rev"), dry_run=call.data["dry_run"])
        except (ValueError, PermissionError) as err:
            raise HomeAssistantError(f"Tempera: {err}") from err

    async def _house(call: "ServiceCall") -> None:
        from datetime import timedelta

        from homeassistant.util import dt as dt_util

        until = call.data.get("until")
        if until is not None and until.tzinfo is None:
            until = until.replace(tzinfo=dt_util.get_default_time_zone())
        if until is None and call.data.get("days"):
            until = dt_util.now() + timedelta(days=call.data["days"])
        try:
            await api.get_coordinator(hass).async_house_mode(call.data["mode"], until, who="an action")
        except ValueError as err:
            raise HomeAssistantError(f"Tempera: {err}") from err

    async def _pause(call: "ServiceCall") -> None:
        minutes = call.data.get("minutes", 0) + 60 * call.data.get("hours", 0) + 1440 * call.data.get("days", 0)
        try:
            await api.get_coordinator(hass).async_pause(minutes, who="an action")
        except ValueError as err:
            raise HomeAssistantError(f"Tempera: {err}") from err

    async def _resume(call: "ServiceCall") -> None:
        await api.get_coordinator(hass).async_resume_heating(who="an action")

    amount = vol.All(vol.Coerce(float), vol.Range(min=0))
    async_register_admin_service(
        hass, DOMAIN, "pause_heating", _pause,
        schema=vol.Schema({vol.Optional("minutes"): amount, vol.Optional("hours"): amount, vol.Optional("days"): amount}))
    async_register_admin_service(hass, DOMAIN, "resume_heating", _resume, schema=vol.Schema({}))

    async def _correct(call: "ServiceCall") -> None:
        try:
            await api.get_coordinator(hass).async_correct_boiler_run(
                call.data["date"], call.data["actual_minutes"], call.data["would_minutes"])
        except ValueError as err:
            raise HomeAssistantError(f"Tempera: {err}") from err

    minutes = vol.All(vol.Coerce(float), vol.Range(min=-1440, max=1440))
    async_register_admin_service(hass, DOMAIN, "correct_boiler_run", _correct, schema=vol.Schema({
        vol.Required("date"): cv.date,
        vol.Optional("actual_minutes", default=0.0): minutes,
        vol.Optional("would_minutes", default=0.0): minutes,
    }))
    async_register_admin_service(
        hass, DOMAIN, "set_house_mode", _house,
        schema=vol.Schema({vol.Required("mode"): cv.string, vol.Optional("until"): cv.datetime,
                           vol.Optional("days"): vol.All(vol.Coerce(float), vol.Range(min=0, min_included=False))}))
    async_register_admin_service(hass, DOMAIN, "get_config", _get, supports_response=SupportsResponse.ONLY)
    async_register_admin_service(
        hass, DOMAIN, "update_config", _update, supports_response=SupportsResponse.OPTIONAL,
        schema=vol.Schema({
            vol.Optional("changes"): dict, vol.Optional("permissions"): dict, vol.Optional("rev"): int,
            vol.Optional("create_rooms", default=False): bool, vol.Optional("allow_active", default=False): bool,
            vol.Optional("dry_run", default=False): bool,
        }))
    async_register_admin_service(hass, DOMAIN, "discover", _discover,
                                 schema=vol.Schema({vol.Optional("include_unsuggested", default=False): bool}))
    async_register_admin_service(hass, DOMAIN, "import_config", _import,
                                 schema=vol.Schema({vol.Optional("config"): dict, vol.Optional("path"): str,
                                                    vol.Optional("allow_active", default=False): bool}))
