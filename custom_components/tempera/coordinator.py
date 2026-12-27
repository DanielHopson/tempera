"""Reads Home Assistant state, runs the engines, records results, and (only when Active) acts.

Observe is the default: nothing here writes to the house unless the hub AND the room are Active, and
even then only through WriteGuard.
"""
from __future__ import annotations

import logging
from dataclasses import replace
from datetime import date, timedelta
from typing import TYPE_CHECKING, Any, Callable

from .const import DOMAIN
from .engine.actual import ActualBoilerTracker
from .engine.antibounce import AntiBounceConfig, analyse
from .engine.boiler import BoilerState, DemandSource, EXTERNAL_START, counted_sources, heartbeat_expired, tick
from .engine.config_io import FullConfig, RoomBinding, config_from_dict, config_to_dict, ranges_to_dict
from .engine.driver import TrvDriverState, TrvLive, apply_calls, plan_trv
from .engine.events import EventLog
from .engine.guard import WriteGuard
from .engine.health import HealthConfig, HealthState, RoomReading, TrvReading, check_house
from .engine.models import Event, EventKind, Mode
from .engine.permissions import MAX_OVERRIDE_MINUTES, allowed, check_temp, default_permissions, edit_room
from .engine.rollups import Rollups, estimate_litres
from .engine.room import (
    Context,
    Decision,
    RoomInputs,
    RoomState,
    day_steps,
    decide_house,
    resolve_temp,
    start_boost,
    start_override,
)
from .engine.slope import SlopeTracker
from .engine.watchdog import RoomWatch, WatchdogConfig, check_boiler, check_room
from .ha_services import make_check_workday, make_do_call

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from .storage import TemperaStorage

_LOGGER = logging.getLogger(__name__)
REFRESH_SECONDS = 60
SAVE_EVERY = timedelta(minutes=2)
UNAVAILABLE = ("unknown", "unavailable", None)


