"""Coordinator parts that look after the hardware: radiator dials and child locks, the valve exercise,
the boiler switch, valve batteries and the smoothed outdoor temperature. Writes go through the guard."""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta

from .engine.care import Dial, SETTLE_S, exercise_due, smooth, told, wanted_temperature, watch_dial
from .engine.models import Event, EventKind
from .engine.room import RoomState, start_override

SWITCH_FAULT_S = 120  # a boiler switch that has not done as asked, or not reported, for this long
LOCK_RETRY = timedelta(minutes=5)
LOCK_SETTLE = timedelta(minutes=1)
LOCK_NAMES = {"dials": "radiator dials", "cards": "changes from cards"}
OPEN_ENOUGH = 50.0  # an opening that counts as the valve having moved


class CareMixin:
    def _init_care(self, runtime: dict) -> None:
        self._dials: dict[tuple[str, str], Dial] = {}
        self._locked: set[str] = set(runtime.get("locked", []))  # child locks Tempera turned on
        self._lock_tried: dict[tuple[str, bool], datetime] = {}
        # the two house-wide lock switches: name -> when it ends (None: until switched off)
        self.locks: dict[str, datetime | None] = {
            name: datetime.fromisoformat(saved["until"]) if saved.get("until") else None
            for name, saved in runtime.get("locks", {}).items()
        }
        self._last_open = {k: datetime.fromisoformat(v) for k, v in runtime.get("valve_open", {}).items()}
        self._exercising: dict[str, datetime] = {}
        self._switch_command: list | None = None  # [wanted on, since, seen done]
        self._switch_gone_since: datetime | None = None
        self.switch_fault: str | None = None
        saved = runtime.get("outdoor_smoothed")
        self.outdoor_smoothed: float | None = saved[0] if saved else None
        self._smoothed_at = datetime.fromisoformat(saved[1]) if saved else None
        # entity id of the radiator valve -> (child lock switch, battery sensor); set by the integration setup
        self.trv_extras = lambda climate_id: (None, None)

    def _care_runtime(self) -> dict:
        return {
            "locks": {name: {"until": until.isoformat() if until else None} for name, until in self.locks.items()},
            "locked": sorted(self._locked),
            "valve_open": {k: v.isoformat() for k, v in self._last_open.items()},
            "outdoor_smoothed": None if self.outdoor_smoothed is None or self._smoothed_at is None
            else [round(self.outdoor_smoothed, 3), self._smoothed_at.isoformat()],
        }

    # ------------------------------------------------------------ outdoor temperature

    def _smooth_outdoor(self, outdoor: float, now: datetime) -> float:
        minutes = (now - self._smoothed_at).total_seconds() / 60.0 if self._smoothed_at else 0.0
        self.outdoor_smoothed = smooth(self.outdoor_smoothed, outdoor, minutes,
                                       self.config.params.cutout_smoothing_hours)
        self._smoothed_at = now
        return self.outdoor_smoothed

    # ------------------------------------------------------------ radiator dials and child locks

    @property
    def dials_locked(self) -> bool:
        return "dials" in self.locks

    @property
    def cards_locked(self) -> bool:
        return "cards" in self.locks

    async def async_lock(self, on: bool, which: tuple[str, ...], who: str = "a switch") -> None:
        """Lock or unlock radiator dials ("dials"), changes from cards ("cards") or both. With `lock_hours`
        set, a lock ends by itself."""
        now = self._now()
        hours = self.config.driver.lock_hours
        until = now + timedelta(hours=hours) if on and hours > 0 else None
        for name in which:
            if on:
                self.locks[name] = until
            else:
                self.locks.pop(name, None)
        if "dials" in which:
            self._lock_tried.clear()  # act now, even just after the last change
        ends = f" until {until:%H:%M}" if until else ""
        what = " and ".join(LOCK_NAMES[name] for name in which)
        self._log(Event(now, EventKind.LOCK, f"{what.capitalize()} {'locked' if on else 'unlocked'} by {who}{ends}",
                        None, "lock", {}))
        await self.async_refresh()
        await self._save(force=True)

    def _expire_locks(self, now: datetime) -> None:
        for name, until in list(self.locks.items()):
            if until and now >= until:
                del self.locks[name]
                if name == "dials":
                    self._lock_tried.clear()
                self._log(Event(now, EventKind.LOCK, f"{LOCK_NAMES[name].capitalize()} unlocked: the time was up",
                                None, "lock", {}))

    def _forget_dials(self) -> None:
        """Take the next reading of every dial as the starting point, keeping what was sent."""
        self._dials = {k: Dial(None, d.sent) for k, d in self._dials.items()}

    def _watch_dials(self, now: datetime, settling: bool) -> None:
        """A radiator turned by hand holds the room there until its next scheduled change."""
        for rid, (rcfg, b) in self.config.rooms.items():
            driven = rcfg.dial == "follow" and not self.dials_locked and self.guard.allowed(rid)
            for trv in b.trvs:
                key = (rid, trv.climate_id)
                if not driven:
                    self._dials.pop(key, None)
                    continue
                st = self._state(trv.climate_id)
                reported = st.attributes.get("temperature") if st and st.state == "heat" else None
                if not isinstance(reported, (int, float)):
                    reported = None
                if settling:  # just started: what arrives now is the valves catching up, not a person
                    self._dials[key] = Dial(reported, self._dials.get(key, Dial()).sent)
                    continue
                self._dials[key], turned = watch_dial(self._dials.get(key, Dial()), reported, now)
                if self._dials[key].pending is not None:
                    self._soon(SETTLE_S + 1)
                if turned:
                    self._dial_turned(now, rid, rcfg, trv, *turned)

    def _dial_turned(self, now, rid: str, rcfg, trv, before: float, after: float) -> None:
        shown = self.decisions.get(rid)
        state = self.room_states.get(rid, RoomState())
        if shown is None or state.off or self.paused(now):
            return  # the next write puts the valve back
        setpoint = state.override_temp if state.override_until and state.override_temp is not None else shown.setpoint
        temp = wanted_temperature(before, after, setpoint)
        temp = max(temp, rcfg.min_temp) if rcfg.min_temp is not None else temp
        temp = min(temp, rcfg.max_temp) if rcfg.max_temp is not None else temp
        change = self.next_change(rid, now)
        minutes = 24 * 60.0 if change is None else max(5.0, min(change, 24 * 60.0))
        self.room_states[rid] = start_override(state, temp, minutes, now, None)
        self._trv_state.pop((rid, trv.climate_id), None)  # send the new setting at once
        self._log(Event(now, EventKind.DECISION, f"{rcfg.name}: radiator dial set {temp:g}°C for {minutes:.0f} min",
                        rid, "manual", {"delta": round(temp - shown.setpoint, 1)}))

    def _dial_pending(self, rid: str, climate_id: str) -> bool:
        dial = self._dials.get((rid, climate_id))
        return dial is not None and dial.pending is not None

    def _dial_told(self, rid: str, calls, now: datetime) -> None:
        for c in calls:
            if c.service == "set_temperature":
                key = (rid, c.data.get("entity_id"))
                if key in self._dials:
                    self._dials[key] = told(self._dials[key], float(c.data["temperature"]), now)

    async def _child_locks(self, now: datetime) -> None:
        """Turn on the valve's child lock where the room asks for it, and undo only our own."""
        for rid, (rcfg, b) in self.config.rooms.items():
            if not self.guard.allowed(rid):
                continue
            for trv in b.trvs:
                lock = self.trv_extras(trv.climate_id)[0]
                st = self._state(lock) if lock else None
                if st is None or st.state not in ("on", "off"):
                    continue
                want = self.dials_locked or rcfg.dial == "lock"
                if not want and lock not in self._locked:
                    continue
                asked_on = self._lock_tried.get((lock, True))
                # a lock only just asked for may not show yet, so it is still sent the unlock
                in_flight = not want and asked_on is not None and now - asked_on < LOCK_SETTLE
                if st.state == ("on" if want else "off") and not in_flight:
                    if not want:
                        self._locked.discard(lock)
                    continue
                tried = self._lock_tried.get((lock, want))
                if tried is not None and now - tried < LOCK_RETRY:
                    continue
                self._lock_tried[(lock, want)] = now
                if want:
                    self._locked.add(lock)
                await self.guard.call("switch", "turn_on" if want else "turn_off", {"entity_id": lock},
                                      room=rid, reason="child lock")

    # ------------------------------------------------------------ valve exercise

    def _exercise_valves(self, now: datetime) -> None:
        """Open a long idle radiator for a few minutes while the boiler is off, so that its pin stays free."""
        settings = self.config.driver
        boiler_on = self.boiler_state.on or self.actual_boiler_on is True
        for rid, d in list(self.decisions.items()):
            rcfg, b = self.config.rooms[rid]
            numbers = [t.opening_number for t in b.trvs if t.opening_number]
            if not numbers or not self.guard.allowed(rid):
                self._exercising.pop(rid, None)
                continue
            started = self._exercising.get(rid)
            if started is None:
                for n in numbers:
                    if (self._num(n) or 0.0) >= OPEN_ENOUGH:
                        self._last_open[n] = now
                    self._last_open.setdefault(n, now)
                due = any(exercise_due(self._last_open[n], now, settings.exercise_days, settings.exercise_hour)
                          for n in numbers)
                if not due or d.demand or d.valve_pct > 0 or boiler_on:
                    continue
                started = self._exercising[rid] = now
                self._log(Event(now, EventKind.DECISION, f"{rcfg.name}: exercising the radiator valve(s)",
                                rid, "exercise", {}))
            if d.demand or boiler_on or now - started >= timedelta(minutes=settings.exercise_minutes):
                del self._exercising[rid]
                for n in numbers:
                    self._last_open[n] = now
                continue
            self.decisions[rid] = replace(d, valve_pct=100.0, numbers={**d.numbers, "exercise": True})

    # ------------------------------------------------------------ boiler switch and batteries

    def _switch_asked(self, on: bool, now: datetime) -> None:
        last = self._switch_command
        if last is None or last[0] != on or (last[2] and self.actual_boiler_on is not on):
            self._switch_command = [on, now, False]

    def _check_switch(self, now: datetime) -> None:
        switch = self.config.boiler.switch_entity
        fault = None
        if switch and self.config.hub.mode == "active":
            actual = self.actual_boiler_on
            if actual is None:
                self._switch_gone_since = self._switch_gone_since or now
                if (now - self._switch_gone_since).total_seconds() >= SWITCH_FAULT_S:
                    fault = f"The boiler switch {switch} is unavailable"
            else:
                self._switch_gone_since = None
                asked = self._switch_command
                if asked and actual is asked[0]:
                    asked[2] = True
                elif asked and not asked[2] and (now - asked[1]).total_seconds() >= SWITCH_FAULT_S:
                    fault = f"The boiler switch has not turned {'on' if asked[0] else 'off'} as asked"
        else:
            self._switch_gone_since = self._switch_command = None
        if fault and fault != self.switch_fault:
            self._log(Event(now, EventKind.ERROR, fault, None, "boiler_switch", {}))
        self.switch_fault = fault

    def low_batteries(self, room_id: str | None = None) -> list[str]:
        out = []
        limit = self.config.health.battery_low_pct
        for rid, (rcfg, b) in self.config.rooms.items():
            if room_id not in (None, rid):
                continue
            for trv in b.trvs:
                sensor = self.trv_extras(trv.climate_id)[1]
                value = self._num(sensor) if sensor else None
                if value is not None and value <= limit:
                    st = self._state(trv.climate_id)
                    name = (st.attributes.get("friendly_name") if st else None) or "radiator valve"
                    out.append(f"{rcfg.name}: {name} battery is low ({value:.0f}%)")
        return out
