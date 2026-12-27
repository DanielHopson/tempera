"""The only place that calls Home Assistant services. Every write reaches it via WriteGuard."""
from __future__ import annotations

from datetime import date
from typing import TYPE_CHECKING, Any, Awaitable, Callable

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant


def make_do_call(hass: "HomeAssistant") -> Callable[[str, str, dict[str, Any]], Awaitable[None]]:
    async def do_call(domain: str, service: str, data: dict[str, Any]) -> None:
        await hass.services.async_call(domain, service, data, blocking=False)

    return do_call


def make_check_workday(hass: "HomeAssistant") -> Callable[[str, date], Awaitable[bool]]:
    """Read-only: ask the Workday integration whether a date is a working day."""

    async def check(entity_id: str, day: date) -> bool:
        response = await hass.services.async_call(
            "workday", "check_date", {"entity_id": entity_id, "check_date": day.isoformat()},
            blocking=True, return_response=True,
        )
        return bool(response[entity_id]["workday"])

    return check