class TemperaCoordinator:
    def __init__(self, hass: "HomeAssistant", storage: "TemperaStorage") -> None:
        self.hass = hass
        self.storage = storage
        self.config: FullConfig = config_from_dict(storage.config.get("tempera_config", {}), force_observe=False)
        self.events: EventLog = storage.events
        self.rollups: Rollups = storage.rollups
        runtime = storage.config.get("runtime", {})
        self.room_states: dict[str, RoomState] = {
            rid: RoomState.from_dict(raw) for rid, raw in runtime.get("rooms", {}).items()
        }
        self.boiler_state = BoilerState.from_dict(runtime.get("boiler", {}))
        self.watch: dict[str, RoomWatch] = {rid: RoomWatch.from_dict(raw) for rid, raw in runtime.get("watch", {}).items()}
        self.watchdog_cfg = WatchdogConfig()
        self.health = HealthState.from_dict(runtime.get("health", {}))
        self.health_cfg = HealthConfig()
        self._boiler_stall = bool(runtime.get("boiler_stall", False))
        # Rooms whose valves are keeping a path open for the boiler; kept open until it is off.
        self._path = set(self.boiler_state.on_sources) - {EXTERNAL_START}
        self._holding: set[str] = set()
        self._bh_cache: dict[date, bool] = {}
        self._check_workday = make_check_workday(hass)
        self.decisions: dict[str, Decision] = {}
        self.boiler_would_fire = False
        self.actual_boiler_on: bool | None = None
        self.last_refresh = None
        self.last_suggestion: str | None = None
        self._slopes: dict[str, SlopeTracker] = {}
        self._trv_state: dict[tuple[str, str], TrvDriverState] = {}
        self._would_signature: dict[str, str] = {}
        self._actual = ActualBoilerTracker(short_run_min=self.config.boiler.short_run_min)
        self._listeners: list[Callable[[], None]] = []
        self._unsub: list[Callable[[], None]] = []
        self._last_save = None
        self._dirty = False
        self.guard = WriteGuard(
            make_do_call(hass),
            self.events,
            lambda: Mode(self.config.hub.mode),
            lambda rid: Mode(self.config.rooms[rid][1].mode) if rid in self.config.rooms else Mode.OBSERVE,
            lambda: self._now(),
        )

    # ------------------------------------------------------------ lifecycle

    def _now(self):
        from homeassistant.util import dt as dt_util

        return dt_util.now()

    async def async_start(self) -> None:
        from homeassistant.helpers.event import async_track_state_change_event, async_track_time_interval

        async def _tick(now) -> None:
            await self.async_refresh()

        self._unsub.append(async_track_time_interval(self.hass, _tick, timedelta(seconds=REFRESH_SECONDS)))
        watched = self._watched_entities()
        if watched:
            async def _changed(event) -> None:
                await self.async_refresh()

            self._unsub.append(async_track_state_change_event(self.hass, list(watched), _changed))
        self._log(Event(self._now(), EventKind.DECISION,
                        f"Tempera started in {self.config.hub.mode} mode with {len(self.config.rooms)} room(s)", None, "start", {}))
        await self.async_refresh()

    async def async_stop(self) -> None:
        for u in self._unsub:
            u()
        self._unsub.clear()
        await self._save(force=True)

    def async_add_listener(self, cb: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(cb)
        return lambda: self._listeners.remove(cb)

    def _watched_entities(self) -> set[str]:
        h = self.config.hub
        ids = {e for e in (h.outdoor_entity, h.workday_entity, h.long_absence_entity, h.anyone_home_entity, h.holiday_entity, self.config.boiler.switch_entity) if e}
        for cfg, b in self.config.rooms.values():
            ids.update(b.temp_entities)
            ids.update(b.window_entities)
            ids.update(t.climate_id for t in b.trvs)
            ids.update(t.opening_number for t in b.trvs if t.opening_number)  # valve confirmed: react at once
            if b.legacy_demand_entity:
                ids.add(b.legacy_demand_entity)
            if cfg.presence:
                ids.update(cfg.presence.sources)
        return ids

    # ------------------------------------------------------------ state helpers

    def _state(self, entity_id: str | None):
        return self.hass.states.get(entity_id) if entity_id else None

    def _num(self, entity_id: str | None) -> float | None:
        st = self._state(entity_id)
        if st is None or st.state in UNAVAILABLE:
            return None
        try:
            return float(st.state)
        except ValueError:
            return None

    async def _bank_holiday(self, day: date) -> bool:
        """True when `day` is a weekday the Workday sensor does not count as a working day."""
        entity = self.config.hub.workday_entity
        if not entity or day.weekday() >= 5:
            return False
        if day not in self._bh_cache:
            try:
                working = await self._check_workday(entity, day)
            except Exception as err:  # not cached, so it is tried again on the next refresh
                self._log_once("workday", Event(self._now(), EventKind.ERROR, f"Could not check {day} with {entity}: {err}", None, "workday", {}))
                return False
            self._bh_cache = {d: v for d, v in self._bh_cache.items() if d >= day - timedelta(days=1)}
            self._bh_cache[day] = not working
        return self._bh_cache[day]

    def _present(self, entity_id: str) -> bool:
        """On, home, or a number above zero (for example "hours home today")."""
        return self._is_on(entity_id, False) or (self._num(entity_id) or 0) > 0

    def _is_on(self, entity_id: str | None, default: bool) -> bool:
        st = self._state(entity_id)
        if st is None or st.state in UNAVAILABLE:
            return default
        return st.state in ("on", "home")

    def _age_min(self, st, now) -> float | None:
        if st is None:
            return None
        ts = getattr(st, "last_reported", None) or st.last_updated
        return (now - ts).total_seconds() / 60.0

    def _room_temperature(self, b: RoomBinding, now) -> tuple[float | None, float | None, float | None]:
        """(temperature, sensor age in minutes, fallback temperature from the TRVs)."""
        trv_temps, trv_ages = [], []
        for t in b.trvs:
            st = self._state(t.climate_id)
            if st is not None and st.state not in UNAVAILABLE:
                cur = st.attributes.get("current_temperature")
                if isinstance(cur, (int, float)):
                    trv_temps.append(float(cur))
                    trv_ages.append(self._age_min(st, now))
        trv_avg = sum(trv_temps) / len(trv_temps) if trv_temps else None
        if b.temp_kind == "thermometer" and b.temp_entities:
            st = self._state(b.temp_entities[0])
            return self._num(b.temp_entities[0]), self._age_min(st, now), trv_avg
        if b.temp_kind == "trv" or (b.temp_kind == "needs_sensor" and trv_avg is not None):
            ages = [a for a in trv_ages if a is not None]
            return trv_avg, (min(ages) if ages else None), None
        return None, None, trv_avg

    # ------------------------------------------------------------ the refresh

    async def async_refresh(self) -> None:
        now = self._now()
        cfg = self.config
        hub = cfg.hub
        outdoor = self._num(hub.outdoor_entity)
        if outdoor is None:
            self._log_once("outdoor", Event(now, EventKind.ERROR, "No outdoor temperature: decisions paused", None, "no_outdoor", {}))
            self._notify()
            return

        workday = self._is_on(hub.workday_entity, True)
        long_absence = self._is_on(hub.long_absence_entity, False)
        if self._is_on(hub.holiday_entity, False):
            context = Context.HOLIDAY
        elif hub.anyone_home_entity and not self._is_on(hub.anyone_home_entity, True):
            context = Context.AWAY
        else:
            context = Context.HOME

        bh_today = not workday and now.weekday() < 5
        bh_tomorrow = await self._bank_holiday(now.date() + timedelta(days=1))

        rooms: dict[str, tuple[Any, RoomInputs, RoomState]] = {}
        for rid, (rcfg, b) in cfg.rooms.items():
            cur, age, fallback = self._room_temperature(b, now)
            tracker = self._slopes.setdefault(rid, SlopeTracker())
            tracker.add(now, cur)
            presence = {}
            if rcfg.presence:
                presence = {s: self._present(s) for s in rcfg.presence.sources}
            inp = RoomInputs(
                current_temp=cur,
                outdoor_temp=outdoor,
                context=context,
                presence=presence,
                workday=workday,
                bank_holiday_today=bh_today,
                bank_holiday_tomorrow=bh_tomorrow,
                long_absence=long_absence,
                slope_per_hour=tracker.slope_per_hour(),
                sensor_age_min=age,
                fallback_temp=fallback,
                window_open=any(self._is_on(w, False) for w in b.window_entities),
            )
            rooms[rid] = (rcfg, inp, self.room_states.get(rid, RoomState()))

        self.decisions = decide_house(rooms, cfg.params, now) if rooms else {}
        new_events: list[Event] = []
        actual_valves: dict[str, float | None] = {}
        for rid, d in list(self.decisions.items()):
            rcfg, b = cfg.rooms[rid]
            actual = self._actual_valve(b)
            actual_valves[rid] = actual
            cur_temp = rooms[rid][1].current_temp
            self.rollups.record_room_sample(now, rid, cur_temp, d.setpoint)
            if self.guard.allowed(rid):
                # Only a room Tempera really drives can be judged: in Observe the house follows something else.
                res_w = check_room(self.watchdog_cfg, self.watch.get(rid, RoomWatch()), now, rid, rcfg.name,
                                   d.demand, cur_temp,
                                   rcfg.call_open_pct if rid in self._holding else d.valve_pct,
                                   # while opening, judge the TRVs that must be open; while shut, any one open
                                   self._confirmed_valve(b, rcfg.min_open_trvs) if d.valve_pct > 0 else actual)
                self.watch[rid] = res_w.state
                new_events.extend(res_w.events)
                if res_w.note:
                    d = replace(d, numbers={**d.numbers, "safety": res_w.note})
                if res_w.force_open:
                    d = replace(d, valve_pct=max(d.valve_pct, rcfg.call_open_pct))
                self.decisions[rid] = d
            else:
                self.watch.pop(rid, None)
            self.room_states[rid] = d.state
            new_events.extend(d.events)

        # Boiler
        hub_active = hub.mode == "active"
        sources: list[DemandSource] = []
        for rid, d in self.decisions.items():
            b = cfg.rooms[rid][1]
            if hub_active and b.mode != "active":
                if b.legacy_demand_entity:
                    st = self._state(b.legacy_demand_entity)
                    on = bool(st and (st.attributes.get("hvac_action") == "heating" if st.entity_id.startswith("climate.") else st.state == "on"))
                    sources.append(DemandSource(rid, on, None))
                continue
            # A room we drive counts only once a TRV reports its valve open; an unreadable valve is not
            # confirmed. In Observe (or with no opening entity to read) the commanded value stands in.
            valve = d.valve_pct
            if self.guard.allowed(rid) and any(t.opening_number for t in b.trvs):
                confirmed = self._confirmed_valve(b, cfg.rooms[rid][0].min_open_trvs)
                valve = confirmed if confirmed is not None else 0.0
            sources.append(DemandSource(rid, d.demand, valve if b.trvs else None, d.valve_pct))
        real_on = self._state(cfg.boiler.switch_entity)
        real_is_on = real_on is not None and real_on.state == "on"
        self.actual_boiler_on = real_is_on if real_on is not None and real_on.state not in UNAVAILABLE else None
        if self.actual_boiler_on is not None:
            new_events.extend(self._actual.observe(now, self.actual_boiler_on))

        res = tick(cfg.boiler, self.boiler_state, now, sources, actual_on=self.actual_boiler_on if hub_active else None)
        self.boiler_state = res.state
        self.boiler_would_fire = res.state.on
        new_events.extend(res.events)
        new_events.extend(self._hold_valves(now, sources, hub_active))
        calling_watch = {rid: w for rid, w in self.watch.items() if self.decisions.get(rid) and self.decisions[rid].demand}
        self._boiler_stall, boiler_event = check_boiler(
            self.watchdog_cfg, now, self.boiler_state.on_since if self.boiler_state.on else None,
            calling_watch, self._boiler_stall)
        if boiler_event:
            new_events.append(boiler_event)
        new_events.extend(self._check_health(now, rooms))
        for e in new_events:
            self._log(e)

        if res.command:
            await self._boiler_command(res.command, res.keep_alive, now)
        elif hub_active and heartbeat_expired(cfg.boiler, self.boiler_state, now):
            await self._boiler_command("off", False, now)

        await self._drive_trvs(now)
        self._suggest(now)
        self.last_refresh = now
        self._dirty = True
        await self._save()
        self._notify()

    def _check_health(self, now, rooms) -> list[Event]:
        """Fault checks on what the house reports. Runs in every mode and only reads."""
        readings = {}
        for rid, d in self.decisions.items():
            rcfg, b = self.config.rooms[rid]
            trvs = []
            for t in b.trvs:
                st = self._state(t.climate_id)
                ok = st is not None and st.state not in UNAVAILABLE
                target = st.attributes.get("temperature") if ok else None
                trvs.append(TrvReading(t.climate_id, ok, self._num(t.opening_number),
                                       target if isinstance(target, (int, float)) else None))
            readings[rid] = RoomReading(rcfg.name, rooms[rid][1].current_temp, d.setpoint, tuple(trvs))
        self.health, events = check_house(self.health_cfg, self.health, now, readings, self.actual_boiler_on)
        return events

    def problems(self) -> list[str]:
        """Everything wrong right now, from the fault checks and the control watchdog."""
        out = self.health.problems()
        for rid, d in self.decisions.items():
            if d.numbers.get("safety"):
                out.append(f"{self.config.rooms[rid][0].name}: {d.numbers['safety']}")
        return out

    def _hold_valves(self, now, sources: list[DemandSource], hub_active: bool) -> list[Event]:
        """While the boiler is running with no room left to take the heat (minimum run time, or the
        switch not yet off), keep the last rooms' valves open."""
        cfg = self.config
        counted = set(counted_sources(cfg.boiler, sources))
        running = self.boiler_state.on or (hub_active and self.actual_boiler_on is True)
        if not running:
            self._path = set()
        elif counted:
            self._path = counted
        holding = set() if counted else {r for r in self._path if r in self.decisions and cfg.rooms[r][1].trvs}
        for rid in holding:
            d = self.decisions[rid]
            self.decisions[rid] = replace(d, valve_pct=max(d.valve_pct, cfg.rooms[rid][0].call_open_pct),
                                          numbers={**d.numbers, "holding": True})
        events = []
        if holding - self._holding:
            names = ", ".join(sorted(cfg.rooms[r][0].name for r in holding))
            events.append(Event(now, EventKind.DECISION, f"Holding valves open until the boiler is off: {names}",
                                None, "hold_open", {"rooms": sorted(holding)}))
        self._holding = holding
        return events

    def _confirmed_valve(self, b: RoomBinding, needed: int) -> float | None:
        """The opening that at least `needed` TRVs report (0: all of them). Unreadable counts as shut."""
        numbers = [t.opening_number for t in b.trvs if t.opening_number]
        if not numbers:
            return None
        vals = sorted((self._num(n) or 0.0 for n in numbers), reverse=True)
        return vals[min(needed or len(vals), len(vals)) - 1]

    def _actual_valve(self, b: RoomBinding) -> float | None:
        """Highest reported opening across the room's TRVs, or None if none can be read."""
        numbers = [t.opening_number for t in b.trvs if t.opening_number]
        if not numbers:
            return None
        vals = [self._num(n) for n in numbers]
        read = [v for v in vals if v is not None]
        return max(read) if read else None

    # ------------------------------------------------------------ acting (always through the guard)

    async def _boiler_command(self, command: str, keep_alive: bool, now) -> None:
        sw = self.config.boiler.switch_entity
        if not sw:
            return  # no boiler switch configured yet: the engine runs in shadow only
        service = "turn_on" if command == "on" else "turn_off"
        sent = await self.guard.call("switch", service, {"entity_id": sw}, reason="boiler " + command)
        if not sent and not keep_alive:
            self._log_would("boiler", f"Observe: boiler would be switched {command}")

    async def _drive_trvs(self, now) -> None:
        for rid, d in self.decisions.items():
            rcfg, b = self.config.rooms[rid]
            all_calls = []
            for trv in b.trvs:
                st = self._state(trv.climate_id)
                live = TrvLive(
                    hvac_mode=st.state if st else None,
                    target=(st.attributes.get("temperature") if st else None),
                    opening=self._num(trv.opening_number),
                    closing=self._num(trv.closing_number),
                )
                key = (rid, trv.climate_id)
                calls, new_state = plan_trv(d, trv, live, self._trv_state.get(key, TrvDriverState()), now, self.config.driver)
                self._trv_state[key] = new_state
                all_calls.extend(calls)
            if not all_calls:
                continue
            if self.guard.allowed(rid):
                await apply_calls(self.guard, all_calls, rid)
            else:
                sig = "; ".join(f"{c.data.get('entity_id')}:{c.service}:{c.data.get('temperature', c.data.get('value', c.data.get('hvac_mode')))}" for c in all_calls)
                if self._would_signature.get(rid) != sig:
                    self._would_signature[rid] = sig
                    self._log_would(rid, f"Observe: {rcfg.name} would change TRVs → {d.mode.value} {d.setpoint:g}°C, valve {d.valve_pct:.0f}%", {"calls": sig})

    # ------------------------------------------------------------ logging, persistence

    def _log(self, e: Event) -> None:
        self.events.append(e)
        self.rollups.record(e)
        self._dirty = True

    def _log_once(self, key: str, e: Event) -> None:
        if self._would_signature.get("once:" + key) != e.message:
            self._would_signature["once:" + key] = e.message
            self._log(e)

    def _log_would(self, room: str | None, message: str, data: dict | None = None) -> None:
        self._log(Event(self._now(), EventKind.WOULD_CALL, message, None if room == "boiler" else room, "observe", data or {}))

    def _suggest(self, now) -> None:
        tol = {rid: rcfg.tolerance_upper for rid, (rcfg, _b) in self.config.rooms.items()}
        adj = analyse(self.events.query(since=now - timedelta(hours=3)), now, AntiBounceConfig(), self.config.boiler, tol)
        if adj and adj.message != self.last_suggestion:
            self.last_suggestion = adj.message
            self._log(Event(now, EventKind.DECISION, f"Anti-bounce suggests: {adj.message}", None if adj.target == "boiler" else adj.target, "antibounce", {}))

    async def _save(self, force: bool = False) -> None:
        now = self._now()
        if not force and (not self._dirty or (self._last_save and now - self._last_save < SAVE_EVERY)):
            return
        self.events.prune(now)
        self.storage.config["runtime"] = {
            "rooms": {rid: s.to_dict() for rid, s in self.room_states.items()},
            "boiler": self.boiler_state.to_dict(),
            "watch": {rid: w.to_dict() for rid, w in self.watch.items()},
            "health": self.health.to_dict(),
            "boiler_stall": self._boiler_stall,
        }
        await self.storage.async_save_config()
        await self.storage.async_save_events()
        await self.storage.async_save_rollups()
        self._last_save, self._dirty = now, False

    def _notify(self) -> None:
        for cb in list(self._listeners):
            cb()

    # ------------------------------------------------------------ read model for entities

    def today(self):
        return self.rollups.days.get(self._now().date())

    def litres_today(self) -> float | None:
        day, lph = self.today(), self.config.hub.oil_litres_per_hour
        if day is None or lph is None:
            return None
        return round(estimate_litres(day.boiler_run_minutes, lph), 2)

    # ------------------------------------------------------------ panel read model and actions

    async def async_boost(self, room_id: str, cancel: bool = False) -> None:
        if room_id not in self.config.rooms:
            raise KeyError(room_id)
        st = self.room_states.get(room_id, RoomState())
        now = self._now()
        if cancel:
            self.room_states[room_id] = RoomState(**{**st.__dict__, "boost_until": None})
            msg = f"{self.config.rooms[room_id][0].name}: boost cancelled"
        else:
            self.room_states[room_id] = start_boost(st, self.config.params, now)
            msg = f"{self.config.rooms[room_id][0].name}: boost started from the panel"
        self._log(Event(now, EventKind.DECISION, msg, room_id, "boost", {}))
        await self.async_refresh()

    # ------------------------------------------------------------ dashboard cards

    def permissions(self) -> dict[str, Any]:
        return self.storage.config.get("permissions") or default_permissions()

    def can(self, user_id: str | None, is_admin: bool, room_id: str) -> set[str]:
        tempera_admin = is_admin or (user_id is not None and user_id in self.storage.config.get("admin_users", []))
        return allowed(self.permissions(), user_id, tempera_admin, room_id)

    async def async_set_temperature(
        self, room_id: str, temperature: float | None, minutes: float = 60.0, who: str = "a card"
    ) -> None:
        """Hold a temperature for a while; None goes back to the schedule."""
        rcfg = self.config.rooms[room_id][0]  # KeyError for an unknown room
        state = self.room_states.get(room_id, RoomState())
        now = self._now()
        if temperature is None:
            self.room_states[room_id] = replace(state, override_temp=None, override_until=None)
            msg = f"{rcfg.name}: {who} returned to the schedule"
        else:
            temp = check_temp(rcfg, temperature)
            if not 5 <= minutes <= MAX_OVERRIDE_MINUTES:
                raise ValueError(f"duration must be between 5 and {MAX_OVERRIDE_MINUTES} minutes")
            self.room_states[room_id] = start_override(state, temp, minutes, now)
            msg = f"{rcfg.name}: {who} set {temp:g}°C for {minutes:.0f} min"
        self._log(Event(now, EventKind.DECISION, msg, room_id, "manual", {}))
        await self.async_refresh()

    async def async_edit_room(
        self, room_id: str, *, levels: dict | None = None, ranges: dict | None = None, who: str = "a card"
    ) -> None:
        """Change a room's temperatures or times in place (nothing about what is read or driven changes)."""
        raw = edit_room(config_to_dict(self.config), room_id, levels=levels, ranges=ranges)
        self.config = config_from_dict(raw)
        self.storage.config["tempera_config"] = raw
        self.storage.config["rev"] = self.storage.config.get("rev", 0) + 1
        parts = []
        if levels:
            parts.append(", ".join(f"{k} {v:g}°C" for k, v in levels.items()))
        if ranges:
            parts.append("times for " + ", ".join(ranges))
        name = self.config.rooms[room_id][0].name
        self._log(Event(self._now(), EventKind.DECISION, f"{name}: {who} changed {'; '.join(parts)}", room_id, "config", {}))
        await self.storage.async_save_config()
        await self.async_refresh()

    def _card_room(self, rid: str, now, user_id: str | None, is_admin: bool) -> dict[str, Any]:
        rcfg, _b = self.config.rooms[rid]
        hub = self.config.params
        st = self.room_states.get(rid)
        can = self.can(user_id, is_admin, rid)
        bank_holiday = self._bh_cache.get(now.date())
        if bank_holiday is None:
            bank_holiday = now.weekday() < 5 and not self._is_on(self.config.hub.workday_entity, True)

        def temp(target) -> float:
            value = resolve_temp(rcfg, hub, target, Context.HOME) if isinstance(target, str) else target
            return value if rcfg.max_temp is None else min(value, rcfg.max_temp)

        out = {
            "can": sorted(can),
            "min_temp": rcfg.min_temp,
            "max_temp": rcfg.max_temp,
            "comfort": temp("comfort"),
            "eco": temp("eco"),
            "plan": [[s.start, temp(s.target)] for s in day_steps(rcfg, hub, now.date(), bank_holiday)],
            "override_temp": st.override_temp if st else None,
            "override_until": st.override_until.isoformat() if st and st.override_until else None,
        }
        if "times" in can:
            out["ranges"] = ranges_to_dict(rcfg.ranges)
            out["own_bank_holiday"] = (rcfg.bank_holiday_follows or hub.bank_holiday_follows) == "own"
        return out

    def panel_state(self, admin: bool, user_id: str | None = None, is_admin: bool = False) -> dict[str, Any]:
        day = self.today()
        now = self._now()
        rooms = []
        for rid, (rcfg, b) in self.config.rooms.items():
            d = self.decisions.get(rid)
            st = self.room_states.get(rid)
            rooms.append(
                {
                    **self._card_room(rid, now, user_id, is_admin),
                    "level": d.numbers.get("level") if d else None,
                    "id": rid,
                    "name": rcfg.name,
                    "room_mode": b.mode,
                    "current": d.numbers.get("current") if d else None,
                    "setpoint": d.setpoint if d else None,
                    "mode": d.mode.value if d else None,
                    "demand": d.demand if d else False,
                    "valve_pct": round(d.valve_pct, 1) if d else None,
                    "reason": d.reason if d else None,
                    "message": d.message if d else None,
                    "boost_until": st.boost_until.isoformat() if st and st.boost_until else None,
                    "safety": "; ".join(
                        ([d.numbers["safety"]] if d and d.numbers.get("safety") else []) + self.health.problems(rid)) or None,
                }
            )
        ctx = next(iter(self.decisions.values())).context.value if self.decisions else "home"
        return {
            "admin": admin,
            "hub": {
                "mode": self.config.hub.mode,
                "context": ctx,
                "boiler_would_fire": self.boiler_would_fire,
                "actual_boiler_on": self.actual_boiler_on,
                "suggestion": self.last_suggestion,
                "today": day.to_dict() if day else None,
                "litres_today": self.litres_today(),
                "last_refresh": self.last_refresh.isoformat() if self.last_refresh else None,
            },
            "rooms": rooms,
            "modes": [m for m in self.config.params.house_temps if m != "boost"],
        }
