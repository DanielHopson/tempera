"""Reads Home Assistant state, runs the engines, records results, and (only when Active) acts.

Observe is the default: nothing here writes to the house unless the hub AND the room are Active, and
even then only through WriteGuard.
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import replace
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING, Any, Callable

from .const import DOMAIN
from .engine.actual import ActualBoilerTracker, MAX_GAP, on_intervals
from .engine.antibounce import analyse
from .engine.boiler import BoilerState, DemandSource, EXTERNAL_START, counted_sources, tick, end_after_outage
from .engine.config_io import FullConfig, RoomBinding, config_from_dict, config_to_dict, ranges_to_dict
from .engine.driver import TrvDriverState, TrvLive, apply_calls, plan_trv
from .engine.events import EventLog
from .engine.guard import WriteGuard
from .engine.history import History
from .engine.house import HouseState, advance, book, cancel_booking, pause, resume, set_mode
from .engine.layout import arrange, floor_members
from .engine.predict import day_plan, learn_cooling, plan_at, predict, spans
from .engine.health import HealthState, RoomReading, TrvReading, check_house
from .engine.models import Event, EventKind, Mode
from .engine.modes import SCHEDULE, apply as apply_mode, effective, room_setting
from .engine.permissions import MAX_OVERRIDE_MINUTES, allowed, check_temp, default_permissions, edit_room
from .engine.rollups import Rollups, estimate_litres
from .engine.room import (
    Context,
    Decision,
    RoomInputs,
    RoomState,
    day_steps,
    decide_house,
    minutes_to_next_change,
    resolve_temp,
    start_boost,
    start_override,
    clear_override,
    next_setting,
    return_lead_minutes,
    return_target,
)
from .engine.slope import SlopeTracker
from .engine.sources import Offsets, Reading, Sensor, choose
from .engine.validate import repair
from .engine.watchdog import RoomWatch, check_boiler, check_room
from .ha_services import make_check_workday, make_do_call, make_get_forecast, make_get_history
from .engine.learning import fit
from .learn import LearningMixin
from .care import CareMixin

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from .storage import TemperaStorage

_LOGGER = logging.getLogger(__name__)
UNCHANGED_TRUST_S = 3600  # an unchanged reading is believed this long after a start
STARTUP_GRACE_S = 300  # missing temperatures are not reported as a fault this long after a start
REFRESH_SECONDS = 60
OUTDOOR_WAIT_S = 300  # after a start, how long to wait for an outdoor temperature before assuming one
ASSUMED_OUTDOOR = 8.0
SAVE_EVERY = timedelta(minutes=2)
SAVE_HISTORY_EVERY = timedelta(minutes=15)
FORECAST_EVERY = timedelta(hours=1)
FAIL_LIMIT = 3  # this many refreshes must fail in a row, over at least FAIL_AFTER_S, to stop the heating
FAIL_AFTER_S = 180
UNAVAILABLE = ("unknown", "unavailable", None)


class TemperaCoordinator(CareMixin, LearningMixin):
    def __init__(self, hass: "HomeAssistant", storage: "TemperaStorage") -> None:
        self.hass = hass
        self.storage = storage
        stored = storage.config.get("tempera_config", {})
        stored, repaired = repair(stored)
        if repaired:
            storage.config["tempera_config"] = stored
        self.config: FullConfig = config_from_dict(stored, force_observe=False)
        self.events: EventLog = storage.events
        self.rollups: Rollups = storage.rollups
        self.history: History = getattr(storage, "history", None) or History()
        self.forecast: list[tuple[Any, float]] = []  # (time, outdoor temperature)
        self._forecast_at = None
        self._history_saved = None
        self.outdoor: float | None = None
        runtime = storage.config.get("runtime", {})
        self.room_states: dict[str, RoomState] = {
            rid: RoomState.from_dict(raw) for rid, raw in runtime.get("rooms", {}).items() if rid in self.config.rooms
        }
        self.boiler_state = BoilerState.from_dict(runtime.get("boiler", {}))
        self.house = HouseState.from_dict(runtime.get("house", {}))
        self.mode_id = self.house.mode  # what is in force, including a mode started because nobody is home
        self._room_cfg: dict[str, Any] = {}  # each room's settings with the house mode applied
        self._switch_seen: dict[str, bool] = dict(runtime.get("switches", {}))
        self._switch_pending: dict[str, tuple[bool, Any]] = {}
        self.watch: dict[str, RoomWatch] = {rid: RoomWatch.from_dict(raw) for rid, raw in runtime.get("watch", {}).items() if rid in self.config.rooms}
        self.health = HealthState.from_dict(runtime.get("health", {}))
        self._init_learning()
        self._init_care(runtime)
        self.failure: str | None = None  # why Tempera has given up controlling, until a refresh works again
        self._failures = 0
        self._failing_since = None
        self._last_ok = None
        self._reported: list[str] = []
        # called with the list of problems when it changes; set by the integration setup
        self.report_problems: Callable[[list[str]], None] = lambda problems: None
        # ask for another refresh in this many seconds; set once running
        self._soon: Callable[[float], None] = lambda seconds: None
        self._get_history = make_get_history(hass)
        for note in repaired:
            self.events.append(Event(datetime.now().astimezone(), EventKind.ERROR,
                                     f"A saved setting could not be used and was corrected: {note}", None, "repaired", {}))
        self._boiler_stall = bool(runtime.get("boiler_stall", False))
        # Rooms whose valves are keeping a path open for the boiler; kept open until it is off.
        self._path = set(self.boiler_state.on_sources) - {EXTERNAL_START}
        self._holding: set[str] = set()
        self._bh_cache: dict[date, bool] = {}
        self._check_workday = make_check_workday(hass)
        self._get_forecast = make_get_forecast(hass)
        self.decisions: dict[str, Decision] = {}
        self.readings: dict[str, Reading] = {}
        self.offsets = Offsets({k: list(v) for k, v in runtime.get("offsets", {}).items()})
        self._learned_at: dict[str, Any] = {}
        self.boiler_would_fire = False
        self.actual_boiler_on: bool | None = None
        # () -> (Home Assistant's floors in order, {area id: floor id}); set by the integration setup
        self.floor_source: Callable[[], tuple[list, dict]] = lambda: ([], {})
        self.last_refresh = None
        self.last_suggestion: str | None = None
        self._slopes: dict[str, SlopeTracker] = {}
        self._trv_state: dict[tuple[str, str], TrvDriverState] = {}
        self._would_signature: dict[str, str] = {}
        self._actual = ActualBoilerTracker(short_run_min=self.config.boiler.short_run_min)
        self._actual_saved = runtime.get("actual", {})  # restored on the first refresh, when the time is known
        self._alive = dict(getattr(storage, "alive", {}) or {})
        self._restarted = True  # until the first refresh has dealt with any break
        self._first_temps: dict[str, float] = {}  # each room's reading at start-up
        self._fresh: set[str] = set()  # rooms whose reading can be judged
        self._long_break = False  # started after being down long enough for readings to be out of date
        self._max_gap = MAX_GAP
        self.rollups.heated_to.update(runtime.get("heated_to", {}))
        self.rollups.keep_pending.update(runtime.get("keep_pending", {}))
        self._listeners: list[Callable[[], None]] = []
        self._unsub: list[Callable[[], None]] = []
        self._last_save = None
        self._dirty = False
        self._do_switch = make_do_call(hass)
        self.lows: dict[str, dict[str, Any]] = {}  # how far each room is expected to fall, and when
        self._started_at = None
        self._lock = asyncio.Lock()
        self._asked = self._done = 0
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

        # On its own timer, so that it still runs if a refresh hangs.
        async def _beat(now) -> None:
            await self.async_check_heartbeat()

        self._unsub.append(async_track_time_interval(self.hass, _beat, timedelta(seconds=REFRESH_SECONDS)))
        waiting: dict[str, Any] = {}

        def _soon(seconds: float) -> None:
            def _due() -> None:
                waiting.pop("timer", None)
                self.hass.async_create_task(self.async_refresh())

            if "timer" not in waiting:
                waiting["timer"] = self.hass.loop.call_later(seconds, _due)

        self._soon = _soon
        self._unsub.append(lambda: waiting.pop("timer").cancel() if "timer" in waiting else None)
        self._started_at = self._started_at or self._now()
        self._last_ok = self._now()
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
        ids = {e for e in (h.outdoor_entity, h.workday_entity, h.long_absence_entity, h.anyone_home_entity, self.config.boiler.switch_entity, *(m.get("entity") for m in self.config.house_modes)) if e}
        for cfg, b in self.config.rooms.values():
            ids.update(b.temp_entities)
            ids.update(b.temp_extra)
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

    def _there(self, entity_id: str | None) -> bool:
        """False for an entity that is missing or unavailable, so it is not written to."""
        st = self._state(entity_id)
        return st is not None and st.state != "unavailable"

    def _outdoor(self, now) -> float | None:
        """The outdoor sensor, else the weather entity, else the last reading. Only just after a start,
        with none of those, is there nothing to go on."""
        hub = self.config.hub
        value = self._num(hub.outdoor_entity)
        if value is not None:
            return value
        st = self._state(hub.weather_entity)
        fallback = st.attributes.get("temperature") if st and st.state not in UNAVAILABLE else None
        if not isinstance(fallback, (int, float)):
            fallback = self.outdoor
        if fallback is None and now - self._started_at >= timedelta(seconds=OUTDOOR_WAIT_S):
            fallback = ASSUMED_OUTDOOR
        if fallback is not None:
            self._log_once("outdoor", Event(now, EventKind.ERROR, f"No outdoor temperature from {hub.outdoor_entity}: using the forecast, or the last reading",
                                            None, "no_outdoor", {}))
        return fallback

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
                self._log_once("workday", Event(self._now(), EventKind.ERROR, f"Could not check for bank holidays with {entity}: {err}", None, "workday", {}))
                return False
            today = self._now().date()
            self._bh_cache = {d: v for d, v in self._bh_cache.items() if d >= today - timedelta(days=1)}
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

    def _sensor(self, entity_id: str, rcfg, now, valve: bool = False) -> Sensor | None:
        """One temperature source, or None when it is unavailable or has no number."""
        st = self._state(entity_id)
        if st is None or st.state in UNAVAILABLE:
            return None
        climate = entity_id.startswith("climate.")
        if climate:
            value = st.attributes.get("current_temperature")
            if not isinstance(value, (int, float)):
                return None
        else:
            value = self._num(entity_id)
            if value is None:
                return None
        limit = rcfg.stale_trv_after_min if climate or valve else rcfg.stale_after_min
        return Sensor(entity_id, float(value), self._age_min(st, now), limit, valve)

    def _room_temperature(self, rid: str, rcfg, b: RoomBinding, now) -> Reading:
        has_thermometer = b.temp_kind == "thermometer" and bool(b.temp_entities)
        thermometer = self._sensor(b.temp_entities[0], rcfg, now) if has_thermometer else None
        backups = [s for t in b.trvs if (s := self._sensor(t.climate_id, rcfg, now, valve=True))]
        known = {t.climate_id for t in b.trvs} | set(b.temp_entities[:1] if has_thermometer else ())
        backups += [s for e in b.temp_extra if e not in known and (s := self._sensor(e, rcfg, now))]

        corrections: dict[str, float] = {}
        if has_thermometer:
            valve = self._actual_valve(b)
            valve_open = valve is not None and valve > 0
            last = self._learned_at.get(rid)
            if thermometer and thermometer.fresh and last:
                for s in backups:
                    if s.fresh:
                        self.offsets.learn(rid, s.entity_id, valve_open, s.value - thermometer.value,
                                           (now - last).total_seconds() / 60.0)
            self._learned_at[rid] = now
            corrections = {s.entity_id: self.offsets.get(rid, s.entity_id, valve_open) for s in backups}
        return choose(thermometer, backups, corrections,
                      has_thermometer=has_thermometer, warn_after_min=rcfg.quiet_warn_min)

    # ------------------------------------------------------------ the refresh

    async def async_refresh(self) -> None:
        """One refresh at a time. Requests that arrive while one runs share the next, so a burst of state
        changes cannot make overlapping writes."""
        self._asked += 1
        mine = self._asked
        async with self._lock:
            if self._done >= mine:
                return
            covering = self._asked
            try:
                await self._refresh()
            except Exception as err:  # a fault here must never leave the boiler running unwatched
                _LOGGER.exception("Tempera could not update")
                await self._failed(f"{type(err).__name__}: {err}")
            else:
                self._last_ok = self._now()
                self._failures, self._failing_since = 0, None
                if self.failure:
                    self.failure = None
                    self._forget_dials()  # something else may have set the valves meanwhile
                    self._log(Event(self._last_ok, EventKind.DECISION, "Tempera is updating again", None, "recovered", {}))
                    self._notify()
            self._done = covering

    async def _failed(self, why: str) -> None:
        now = self._now()
        self._failures += 1
        self._failing_since = self._failing_since or now
        self._soon(REFRESH_SECONDS)
        if self._failures >= FAIL_LIMIT and (now - self._failing_since).total_seconds() >= FAIL_AFTER_S:
            await self._give_up(f"Tempera cannot update ({why})")

    async def async_check_heartbeat(self) -> None:
        """Stop the heating if no refresh has finished for too long (a hung or endlessly failing one)."""
        now = self._now()
        if self._last_ok and (now - self._last_ok).total_seconds() > self.config.boiler.heartbeat_timeout_s:
            await self._give_up("Tempera has stopped updating")

    async def _give_up(self, why: str) -> None:
        """Turn the boiler off and report it. The entities show unavailable until a refresh works again."""
        if self.failure:
            return
        self.failure = why
        now = self._now()
        self._log(Event(now, EventKind.ERROR, f"{why}: turning the boiler off", None, "failed", {}))
        if self.config.hub.mode == "active":
            self.boiler_state = BoilerState(off_since=now, last_tick=now)
            try:
                await self._boiler_command("off", False, now)
            except Exception:
                _LOGGER.exception("Tempera could not turn the boiler off")
        self._notify()

    @property
    def healthy(self) -> bool:
        return self.failure is None

    async def _refresh(self) -> None:
        now = self._now()
        self._started_at = self._started_at or now
        cfg = self.config
        hub = cfg.hub
        outdoor = self._outdoor(now)
        if outdoor is None:
            self._log_once("outdoor", Event(now, EventKind.ERROR, "No outdoor temperature: decisions paused", None, "no_outdoor", {}))
            self._notify()
            return

        self.outdoor = outdoor
        smoothed = self._smooth_outdoor(outdoor, now)
        await self._load_forecast(now)
        forecast_outdoor, forecast_high = self._forecast_ahead(now)
        workday = self._is_on(hub.workday_entity, True)
        long_absence = self._is_on(hub.long_absence_entity, False)
        self._house_tick(now)
        mode = effective(cfg.house_modes, self.mode_id)
        floors = {r: zone_id for kind, zone_id, _name, rids in self.zones() if kind == "floor" for r in rids}

        bh_today = not workday and now.weekday() < 5
        bh_tomorrow = await self._bank_holiday(now.date() + timedelta(days=1))
        bh_yesterday = await self._bank_holiday(now.date() - timedelta(days=1))

        settling = (now - self._started_at).total_seconds() < STARTUP_GRACE_S
        self._expire_locks(now)
        self._watch_dials(now, settling)
        rooms: dict[str, tuple[Any, RoomInputs, RoomState]] = {}
        for rid, (rcfg, b) in cfg.rooms.items():
            reading = self._room_temperature(rid, rcfg, b, now)
            self.readings[rid] = reading
            cur = reading.value
            tracker = self._slopes.setdefault(rid, SlopeTracker())
            tracker.add(now, cur)
            presence = {}
            if rcfg.presence:
                presence = {s: self._present(s) for s in rcfg.presence.sources}
            inp = RoomInputs(
                current_temp=cur,
                outdoor_temp=outdoor,
                outdoor_smoothed=smoothed,
                settling=settling,
                context=Context.HOME,
                presence=presence,
                workday=workday,
                bank_holiday_today=bh_today,
                bank_holiday_tomorrow=bh_tomorrow,
                bank_holiday_yesterday=bh_yesterday,
                long_absence=long_absence,
                slope_per_hour=tracker.slope_per_hour(),
                sensor_note=reading.note,
                forecast_outdoor=forecast_outdoor,
                forecast_high=forecast_high,
                free_gain_per_hour=self._free_gain(rid, rcfg, now),
                window_open=any(self._is_on(w, False) for w in b.window_entities),
            )
            used, inp = await self._in_mode(mode, rid, rcfg, b.group, floors.get(rid), inp, now)
            if self.house.paused_until is not None:
                inp = replace(inp, paused_until=self.house.paused_until)
            self._room_cfg[rid] = used
            rooms[rid] = (used, inp, self.room_states.get(rid, RoomState()))

        self.decisions = decide_house(rooms, cfg.params, now) if rooms else {}
        new_events: list[Event] = []
        actual_valves: dict[str, float | None] = {}
        if self._restarted:
            self._forget_trends(now)
        for rid, d in list(self.decisions.items()):
            rcfg, b = cfg.rooms[rid]
            actual = self._actual_valve(b)
            actual_valves[rid] = actual
            cur_temp = rooms[rid][1].current_temp
            self.rollups.record_room_sample(now, rid, cur_temp, d.setpoint, d.demand, d.reason == "trickle")
            if rid in self._exercising:
                pass  # the valve is meant to be open now
            elif self.guard.allowed(rid) and not self._reading_is_fresh(rid, cur_temp, now):
                pass  # not judged until the thermometer has reported since the start
            elif self.guard.allowed(rid):
                # Only a room Tempera really drives can be judged: in Observe the house follows something else.
                res_w = check_room(self.config.watchdog, self.watch.get(rid, RoomWatch()), now, rid, rcfg.name,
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
        if self._restarted:
            new_events.extend(self._after_break(now))
        real_on = self._state(cfg.boiler.switch_entity)
        real_is_on = real_on is not None and real_on.state == "on"
        self.actual_boiler_on = real_is_on if real_on is not None and real_on.state not in UNAVAILABLE else None
        if self.actual_boiler_on is not None:
            if self._actual_saved:
                self._actual.restore(self._actual_saved, now, self._max_gap)
                self._actual_saved = {}
            new_events.extend(self._actual.observe(now, self.actual_boiler_on))
        self._check_switch(now)
        calling = [rid for rid, d in self.decisions.items() if d.demand]
        self.rollups.record_boiler_sample(now, bool(
            hub_active and self.actual_boiler_on and calling
            and all(cfg.rooms[r][1].mode == "active" and self.decisions[r].reason == "trickle" for r in calling)
            and all(not s.active or s.source_id in calling for s in sources)))

        res = tick(cfg.boiler, self.boiler_state, now, sources, actual_on=self.actual_boiler_on if hub_active else None)
        self.boiler_state = res.state
        self.boiler_would_fire = res.state.on
        new_events.extend(res.events)
        new_events.extend(self._hold_valves(now, sources, hub_active))
        calling_watch = {rid: w for rid, w in self.watch.items() if self.decisions.get(rid) and self.decisions[rid].demand}
        self._boiler_stall, boiler_event = check_boiler(
            self.config.watchdog, now, self.boiler_state.on_since if self.boiler_state.on else None,
            calling_watch, self._boiler_stall)
        if boiler_event:
            new_events.append(boiler_event)
        new_events.extend(self._check_health(now, rooms))
        for e in new_events:
            self._log(e)

        await self._mark_alive(now)

        if res.command:
            await self._boiler_command(res.command, res.keep_alive, now)

        self._exercise_valves(now)
        await self._drive_trvs(now)
        await self._child_locks(now)
        self.last_refresh = now
        await self._extras(now, outdoor, rooms)
        self._notify()

    async def _extras(self, now, outdoor, rooms) -> None:
        """Everything that is not controlling the heating: a fault in one of these is reported, but does
        not stop the heating as a fault in the control would."""
        async def linked() -> None:
            await self._sync_switches(now)

        async def learning() -> None:
            self._observe_learning(now, outdoor, rooms)
            self.history.add(now, outdoor, {rid: (rooms[rid][1].current_temp, d.setpoint, d.demand,
                                                  d.reason == "trickle")
                                            for rid, d in self.decisions.items()})
            self._suggest(now)
            await self._auto_apply(now)

        async def lows() -> None:
            await self._update_lows(now)

        async def saving() -> None:
            self._dirty = True
            await self._save()

        for step in (linked, learning, lows, saving):
            try:
                await step()
            except Exception as err:
                _LOGGER.exception("Tempera: %s failed", step.__name__)
                self._log_once("extra_" + step.__name__, Event(now, EventKind.ERROR, f"{step.__name__} failed: {err}",
                                                               None, "failed_extra", {}))

    # ------------------------------------------------------------ the house mode

    def _modes_by_id(self) -> dict[str, dict]:
        return {m["id"]: m for m in self.config.house_modes}

    def mode_name(self, mode_id: str) -> str:
        return self._modes_by_id().get(mode_id, {}).get("name", "Schedule")

    def _change_house(self, new: HouseState) -> None:
        """A different mode drops temporary temperatures and boosts, so it applies to every room."""
        if new.mode != self.house.mode:
            for rid, state in list(self.room_states.items()):
                self.room_states[rid] = replace(clear_override(state), boost_until=None, preheat_latched=False)
        self.house = new

    def _house_tick(self, now) -> None:
        """End times, bookings, linked switches, and the mode that follows from nobody being home."""
        cfg, known = self.config, self._modes_by_id()
        if self.house.mode != SCHEDULE and self.house.mode not in known:  # deleted while it was on
            self._change_house(HouseState(bookings=self.house.bookings, paused_until=self.house.paused_until))
        if any(b.mode not in known for b in self.house.bookings):
            self.house = replace(self.house, bookings=tuple(b for b in self.house.bookings if b.mode in known))
        before = self.house.mode
        self._change_house(advance(self.house, now, cfg.params.holiday_return_grace_minutes))
        if self.house.mode != before:
            self._log(Event(now, EventKind.DECISION, f"House: {self.mode_name(self.house.mode)} "
                            f"{'has started as booked' if self.house.mode != SCHEDULE else 'is back'}", None, "house", {}))

        for m in cfg.house_modes:  # a linked switch that someone turned on or off
            entity = m.get("entity")
            st = self._state(entity)
            if st is None or st.state in UNAVAILABLE:
                continue
            on = st.state == "on"
            pending = self._switch_pending.get(entity)
            if pending:
                if on != pending[0] and now - pending[1] < timedelta(minutes=2):
                    continue  # still waiting for our own change to show
                del self._switch_pending[entity]
            last = self._switch_seen.get(entity)
            self._switch_seen[entity] = on
            if on and last is not True and self.house.mode != m["id"]:
                self._change_house(set_mode(self.house, m["id"], None, now))
                self._log(Event(now, EventKind.DECISION, f"House: {m['name']} turned on by {entity}", None, "house", {}))
            elif not on and last is True and self.house.mode == m["id"]:
                self._change_house(set_mode(self.house, SCHEDULE, None, now))
                self._log(Event(now, EventKind.DECISION, f"House: {m['name']} turned off by {entity}", None, "house", {}))

        self.mode_id = self.house.mode
        anyone = cfg.hub.anyone_home_entity
        if (self.mode_id == SCHEDULE and self.house.returned is None and anyone
                and not self._is_on(anyone, True)):
            self.mode_id = next((m["id"] for m in cfg.house_modes if m.get("nobody_home")), SCHEDULE)

    async def _sync_switches(self, now) -> None:
        """Keep linked switches in step. Only when Active: a switch may drive other things in the house."""
        if self.config.hub.mode != "active":
            return
        for m in self.config.house_modes:
            entity = m.get("entity")
            if not entity or entity.startswith("binary_sensor."):
                continue
            st = self._state(entity)
            want = m["id"] == self.mode_id
            if st is None or st.state in UNAVAILABLE or (st.state == "on") == want or entity in self._switch_pending:
                continue
            self._switch_pending[entity] = (want, now)
            self._switch_seen[entity] = want
            try:
                await self._do_switch("homeassistant", "turn_on" if want else "turn_off", {"entity_id": entity})
            except Exception as err:
                self._log_once("switch", Event(now, EventKind.ERROR, f"Could not set {entity}: {err}", None, "house", {}))

    async def _in_mode(self, mode, rid: str, rcfg, group, floor, inp: RoomInputs, now):
        """The room's settings and inputs with the house mode applied, including getting ready for its end."""
        house, params = self.house, self.config.params
        if house.returned is not None and mode is None:  # just back: do not wait to be seen
            return rcfg, replace(inp, ignore_presence=True, long_absence=False)
        if mode is None:
            return rcfg, inp
        setting = room_setting(mode, rid, group, floor)
        inside = replace(inp, context=mode.context, ignore_presence=mode.ignore_presence, house_mode=True,
                         mode_name=mode.name if setting else None)
        ready = self._modes_by_id()[mode.id].get("ready_for_end", True)
        if house.until is None or not ready or (setting is None and mode.context is Context.HOME):
            return apply_mode(rcfg, setting), inside
        day, one = house.until.date(), timedelta(days=1)
        target = return_target(rcfg, params, house.until, await self._bank_holiday(day),
                               await self._bank_holiday(day + one), await self._bank_holiday(day - one))
        if rid not in house.warming:
            lead = return_lead_minutes(rcfg, params, target, inp.current_temp, inp.outdoor_temp)
            if now < house.until - timedelta(minutes=lead):
                return apply_mode(rcfg, setting), inside
            self.house = replace(self.house, warming=(*self.house.warming, rid))
            self._log(Event(now, EventKind.DECISION,
                            f"{rcfg.name}: starting to warm for the end of {mode.name} at {house.until:%a %H:%M}",
                            rid, "return", {"lead_minutes": round(lead)}))
        return rcfg, replace(inp, ignore_presence=True, long_absence=False, return_to=target, return_at=house.until)

    def room_config(self, rid: str):
        """The room's settings as they apply right now (with any house mode)."""
        return self._room_cfg.get(rid) or self.config.rooms[rid][0]

    def may_mode(self, user_id: str | None, is_admin: bool, mode_id: str) -> bool:
        """Who may switch a mode on; leaving a mode needs the same as starting it."""
        if self.cards_locked and user_id is not None:
            return False
        if is_admin or (user_id is not None and user_id in self.storage.config.get("admin_users", [])):
            return True
        if mode_id == SCHEDULE:
            mode_id = self.mode_id
            if mode_id == SCHEDULE:
                return True
        who = self._modes_by_id().get(mode_id, {}).get("who", "admins")
        if who == "rooms":  # anyone who may set a temporary temperature in every room
            return all("temporary" in self.can(user_id, is_admin, rid) for rid in self.config.rooms)
        return who == "everyone" or (isinstance(who, list) and user_id in who)

    async def _load_forecast(self, now) -> None:
        """Hourly forecast for the graphs. Reading only, and never used to drive the heating."""
        entity = self.config.hub.weather_entity
        if not entity or (self._forecast_at and now - self._forecast_at < FORECAST_EVERY):
            return
        self._forecast_at = now
        try:
            rows = [(datetime.fromisoformat(f["datetime"]), float(f["temperature"]))
                    for f in await self._get_forecast(entity) if f.get("temperature") is not None]
            self.forecast = sorted(rows)
        except Exception as err:  # the graphs fall back to the temperature outside now
            self.forecast = []
            self._log_once("forecast", Event(now, EventKind.ERROR, f"No forecast from {entity}: {err}", None, "forecast", {}))

    def _outdoor_at(self, midnight, minute: float) -> float:
        fallback = 8.0 if self.outdoor is None else self.outdoor
        if not self.forecast:
            return fallback
        when = midnight + timedelta(minutes=minute)
        if when > self.forecast[-1][0] + timedelta(hours=1):
            return self.forecast[-1][1]
        return next((t for ts, t in reversed(self.forecast) if ts <= when), fallback)

    def cooling_for(self, room_id: str) -> float:
        """The share of the indoor-outdoor gap this room loses an hour: a set figure, else what learning
        has seen, else an estimate from the recent history."""
        room = self.learning.get(room_id)
        learned = fit(room, self._now()).cooling if room else None
        return self.config.rooms[room_id][0].cooling_rate or learned or learn_cooling(self.history, room_id)

    async def _forecast_room(self, room_id: str, current: float, now, offset: int, end: float | None = None,
                             ask: bool = True):
        """(predicted points, held settings) from now, minutes counted from today's midnight."""
        rcfg = self.room_config(room_id)
        today = now.date()
        now_min = now.hour * 60 + now.minute
        midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
        end = 1440 * (offset + 1) if end is None else end
        decision = self.decisions.get(room_id)
        plans = {n: await self._plan(room_id, today + timedelta(days=n)) if ask
                 else self._known_plan(room_id, today + timedelta(days=n)) for n in range(offset + 1)}
        state = self.room_states.get(room_id, RoomState())
        held: list[tuple[float, float]] = []  # (until minute, temperature)
        if state.boost_until and state.boost_until > now:
            held.append(((state.boost_until - midnight).total_seconds() / 60,
                         resolve_temp(rcfg, self.config.params, "boost", Context.HOME)))
        elif state.override_until and state.override_until > now and state.override_temp is not None:
            held.append(((state.override_until - midnight).total_seconds() / 60, state.override_temp))

        if self.paused(now):  # nothing else counts until the heating is back on
            held = [((self.house.paused_until - midnight).total_seconds() / 60,
                     resolve_temp(rcfg, self.config.params, "frost", Context.HOME))]

        def target_at(minute: float) -> float:
            for until, temp in held:
                if minute < until:
                    return temp
            n = min(offset, int(minute // 1440))
            return plan_at(plans[n], min(1439.0, minute - 1440 * n))

        points = predict(current, now_min, end, target_at, lambda m: self._outdoor_at(midnight, m),
                         self.cooling_for(room_id), rcfg.minutes_per_degree, rcfg.tolerance_lower,
                         bool(decision and decision.demand))
        return points, held

    async def _update_lows(self, now) -> None:
        """For each room: the lowest it is expected to get between now and tomorrow noon."""
        lows = {}
        for rid, d in list(self.decisions.items()):
            current = d.numbers.get("current")
            if current is None:
                continue
            points, _held = await self._forecast_room(rid, current, now, 1, end=1440 + 720, ask=False)
            minute, temp, _h = min(points, key=lambda p: (p[1], p[0]))
            if temp <= current - 0.5 and minute >= points[0][0] + 60:
                midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
                lows[rid] = {"temp": round(temp, 1), "at": (midnight + timedelta(minutes=minute)).isoformat()}
        self.lows = lows

    # ------------------------------------------------------------ graphs

    def _known_plan(self, rid: str, day: date) -> list[list]:
        """The day's plan from the bank holidays already looked up; asks nothing."""
        one = timedelta(days=1)
        bh = lambda d: self._bh_cache.get(d, False)
        return day_plan(self.room_config(rid), self.config.params, day, bh(day), bh(day - one), bh(day + one))

    async def _plan(self, rid: str, day: date) -> list[list]:
        rcfg = self.room_config(rid) if day >= self._now().date() else self.config.rooms[rid][0]
        one = timedelta(days=1)
        return day_plan(rcfg, self.config.params, day, await self._bank_holiday(day),
                        await self._bank_holiday(day - one), await self._bank_holiday(day + one))

    async def room_day(self, room_id: str, offset: int = 0) -> dict[str, Any]:
        """One room's day for the graphs: what happened, what is planned and what is likely."""
        rcfg = self.config.rooms[room_id][0]  # KeyError for an unknown room
        if not -13 <= offset <= 7:
            raise ValueError("that day is out of range")
        now = self._now()
        today = now.date()
        day = today + timedelta(days=offset)
        now_min = now.hour * 60 + now.minute
        midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
        rows = self.history.room(day, room_id)
        out: dict[str, Any] = {
            "date": day.isoformat(),
            "offset": offset,
            "now_min": now_min if offset == 0 else None,
            "plan": await self._plan(room_id, day),
            "actual": [[r[0], r[1]] for r in rows if r[1] is not None],
            "target": [[r[0], r[2]] for r in rows],
            "outdoor": self.history.outdoor(day),
            "heating": spans([(r[0], bool(r[3]) and not any(r[4:])) for r in rows], rows[-1][0] + 5) if rows else [],
            "keep_warm": spans([(r[0], bool(r[3]) and any(r[4:])) for r in rows], rows[-1][0] + 5) if rows else [],
            "predicted": [],
            "predicted_outdoor": [],
            "predicted_heating": [],
            "forecast": bool(self.forecast),
        }
        decision = self.decisions.get(room_id)
        current = decision.numbers.get("current") if decision else None
        if offset < 0 or current is None:
            return out
        points, held = await self._forecast_room(room_id, current, now, offset)
        base = 1440 * offset
        points = [(m - base, t, h) for m, t, h in points if m >= base]
        out["predicted"] = [[m, t] for m, t, _h in points]
        out["predicted_outdoor"] = [[m, self._outdoor_at(midnight, m + base)] for m, _t, _h in points if m % 60 == 0 or m == points[0][0]]
        out["predicted_heating"] = spans([(m, h) for m, _t, h in points], 1440)
        if held:  # show what is being held on the planned line too
            until = held[0][0] - base
            start = max(0, now_min - base)
            if until > start:
                after = [row for row in out["plan"] if row[0] > until]
                resume = plan_at(out["plan"], min(1439, until))
                out["plan"] = ([row for row in out["plan"] if row[0] < start] + [[start, held[0][1], None]]
                               + ([[until, resume, None]] if until < 1440 else []) + after)
        return out

    async def async_skip(self, room_id: str, day: date, skip: bool = True, who: str = "a card") -> None:
        """Ignore one day's times for a room (or put them back)."""
        rcfg = self.config.rooms[room_id][0]
        today = self._now().date()
        if not today <= day <= today + timedelta(days=366):
            raise ValueError("choose today or a date in the next year")
        dates = {d for d in rcfg.skip_dates if d >= today}
        dates.add(day) if skip else dates.discard(day)
        raw = config_to_dict(self.config)
        room = next(r for r in raw["rooms"] if r["id"] == room_id)
        room["skip_dates"] = [d.isoformat() for d in sorted(dates)]
        self._replace_config(raw)
        verb = "skipped the times for" if skip else "put back the times for"
        self._log(Event(self._now(), EventKind.DECISION, f"{rcfg.name}: {who} {verb} {day:%a %d %b}", room_id, "config", {}))
        await self.storage.async_save_config()
        await self.async_refresh()

    def _replace_config(self, raw: dict[str, Any]) -> None:
        self.config = config_from_dict(raw)
        self.storage.config["tempera_config"] = raw
        self.storage.config["rev"] = self.storage.config.get("rev", 0) + 1

    def zones(self) -> list[tuple[str, str, str, list[str]]]:
        """(kind, id, name, room ids) for every group and floor that has a room."""
        rooms = self.config.rooms
        out = []
        for g in self.config.groups:
            members = [rid for rid, (_c, b) in rooms.items() if b.group == g["id"]]
            if members:
                out.append(("group", g["id"], g["name"], members))
        ha_floors, area_floor = self.floor_source()
        placed = [(rid, b.area_id, b.floor) for rid, (_c, b) in rooms.items()]
        out += [("floor", *f) for f in floor_members(placed, self.config.floors, ha_floors, area_floor)]
        return out

    def source_label(self, rid: str) -> str | None:
        """Where the room temperature comes from, when it is not the usual place."""
        reading = self.readings.get(rid)
        if reading is None or reading.source in ("thermometer", "valves", "none"):
            return None
        return "from backup sensors" if reading.source == "backup" else "last reading"

    def _bank_holidays(self, now) -> tuple[bool, bool, bool]:
        """(today, tomorrow, yesterday) as far as already known."""
        today = now.date()
        one = timedelta(days=1)

        def bh(d: date) -> bool:
            if d == today and d not in self._bh_cache:
                return d.weekday() < 5 and not self._is_on(self.config.hub.workday_entity, True)
            return self._bh_cache.get(d, False)

        return bh(today), bh(today + one), bh(today - one)

    def advance_setting(self, rid: str, now):
        rcfg = self.room_config(rid)
        return next_setting(rcfg, self.config.params, now, *self._bank_holidays(now))

    def next_change(self, rid: str, now) -> float | None:
        rcfg = self.room_config(rid)
        return minutes_to_next_change(rcfg, self.config.params, now, *self._bank_holidays(now))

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
            readings[rid] = RoomReading(rcfg.name, rooms[rid][1].current_temp, d.setpoint, tuple(trvs),
                                        self._reading_is_fresh(rid, rooms[rid][1].current_temp, now))
        self.health, events = check_house(self.config.health, self.health, now, readings, self.actual_boiler_on)
        return events

    def problems(self) -> list[str]:
        """Everything wrong right now, from the fault checks and the control watchdog."""
        out = [self.failure] if self.failure else []
        out += self.health.problems()
        if self.switch_fault:
            out.append(self.switch_fault)
        # Just after a restart the sensors have not reported yet; that is not a fault.
        starting = self._started_at is not None and (self._now() - self._started_at).total_seconds() < STARTUP_GRACE_S
        for rid, d in self.decisions.items():
            if d.numbers.get("safety") and not (starting and d.numbers["safety"] == "no usable room temperature"):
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
        if command == "on" and self.failure:
            return  # stays off until a whole refresh has worked
        service = "turn_on" if command == "on" else "turn_off"
        if self.config.hub.mode == "active":
            self._switch_asked(command == "on", now)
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
                    opening_available=self._there(trv.opening_number),
                    closing_available=self._there(trv.closing_number),
                )
                key = (rid, trv.climate_id)
                if self._dial_pending(rid, trv.climate_id):
                    continue  # someone is turning it: do not write over them
                calls, new_state = plan_trv(d, trv, live, self._trv_state.get(key, TrvDriverState()), now, self.config.driver)
                self._trv_state[key] = new_state
                all_calls.extend(calls)
            if not all_calls:
                continue
            if self.guard.allowed(rid):
                self._dial_told(rid, all_calls, now)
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
        adj = analyse(self.events.query(since=now - timedelta(hours=self.config.antibounce.window_hours + 1)), now, self.config.antibounce, self.config.boiler, tol)
        if adj and adj.message != self.last_suggestion:
            self.last_suggestion = adj.message
            self._log(Event(now, EventKind.DECISION, f"Anti-bounce suggests: {adj.message}", None if adj.target == "boiler" else adj.target, "antibounce", {}))

    def _reading_is_fresh(self, rid: str, temp: float | None, now) -> bool:
        """After an outage, sensors show their old values until they next report, which for some is only
        when the temperature changes. Judge a room once its reading moves, or after an hour."""
        if not self._long_break or rid in self._fresh:
            return True
        if temp is None:
            return False
        first = self._first_temps.setdefault(rid, temp)
        if temp == first and (now - self._started_at).total_seconds() < UNCHANGED_TRUST_S:
            return False
        self._fresh.add(rid)
        return True

    def _forget_trends(self, now) -> None:
        """After a long break the temperatures being compared against are out of date."""
        last = self.health.last
        if last is None or (now - last).total_seconds() / 60.0 <= self.config.health.max_gap_minutes:
            return
        self._long_break = True
        self.watch = {rid: replace(w, calling_since=None, ref_temp=None, ref_at=None, flat=False,
                                   stalled=False, no_rise_logged=False) for rid, w in self.watch.items()}

    def _after_break(self, now) -> list[Event]:
        """Once, after a start: if the break was longer than the relay's cut-off, end the runs that were on
        at the cut-off rather than counting the whole break, or losing what was seen before it."""
        self._restarted = False
        saved = self._actual_saved
        stamps = [datetime.fromisoformat(v) for v in (self._alive.get("at"), saved.get("saved")) if v]
        if self.boiler_state.last_tick:
            stamps.append(self.boiler_state.last_tick)
        if not stamps:
            return []
        seen = max(stamps)
        cutoff = timedelta(minutes=self.config.boiler.offline_cutoff_min)
        self._max_gap = cutoff or MAX_GAP
        if saved:
            self._actual_saved = saved = {**saved, "saved": seen.isoformat()}
        if now - seen <= self._max_gap:
            return []
        end = seen + cutoff
        self._actual_saved = {}
        self.boiler_state, would = end_after_outage(self.config.boiler, self.boiler_state, end)
        return [*self._actual.end_after_outage(saved, end), *would]

    async def _mark_alive(self, now) -> None:
        save = getattr(self.storage, "async_save_alive", None)
        if save and (self.boiler_state.on or self.actual_boiler_on):
            try:
                await save({"at": now.isoformat()})
            except Exception:  # only a record: never stop the heating for it
                _LOGGER.exception("Tempera could not note that it is running")

    async def _save(self, force: bool = False) -> None:
        now = self._now()
        if not force and (not self._dirty or (self._last_save and now - self._last_save < SAVE_EVERY)):
            return
        self.events.prune(now)
        await self.async_save_learning()
        self.storage.config["runtime"] = {
            "rooms": {rid: s.to_dict() for rid, s in self.room_states.items()},
            "boiler": self.boiler_state.to_dict(),
            "house": self.house.to_dict(),
            "switches": self._switch_seen,
            "watch": {rid: w.to_dict() for rid, w in self.watch.items()},
            "health": self.health.to_dict(),
            "offsets": self.offsets.data,
            "boiler_stall": self._boiler_stall,
            "actual": self._actual.to_dict(now),
            "heated_to": self.rollups.heated_to,
            "keep_pending": self.rollups.keep_pending,
            **self._care_runtime(),
        }
        await self.storage.async_save_config()
        await self.storage.async_save_events()
        await self.storage.async_save_rollups()
        if force or not self._history_saved or now - self._history_saved >= SAVE_HISTORY_EVERY:
            save_history = getattr(self.storage, "async_save_history", None)
            if save_history:
                await save_history()
            self._history_saved = now
        self._last_save, self._dirty = now, False

    def _notify(self) -> None:
        try:
            found = self.problems() + self.low_batteries()  # Repairs lists both
            if found != self._reported:
                self.report_problems(found)
                self._reported = found
        except Exception:
            _LOGGER.exception("Tempera could not report its problems")
        for cb in list(self._listeners):
            try:
                cb()
            except Exception:
                _LOGGER.exception("Tempera could not update an entity")

    # ------------------------------------------------------------ read model for entities

    def today(self):
        return self.rollups.days.get(self._now().date())

    def litres_today(self) -> float | None:
        day, lph = self.today(), self.config.hub.oil_litres_per_hour
        if day is None or lph is None:
            return None
        return round(estimate_litres(day.boiler_run_minutes, lph), 2)

    async def async_correct_boiler_run(self, day: date, actual_minutes: float = 0.0, would_minutes: float = 0.0) -> None:
        """Add or take away run time on a recorded day, for figures known to be wrong (an outage)."""
        row = self.rollups.days.get(day)
        if row is None:
            raise ValueError(f"nothing is recorded for {day.isoformat()}")
        row.actual_boiler_run_minutes = max(0.0, row.actual_boiler_run_minutes + actual_minutes)
        row.boiler_run_minutes = max(0.0, row.boiler_run_minutes + would_minutes)
        self._log(Event(self._now(), EventKind.DECISION,
                        f"Boiler run time for {day.isoformat()} corrected by hand: actual {actual_minutes:+.0f} min, "
                        f"Tempera's own {would_minutes:+.0f} min", None, "correction",
                        {"day": day.isoformat(), "actual_minutes": actual_minutes, "would_minutes": would_minutes}))
        await self._save(force=True)
        self._notify()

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
            self._not_paused(now)
            self.room_states[room_id] = start_boost(st, self.config.params, now)
            msg = f"{self.config.rooms[room_id][0].name}: boost started from the panel"
        self._log(Event(now, EventKind.DECISION, msg, room_id, "boost", {}))
        await self.async_refresh()

    # ------------------------------------------------------------ dashboard cards

    def permissions(self) -> dict[str, Any]:
        return self.storage.config.get("permissions") or default_permissions()

    def is_tempera_admin(self, user_id: str | None, is_admin: bool) -> bool:
        return is_admin or (user_id is not None and user_id in self.storage.config.get("admin_users", []))

    def can(self, user_id: str | None, is_admin: bool, room_id: str) -> set[str]:
        if self.cards_locked and user_id is not None:
            return set()  # for everyone signed in, administrators too: unlock first
        tempera_admin = self.is_tempera_admin(user_id, is_admin)
        return allowed(self.permissions(), user_id, tempera_admin, room_id)

    async def async_set_temperature(
        self, room_id: str, temperature: float | None, minutes: float = 60.0, who: str = "a card",
        until_next: bool = False, mode: str | None = None,
    ) -> None:
        """Hold a temperature, or a temperature type by name, for a while; None for both goes back to
        the schedule."""
        rcfg = self.config.rooms[room_id][0]  # KeyError for an unknown room
        state = self.room_states.get(room_id, RoomState())
        now = self._now()
        if mode is not None:
            if mode not in self.config.params.house_temps or mode in ("boost", "frost"):
                raise ValueError(f"there is no temperature type called {mode!r}")
            temperature = resolve_temp(rcfg, self.config.params, mode, Context.HOME)
        if temperature is None:
            self.room_states[room_id] = replace(clear_override(state), off=False)
            msg = f"{rcfg.name}: {who} returned to the schedule"
        else:
            self._not_paused(now)
            temp = check_temp(rcfg, temperature)
            if until_next:
                change = self.next_change(room_id, now)
                minutes = MAX_OVERRIDE_MINUTES if change is None else max(5.0, min(change, MAX_OVERRIDE_MINUTES))
            if not 5 <= minutes <= MAX_OVERRIDE_MINUTES:
                raise ValueError(f"duration must be between 5 and {MAX_OVERRIDE_MINUTES} minutes")
            self.room_states[room_id] = start_override(state, temp, minutes, now, mode)
            what = f"{mode} ({temp:g}°C)" if mode else f"{temp:g}°C"
            msg = f"{rcfg.name}: {who} set {what} for {minutes:.0f} min"
        shown = self.decisions.get(room_id)
        delta = {"delta": round(temp - shown.setpoint, 1)} if temperature is not None and shown else {}
        self._log(Event(now, EventKind.DECISION, msg, room_id, "manual", delta))
        await self.async_refresh()

    async def async_house_mode(self, mode: str, until=None, who: str = "a card") -> None:
        """Switch the house to a mode (by id or name), optionally until a time, or back to the schedule."""
        now = self._now()
        mode_id = self.find_mode(mode)
        new = set_mode(self.house, mode_id, until, now)
        self._change_house(new)
        if mode_id == SCHEDULE:
            for rid, state in list(self.room_states.items()):
                self.room_states[rid] = replace(state, off=False)
        back = f" until {until:%a %d %b %H:%M}" if until else ""
        self._log(Event(now, EventKind.DECISION, f"House: {who} set {self.mode_name(mode_id)}{back}", None, "house", {}))
        await self.async_refresh()
        await self._save(force=True)

    def paused(self, now) -> bool:
        return self.house.paused_until is not None and now < self.house.paused_until

    def _not_paused(self, now) -> None:
        if self.paused(now):
            raise ValueError(f"heating is off until {self.house.paused_until:%a %H:%M}: resume it first")

    async def async_pause(self, minutes: float, who: str = "a card") -> None:
        """All heating off (frost protection) for a while. Boosts and temporary settings are dropped."""
        now = self._now()
        self.house = pause(self.house, minutes, now)
        for rid, state in list(self.room_states.items()):
            self.room_states[rid] = replace(clear_override(state), boost_until=None)
        self._log(Event(now, EventKind.DECISION,
                        f"House: {who} turned the heating off until {self.house.paused_until:%a %d %b %H:%M}",
                        None, "house", {"minutes": round(minutes)}))
        await self.async_refresh()
        await self._save(force=True)

    async def async_resume_heating(self, who: str = "a card") -> None:
        if self.house.paused_until is None:
            return
        self.house = resume(self.house)
        self._log(Event(self._now(), EventKind.DECISION, f"House: {who} turned the heating back on", None, "house", {}))
        await self.async_refresh()
        await self._save(force=True)

    def find_mode(self, mode: str) -> str:
        wanted = str(mode).strip().lower()
        if wanted == SCHEDULE:
            return SCHEDULE
        for m in self.config.house_modes:
            if wanted in (m["id"].lower(), m["name"].lower()):
                return m["id"]
        raise ValueError(f"there is no mode called {mode!r}")

    async def async_book_mode(self, mode: str, start, end, who: str = "a card") -> None:
        now = self._now()
        mode_id = self.find_mode(mode)
        self.house = book(self.house, mode_id, start, end, now)
        self._log(Event(now, EventKind.DECISION,
                        f"House: {who} booked {self.mode_name(mode_id)} from {start:%a %d %b %H:%M} to "
                        f"{end:%a %d %b %H:%M}", None, "house", {}))
        await self.async_refresh()
        await self._save(force=True)

    async def async_cancel_booking(self, booking_id: str, who: str = "a card") -> None:
        self.house = cancel_booking(self.house, booking_id)
        self._log(Event(self._now(), EventKind.DECISION, f"House: {who} cancelled a booking", None, "house", {}))
        await self._save(force=True)
        self._notify()

    async def async_room_off(self, room_ids: list[str], off: bool, who: str = "a card") -> None:
        """Turn rooms off (frost protection) until turned on again."""
        now = self._now()
        for rid in room_ids:
            name = self.config.rooms[rid][0].name  # KeyError for an unknown room
            state = self.room_states.get(rid, RoomState())
            self.room_states[rid] = replace(clear_override(state), boost_until=None, off=off)
            self._log(Event(now, EventKind.DECISION, f"{name}: {who} turned it {'off' if off else 'on'}",
                            rid, "manual", {}))
        await self.async_refresh()

    async def async_advance(self, room_id: str, who: str = "a card") -> None:
        """Start the next scheduled setting now, until the one after it. Again to cancel."""
        rcfg = self.config.rooms[room_id][0]  # KeyError for an unknown room
        state = self.room_states.get(room_id, RoomState())
        now = self._now()
        if state.override_advance and state.override_until and state.override_until > now:
            self.room_states[room_id] = clear_override(state)
            msg = f"{rcfg.name}: {who} cancelled advance"
        else:
            self._not_paused(now)
            found = self.advance_setting(room_id, now)
            if found is None:
                raise ValueError("nothing different is scheduled before the end of tomorrow")
            target, until = found
            mode = target if isinstance(target, str) else None
            temp = resolve_temp(rcfg, self.config.params, mode, Context.HOME) if mode else target
            if rcfg.max_temp is not None:
                temp = min(temp, rcfg.max_temp)
            minutes = MAX_OVERRIDE_MINUTES if until is None else max(5.0, min(until, MAX_OVERRIDE_MINUTES))
            self.room_states[room_id] = start_override(state, temp, minutes, now, mode, advance=True)
            msg = f"{rcfg.name}: {who} advanced to {mode or f'{temp:g}°C'} for {minutes:.0f} min"
        self._log(Event(now, EventKind.DECISION, msg, room_id, "manual", {}))
        await self.async_refresh()

    async def async_edit_room(
        self, room_id: str, *, levels: dict | None = None, ranges: dict | None = None, who: str = "a card"
    ) -> None:
        """Change a room's temperatures or times in place (nothing about what is read or driven changes)."""
        raw = edit_room(config_to_dict(self.config), room_id, levels=levels, ranges=ranges)
        self._replace_config(raw)
        parts = []
        if levels:
            parts.append(", ".join(f"{k} {v:g}°C" for k, v in levels.items()))
        if ranges:
            parts.append("times for " + ", ".join(ranges))
        name = self.config.rooms[room_id][0].name
        self._log(Event(self._now(), EventKind.DECISION, f"{name}: {who} changed {'; '.join(parts)}", room_id, "config", {}))
        await self.storage.async_save_config()
        await self.async_refresh()

    def _next_step(self, rcfg, now) -> dict[str, Any] | None:
        """The next different temperature in the times, looking up to a week ahead."""
        mode = effective(self.config.house_modes, self.mode_id)
        context = mode.context if mode else Context.HOME
        hub = self.config.params
        today_bh, tomorrow_bh, yesterday_bh = self._bank_holidays(now)
        known = {-1: yesterday_bh, 0: today_bh, 1: tomorrow_bh}
        minute = now.hour * 60 + now.minute
        current = None
        for ahead in range(8):
            d = now.date() + timedelta(days=ahead)
            bh = [known.get(n, self._bh_cache.get(now.date() + timedelta(days=n), False))
                  for n in (ahead - 1, ahead, ahead + 1)]
            for start, value, name in day_plan(rcfg, hub, d, bh[1], bh[0], bh[2]):
                if name:
                    value = resolve_temp(rcfg, hub, name, context)
                if rcfg.max_temp is not None:
                    value = min(value, rcfg.max_temp)
                if ahead == 0 and start <= minute:
                    current = value
                elif value != current:
                    return {"days": ahead, "weekday": d.weekday(), "minute": start, "temp": value}
        return None

    def _card_room(self, rid: str, now, user_id: str | None, is_admin: bool) -> dict[str, Any]:
        _original, _b = self.config.rooms[rid]
        rcfg = self.room_config(rid)
        hub = self.config.params
        st = self.room_states.get(rid)
        can = self.can(user_id, is_admin, rid)
        bank_holiday = self._bh_cache.get(now.date())
        if bank_holiday is None:
            bank_holiday = now.weekday() < 5 and not self._is_on(self.config.hub.workday_entity, True)

        def temp(target) -> float:
            value = resolve_temp(rcfg, hub, target, Context.HOME) if isinstance(target, str) else target
            return value if rcfg.max_temp is None else min(value, rcfg.max_temp)

        change = self.next_change(rid, now)
        plan = day_plan(rcfg, hub, now.date(), bank_holiday, self._bh_cache.get(now.date() - timedelta(days=1), False),
                        self._bh_cache.get(now.date() + timedelta(days=1), False))
        minute = now.hour * 60 + now.minute
        out = {
            "next_change": None if change is None else (now + timedelta(minutes=change)).isoformat(),
            "type": [row for row in plan if row[0] <= minute][-1][2],
            "skip_dates": [d.isoformat() for d in rcfg.skip_dates if d >= now.date()],
            "group": next((g["name"] for g in self.config.groups if g["id"] == _b.group), None),
            "group_id": _b.group,
            "can": sorted(can),
            "min_temp": rcfg.min_temp,
            "max_temp": rcfg.max_temp,
            "comfort": temp("comfort"),
            "eco": temp("eco"),
            "plan": [[s.start, temp(s.target)] for s in day_steps(rcfg, hub, now.date(), bank_holiday)],
            "next_step": self._next_step(rcfg, now),
            "off": bool(st and st.off),
            "override_temp": st.override_temp if st else None,
            "override_until": st.override_until.isoformat() if st and st.override_until else None,
            "override_mode": st.override_mode if st else None,
            "advanced": bool(st and st.override_advance and st.override_until),
            "types": [{"name": n, "temp": temp(n)} for n in hub.house_temps if n not in ("boost", "frost")],
        }
        upcoming = self.advance_setting(rid, now)
        out["advance_to"] = None if upcoming is None else {
            "name": upcoming[0] if isinstance(upcoming[0], str) else None, "temp": temp(upcoming[0])}
        if "times" in can:
            out["ranges"] = ranges_to_dict(_original.ranges)  # the times being edited are the normal ones
            out["own_bank_holiday"] = (_original.bank_holiday_follows or hub.bank_holiday_follows) == "own"
        return out

    def boiler_runs(self, now) -> list[tuple[int, int]]:
        """Today's on times of the real boiler switch."""
        midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
        on_since = self._actual.on_since if self.actual_boiler_on else None
        return on_intervals(self.events.query(since=midnight - timedelta(days=1)), midnight, now, on_since)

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
                    "ready": self.ready_line(rid, now),
                    "low": self.lows.get(rid),
                    "id": rid,
                    "name": rcfg.name,
                    "room_mode": b.mode,
                    "current": d.numbers.get("current") if d else None,
                    "source": self.source_label(rid),
                    "setpoint": d.setpoint if d else None,
                    "mode": d.mode.value if d else None,
                    "demand": d.demand if d else False,
                    "valve_pct": round(d.valve_pct, 1) if d else None,
                    "reason": d.reason if d else None,
                    "house_mode_name": self.mode_name(self.mode_id),
                    "message": d.message if d else None,
                    "boost_until": st.boost_until.isoformat() if st and st.boost_until else None,
                    "safety": "; ".join(
                        ([d.numbers["safety"]] if d and d.numbers.get("safety") else []) + self.health.problems(rid)
                        + self.low_batteries(rid)) or None,
                }
            )
        ha_floors, area_floor = self.floor_source()
        order = arrange([(rid, b.area_id, b.floor) for rid, (_c, b) in self.config.rooms.items()],
                        self.config.floors, ha_floors, area_floor)
        by_id = {r["id"]: r for r in rooms}
        rooms = [{**by_id[rid], "floor": floor} for rid, floor in order]
        ctx = next(iter(self.decisions.values())).context.value if self.decisions else "home"
        return {
            "admin": admin,
            "hub": {
                "mode": self.config.hub.mode,
                "context": ctx,
                "boiler_would_fire": self.boiler_would_fire,
                "actual_boiler_on": self.actual_boiler_on,
                "boiler_runs": self.boiler_runs(now),
                "suggestion": self.last_suggestion,
                "boost_minutes": self.config.params.boost_hold_minutes,
                "house_mode": self.mode_id,
                "house_mode_name": self.mode_name(self.mode_id),
                "mode_until": self.house.until.isoformat() if self.house.until else None,
                "paused_until": self.house.paused_until.isoformat() if self.paused(self._now()) else None,
                "can_pause": self.may_mode(user_id, is_admin, "off"),
                "card_lock": self.cards_locked,
                "house_modes": [{"id": SCHEDULE, "name": "Schedule", "can": self.may_mode(user_id, is_admin, SCHEDULE)},
                                *({"id": m["id"], "name": m["name"], "can": self.may_mode(user_id, is_admin, m["id"])}
                                  for m in self.config.house_modes)],
                "bookings": [{**b.to_dict(), "name": self.mode_name(b.mode)} for b in self.house.bookings],
                "today": day.to_dict() if day else None,
                "litres_today": self.litres_today(),
                "outdoor": self.outdoor,
                "time": now.isoformat(),
                "last_refresh": self.last_refresh.isoformat() if self.last_refresh else None,
            },
            "groups": [{"id": g["id"], "name": g["name"]} for g in self.config.groups],
            "rooms": rooms,
            "modes": [m for m in self.config.params.house_temps if m != "boost"],
        }
