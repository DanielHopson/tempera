"""Logic shared by the services and the websocket API. Home Assistant imports are deferred."""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .const import DEFAULT_IGNORE_PLATFORMS, DOMAIN
from .engine.config_io import activates_new, config_from_dict, config_to_dict
from .engine.models import Event, EventKind
from .engine.patch import apply_patch
from .engine.permissions import validate_permissions

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant


def has_admin_access(is_admin: bool, user_id: str | None, allowed_ids: list[str] | tuple[str, ...]) -> bool:
    """HA admins always; other users only if an admin has listed them."""
    return bool(is_admin or (user_id is not None and user_id in allowed_ids))


def get_coordinator(hass: "HomeAssistant"):
    return next(iter(hass.data.get(DOMAIN, {}).values()), None)


def _reload_later(hass: "HomeAssistant", entry_id: str) -> None:
    hass.async_create_task(hass.config_entries.async_reload(entry_id))


async def discover(hass: "HomeAssistant", coord, entry_id: str, include_unsuggested: bool = False) -> dict[str, Any]:
    from .registry import rooms_from_discovery

    ignore = set(DEFAULT_IGNORE_PLATFORMS) | set(coord.config.hub.ignore_platforms)
    rooms, warnings = rooms_from_discovery(hass, ignore, include_unsuggested)
    stored = coord.storage.config.setdefault("tempera_config", {})
    existing = {r["id"] for r in stored.get("rooms", [])}
    added = [r for r in rooms if r["id"] not in existing]
    stored["rooms"] = stored.get("rooms", []) + added
    now = coord._now()
    coord._log(Event(now, EventKind.DECISION, f"Discovery added {len(added)} room(s): {', '.join(r['name'] for r in added) or 'none'}", None, "discover", {}))
    for w in warnings:
        coord._log(Event(now, EventKind.ERROR, f"Discovery: {w}", None, "discover", {}))
    await coord.storage.async_save_config()
    await coord.storage.async_save_events()
    _reload_later(hass, entry_id)
    return {"added": [r["name"] for r in added], "warnings": warnings}


async def save_config(
    hass: "HomeAssistant", coord, entry_id: str, raw: dict[str, Any], *, who: str, confirm_active: bool,
    wait: bool = False,
) -> None:
    """Validate and store a whole config. Raises ValueError with a message the UI can show."""
    try:
        parsed = config_from_dict(raw)
    except Exception as err:
        raise ValueError(f"Config rejected: {err}") from err
    if activates_new(coord.config, parsed) and not confirm_active:
        raise PermissionError("confirm_required")
    coord.storage.config["tempera_config"] = config_to_dict(parsed)
    coord.storage.config["rev"] = coord.storage.config.get("rev", 0) + 1
    coord._log(Event(coord._now(), EventKind.DECISION,
                     f"Config saved by {who}: {len(parsed.rooms)} room(s), hub {parsed.hub.mode}", None, "config", {}))
    await coord.storage.async_save_config()
    await coord.storage.async_save_events()
    if wait:  # so a caller making one change after another finds it applied
        await hass.config_entries.async_reload(entry_id)
    else:
        _reload_later(hass, entry_id)


def read_config(coord) -> dict[str, Any]:
    return {"rev": coord.storage.config.get("rev", 0), "config": config_to_dict(coord.config),
            "permissions": coord.permissions()}


async def update_config(
    hass: "HomeAssistant", coord, entry_id: str, *, changes: dict[str, Any] | None, permissions: dict[str, Any] | None,
    create_rooms: bool, allow_active: bool, rev: int | None, dry_run: bool,
) -> dict[str, Any]:
    """Change only what is given. Modes stay as they are unless the change says otherwise."""
    if rev is not None and rev != coord.storage.config.get("rev", 0):
        raise ValueError("the config has changed since that rev; read it again")
    if not changes and permissions is None:
        raise ValueError("give changes and/or permissions")
    new = apply_patch(config_to_dict(coord.config), changes, create_rooms=create_rooms) if changes else None
    perms = None if permissions is None else validate_permissions(permissions)
    if new is not None and not allow_active and activates_new(coord.config, config_from_dict(new)):
        raise PermissionError("this would let Tempera control your heating; set allow_active to confirm")
    if dry_run:
        return {"applied": False, "config": new or config_to_dict(coord.config),
                "permissions": perms if perms is not None else coord.permissions()}
    if perms is not None:
        coord.storage.config["permissions"] = perms
        if new is None:
            await coord.storage.async_save_config()
    if new is not None:
        await save_config(hass, coord, entry_id, new, who="update_config", confirm_active=allow_active, wait=True)
    return {"applied": True, "rev": coord.storage.config.get("rev", 0)}
