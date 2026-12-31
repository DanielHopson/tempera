"""The coordinator's learning half: watching runs, applying what was learned, and reporting it.

No Home Assistant imports: history is read through `self._get_history`."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from .engine import insights
from .engine.config_io import config_to_dict, full_room_dict
from .engine.learning import (
    MIN_SAMPLES, SETTINGS, RoomLearning, fit, free_gain, limited, proposal, replay,
)
from .engine.models import Event, EventKind

SEED_DAYS = 10  # what Home Assistant normally keeps
SUNNY = ("sunny", "partlycloudy")
UNAVAILABLE_STATES = ("unavailable", "unknown", None, "")


class LearningMixin:
    def _init_learning(self) -> None:
        stored = self.storage.learning
        self.learning: dict[str, RoomLearning] = {
            rid: RoomLearning.from_dict(raw) for rid, raw in stored.get("rooms", {}).items()
            if rid in self.config.rooms
        }
        self.outdoor_days: dict[str, list[float]] = dict(stored.get("outdoor_days", {}))

    def _learning(self, rid: str) -> RoomLearning:
        return self.learning.setdefault(rid, RoomLearning())

    def learning_to_dict(self) -> dict[str, Any]:
        return {"rooms": {rid: r.to_dict() for rid, r in self.learning.items()},
                "outdoor_days": self.outdoor_days}

    # ------------------------------------------------------------ watching

    def _room_heating(self, b, boiler_on: bool | None) -> bool | None:
        """Is heat really going into this room: the boiler on and a valve open."""
        if self.config.boiler.switch_entity and boiler_on is None:
            return None
        if not b.trvs:
            return boiler_on
        valve = self._actual_valve(b)
        if valve is not None:
            open_now = valve > self.config.health.shut_pct
        else:
            actions = [st.attributes.get("hvac_action") for t in b.trvs if (st := self._state(t.climate_id))]
            actions = [a for a in actions if a is not None]
            if not actions:
                return None
            open_now = "heating" in actions
        return open_now and boiler_on is not False

    def _observe_learning(self, now, outdoor: float, rooms: dict) -> None:
        day = self.outdoor_days.setdefault(now.date().isoformat(), [0.0, 0])
        day[0], day[1] = round(day[0] + outdoor, 1), day[1] + 1
        for key in sorted(self.outdoor_days)[:-90]:
            del self.outdoor_days[key]
        for rid, (rcfg, inp, _st) in rooms.items():
            if rcfg.learning == "off":
                continue
            b = self.config.rooms[rid][1]
            room = self._learning(rid)
            reading = self.readings.get(rid)
            temp = reading.value if reading and reading.source in ("thermometer", "valves") else None
            room.observe(now, temp, self._room_heating(b, self.actual_boiler_on), outdoor, inp.window_open)
            d = self.decisions.get(rid)
            if d and d.reason == "paused":
                room.target = None  # a warm time missed while off is not the room being slow
            elif d and d.reason != "unoccupied" and d.numbers.get("scheduled") is not None:
                room.note_target(now, d.numbers["scheduled"], temp)

    def _free_gain(self, rid: str, rcfg, now) -> float:
        entity = self.config.hub.weather_entity
        st = self._state(entity) if entity else None
        if rcfg.learning == "off" or st is None or st.state not in SUNNY or rid not in self.learning:
            return 0.0
        return free_gain(self.learning[rid], now.hour)

    def _forecast_ahead(self, now) -> tuple[float | None, float | None]:
        """(outside temperature in about an hour, today's forecast high)."""
        later = [t for when, t in self.forecast if when >= now + timedelta(hours=1)]
        today = [t for when, t in self.forecast if when.date() == now.date()]
        return (later[0] if later else None), (max(today) if today else None)

    def _loses(self, cooling: float | None) -> dict | None:
        """Degrees an hour a room at 19 degrees loses at the temperature outside now."""
        outdoor = getattr(self, "outdoor", None)
        if not cooling or outdoor is None or outdoor >= 18:
            return None
        return {"per_hour": round(cooling * (19 - outdoor), 2), "outside": outdoor}

    # ------------------------------------------------------------ applying

    def learning_scope(self, scope: str) -> list[str]:
        """Room ids for "all", "room:<id>", "group:<id>" or "floor:<id>"."""
        if scope == "all":
            return list(self.config.rooms)
        kind, _, ident = scope.partition(":")
        if kind == "room" and ident in self.config.rooms:
            return [ident]
        found = next((z[3] for z in self.zones() if z[0] == kind and z[1] == ident), None)
        if found is None:
            raise ValueError(f"nothing called {scope!r}")
        return found

    def _current(self, rid: str) -> dict[str, Any]:
        full = full_room_dict(*self.config.rooms[rid])
        return {k: full.get(k) for k in SETTINGS}

    def _changes(self, rid: str, now) -> dict[str, float]:
        """What Apply would change."""
        current = self._current(rid)
        wanted = proposal(fit(self.learning[rid], now)) if rid in self.learning else {}
        return {k: v for k, v in wanted.items() if current.get(k) is None or abs(current[k] - v) > 1e-9}

    def _write_room(self, raw: dict, rid: str, values: dict) -> None:
        room = next(r for r in raw["rooms"] if r["id"] == rid)
        for key, value in values.items():
            if value is None:
                room.pop(key, None)
            else:
                room[key] = value

    async def _store(self, raw: dict, message: str) -> None:
        self._replace_config(raw)
        self._log(Event(self._now(), EventKind.DECISION, message, None, "learning", {}))
        await self.storage.async_save_config()

    def _apply(self, raw: dict, rid: str, changes: dict, now) -> None:
        own = next(r for r in raw["rooms"] if r["id"] == rid)
        room = self.learning[rid]
        before = {k: own.get(k) for k in changes}
        if room.applied and room.applied["at"][:10] == now.date().isoformat():
            before = {**before, **room.applied["before"]}  # Undo goes back to before today's changes
        room.applied = {"at": now.isoformat(), "before": before}
        self._write_room(raw, rid, changes)

    async def async_apply_learning(self, rids: list[str]) -> list[str]:
        now = self._now()
        raw, done = config_to_dict(self.config), []
        for rid in rids:
            changes = self._changes(rid, now)
            if changes:
                self._apply(raw, rid, changes, now)
                done.append(self.config.rooms[rid][0].name)
        if done:
            await self._store(raw, f"Applied what was learned: {', '.join(done)}")
            await self.async_save_learning()
        return done

    async def async_undo_learning(self, rids: list[str]) -> list[str]:
        raw, done = config_to_dict(self.config), []
        for rid in rids:
            room = self.learning.get(rid)
            if room and room.applied:
                self._write_room(raw, rid, room.applied["before"])
                room.applied = None
                # otherwise Auto would put it straight back
                room.auto_at = self._now().date().isoformat()
                done.append(self.config.rooms[rid][0].name)
        if done:
            await self._store(raw, f"Undid learned settings: {', '.join(done)}")
            await self.async_save_learning()
        return done

    async def async_relearn(self, rids: list[str]) -> list[str]:
        for rid in rids:
            self._learning(rid).relearn(self._now())
        names = [self.config.rooms[r][0].name for r in rids]
        self._log(Event(self._now(), EventKind.DECISION, f"Relearning: {', '.join(names)}", None, "learning", {}))
        await self.async_save_learning()
        return names

    async def async_set_learning_mode(self, rids: list[str], mode: str) -> list[str]:
        if mode not in ("off", "suggest", "auto"):
            raise ValueError("learning is off, suggest or auto")
        raw = config_to_dict(self.config)
        for rid in rids:
            self._write_room(raw, rid, {"learning": mode})
        names = [self.config.rooms[r][0].name for r in rids]
        await self._store(raw, f"Learning set to {mode}: {', '.join(names)}")
        return names

    async def _auto_apply(self, now) -> None:
        today = now.date().isoformat()
        raw, done = None, []
        for rid, room in self.learning.items():
            if rid not in self.config.rooms or self.config.rooms[rid][0].learning != "auto" or room.auto_at == today:
                continue
            changes = self._changes(rid, now)
            if not changes:
                continue
            step = limited(self._current(rid), changes)
            room.auto_at = today
            if step:
                raw = raw or config_to_dict(self.config)
                self._apply(raw, rid, step, now)
                done.append(self.config.rooms[rid][0].name)
        if raw:
            await self._store(raw, f"Learning adjusted {', '.join(done)}")

    async def async_save_learning(self) -> None:
        self.storage.learning = self.learning_to_dict()
        await self.storage.async_save_learning()

    # ------------------------------------------------------------ starting from history

    async def async_seed(self, rids: list[str], days: int = SEED_DAYS) -> dict[str, int]:
        """Learn from what Home Assistant still remembers. Returns warm-ups added per room name."""
        now = self._now()
        hub, switch = self.config.hub, self.config.boiler.switch_entity
        if not hub.outdoor_entity:
            raise ValueError("choose an outside temperature sensor first")
        out: dict[str, int] = {}
        for rid in rids:
            cfg, b = self.config.rooms[rid]
            sensor = b.temp_entities[0] if b.temp_entities else (b.trvs[0].climate_id if b.trvs else None)
            if not sensor or cfg.learning == "off":
                continue
            valves = [t.opening_number for t in b.trvs if t.opening_number]
            climates = [t.climate_id for t in b.trvs]
            wanted = [e for e in (sensor, hub.outdoor_entity, switch, *valves, *climates, *b.window_entities) if e]
            try:
                history = await self._get_history(wanted, now - timedelta(days=days), now)
            except Exception as err:
                raise ValueError(f"Home Assistant's history could not be read: {err}") from err
            rows = self._history_rows(history, now - timedelta(days=days), now, sensor, b, valves, climates)
            out[cfg.name] = replay(self._learning(rid), rows)
        self._log(Event(now, EventKind.DECISION, "Learned from past history: " + (", ".join(
            f"{n} {c} warm-ups" for n, c in out.items()) or "nothing usable"), None, "learning", {}))
        await self.async_save_learning()
        return out

    def _history_rows(self, history: dict, start: datetime, end: datetime, sensor: str, b, valves, climates):
        """Readings every five minutes, each the latest value at that moment."""
        hub, switch = self.config.hub, self.config.boiler.switch_entity
        at_index: dict[str, int] = {}
        latest: dict[str, tuple[Any, dict]] = {}

        def value(entity):
            return latest.get(entity, (None, {}))

        def number(entity, attribute=None):
            state, attrs = value(entity)
            raw = attrs.get(attribute) if attribute else state
            try:
                return float(raw) if state not in UNAVAILABLE_STATES else None
            except (TypeError, ValueError):
                return None

        rows, at = [], start
        while at <= end:
            for entity, changes in history.items():
                i = at_index.get(entity, 0)
                while i < len(changes) and changes[i][0] <= at:
                    latest[entity] = (changes[i][1], changes[i][2])
                    i += 1
                at_index[entity] = i
            temp = number(sensor, "current_temperature" if sensor.startswith("climate.") else None)
            outdoor = number(hub.outdoor_entity,
                             "temperature" if hub.outdoor_entity.startswith("weather.") else None)
            boiler = value(switch)[0] if switch else None
            boiler_on = None if boiler in UNAVAILABLE_STATES else boiler == "on"
            if not b.trvs:
                heating = boiler_on
            else:
                openings = [v for v in (number(n) for n in valves) if v is not None]
                actions = [a for a in (value(c)[1].get("hvac_action") for c in climates) if a is not None]
                open_now = max(openings) > self.config.health.shut_pct if openings else (
                    "heating" in actions if actions else None)
                heating = None if open_now is None or (switch and boiler_on is None) else open_now and boiler_on is not False
            window = any(value(w)[0] == "on" for w in b.window_entities)
            rows.append((at, temp, heating, outdoor, window))
            at += timedelta(minutes=5)
        return rows

    # ------------------------------------------------------------ reporting

    def ready_line(self, rid: str, now) -> str | None:
        """ "Ready by 07:00, heating starts about 06:15" for the next time the room warms up."""
        d = self.decisions.get(rid)
        if not d:
            return None
        rise, lead = d.numbers.get("rise_minutes"), d.numbers.get("rise_lead_minutes")
        if rise is None or lead is None:
            return None
        ready = now + timedelta(minutes=rise)
        if lead <= 0:
            return f"Ready by {ready:%H:%M}, no extra heating needed"
        return f"Ready by {ready:%H:%M}, heating starts about {ready - timedelta(minutes=lead):%H:%M}"

    def learning_report(self) -> dict[str, Any]:
        now = self._now()
        since = now - timedelta(days=14)
        changes: dict[str, list[float]] = {}
        for e in self.events.query(since=since):
            if e.room and "delta" in e.data:
                changes.setdefault(e.room, []).append(e.data["delta"])
        rooms, notes = [], []
        for rid, (cfg, _b) in self.config.rooms.items():
            room = self.learning.get(rid, RoomLearning())
            f = fit(room, now)
            ok, asked = insights.on_time(room, now)
            current = self._current(rid)
            rooms.append({
                "id": rid, "name": cfg.name, "mode": cfg.learning, "warm_ups": f.samples, "needed": MIN_SAMPLES,
                "confidence": f.confidence, "current": current,
                "proposed": self._changes(rid, now),
                "rates": [] if f.minutes_per_degree is None else
                         [[o, round(f.mpd_at(o))] for o in (0, 5, 10, 15)],
                "delay": f.delay, "overshoot": f.overshoot, "cooling": f.cooling,
                "loses": self._loses(f.cooling),
                "on_time": [ok, asked], "can_undo": bool(room.applied),
            })
            notes += insights.suggestions(cfg.name, room, changes.get(rid, []), now)
        return {
            "rooms": rooms, "suggestions": notes,
            "zones": [{"kind": k, "id": i, "name": n, "rooms": r} for k, i, n, r in self.zones()],
            "savings": insights.savings(self.rollups.days, self.outdoor_days, now.date(),
                                        self.config.hub.oil_litres_per_hour),
            "observe": self.config.hub.mode != "active",
        }
