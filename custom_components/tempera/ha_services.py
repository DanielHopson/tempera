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


def make_get_forecast(hass: "HomeAssistant") -> Callable[[str], Awaitable[list[dict[str, Any]]]]:
    """Read-only: a weather entity's hourly forecast."""

    async def forecast(entity_id: str) -> list[dict[str, Any]]:
        response = await hass.services.async_call(
            "weather", "get_forecasts", {"entity_id": entity_id, "type": "hourly"},
            blocking=True, return_response=True,
        )
        return list(response[entity_id]["forecast"])

    return forecast


def make_get_history(hass: "HomeAssistant"):
    """Read-only: past states from the recorder, as {entity: [(time, state, attributes), ...]}."""

    async def get_history(entity_ids: list[str], start, end) -> dict[str, list[tuple]]:
        from homeassistant.components.recorder import get_instance, history
        from homeassistant.util import dt as dt_util

        states = await get_instance(hass).async_add_executor_job(
            lambda: history.get_significant_states(
                hass, start, end, entity_ids, significant_changes_only=False,
                include_start_time_state=True, minimal_response=False, no_attributes=False,
            ))
        return {entity: [(dt_util.as_local(s.last_updated), s.state, dict(s.attributes)) for s in rows]
                for entity, rows in states.items()}

    return get_history
