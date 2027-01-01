"""Persistence for config, the raw event log and rollups, using Home Assistant's Store."""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .const import (
    STORAGE_KEY_ALIVE,
    DEFAULT_EVENT_RETENTION_DAYS,
    DEFAULT_IGNORE_PLATFORMS,
    STORAGE_KEY_CONFIG,
    STORAGE_KEY_EVENTS,
    STORAGE_KEY_HISTORY,
    STORAGE_KEY_LEARNING,
    STORAGE_KEY_ROLLUPS,
    STORAGE_VERSION,
)
from .engine.events import EventLog
from .engine.history import History
from .engine.models import Mode
from .engine.rollups import Rollups

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant


def default_config() -> dict[str, Any]:
    """Fresh installs start in Observe mode and write nothing to the house."""
    return {
        "hub_mode": Mode.OBSERVE.value,
        "ignore_platforms": list(DEFAULT_IGNORE_PLATFORMS),
        "event_retention_days": DEFAULT_EVENT_RETENTION_DAYS,
        "rooms": {},
    }


class TemperaStorage:
    def __init__(self, hass: "HomeAssistant") -> None:
        from homeassistant.helpers.storage import Store

        self._config_store = Store(hass, STORAGE_VERSION, STORAGE_KEY_CONFIG)
        self._events_store = Store(hass, STORAGE_VERSION, STORAGE_KEY_EVENTS)
        self._rollups_store = Store(hass, STORAGE_VERSION, STORAGE_KEY_ROLLUPS)
        self.config: dict[str, Any] = default_config()
        self.events = EventLog(DEFAULT_EVENT_RETENTION_DAYS)
        self.rollups = Rollups()
        self._history_store = Store(hass, STORAGE_VERSION, STORAGE_KEY_HISTORY)
        self.history = History()
        self._learning_store = Store(hass, STORAGE_VERSION, STORAGE_KEY_LEARNING)
        self.learning: dict[str, Any] = {}
        # when Tempera was last running with the boiler on, kept apart so it is cheap to write often
        self._alive_store = Store(hass, STORAGE_VERSION, STORAGE_KEY_ALIVE)
        self.alive: dict[str, Any] = {}

    async def async_load(self) -> None:
        stored = await self._config_store.async_load()
        if stored:
            self.config = {**default_config(), **stored}
        raw_events = await self._events_store.async_load()
        if raw_events:
            self.events = EventLog.from_dict(raw_events)
        self.events.retention_days = self.config["event_retention_days"]
        raw_rollups = await self._rollups_store.async_load()
        if raw_rollups:
            self.rollups = Rollups.from_dict(raw_rollups)
        self.learning = await self._learning_store.async_load() or {}
        self.alive = await self._alive_store.async_load() or {}
        raw_history = await self._history_store.async_load()
        if raw_history:
            self.history = History.from_dict(raw_history)

    async def async_save_config(self) -> None:
        await self._config_store.async_save(self.config)

    async def async_save_events(self) -> None:
        await self._events_store.async_save(self.events.to_dict())

    async def async_save_rollups(self) -> None:
        await self._rollups_store.async_save(self.rollups.to_dict())

    async def async_save_learning(self) -> None:
        await self._learning_store.async_save(self.learning)

    async def async_save_history(self) -> None:
        await self._history_store.async_save(self.history.to_dict())

    async def async_save_alive(self, data: dict[str, Any]) -> None:
        self.alive = data
        await self._alive_store.async_save(data)
