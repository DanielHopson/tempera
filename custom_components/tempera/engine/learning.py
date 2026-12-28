"""Learns how each room heats and cools from what really happened. Pure. No Home Assistant.

It only watches: whatever is driving the heating, a stretch with the boiler on and the room's valve open is a
warm-up, and a stretch without is cooling (or free heat from the sun). Each clean stretch is one sample.
Recent samples count for more, and a window opening or a gap in the data throws the stretch away.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from typing import Any

MIN_SAMPLES = 8  # warm-ups before anything is suggested
MAX_SAMPLES = 200  # per room and kind
HALF_LIFE_DAYS = 30.0
MID_OUTDOOR = 7.0  # minutes_per_degree is quoted at this outside temperature
MPD_LIMITS = (5.0, 180.0)
DELAY_LIMIT = 60.0
OVERSHOOT_LIMIT = 0.5
SLOPE_LIMIT = -6.0  # minutes per degree, per degree colder outside
MERGE_MIN = 10.0  # a shorter pause in heating is the same warm-up (valves and boiler cycle)
SETTLE_MIN = 45.0  # how long to watch for overshoot
GAP_MIN = 30.0  # a longer hole in the data ends the stretch
AUTO_STEP = 0.10  # the most an automatic change moves a setting in a day


def clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def _iso(v: datetime | None) -> str | None:
    return v.isoformat() if v else None


def _dt(v: str | None) -> datetime | None:
    return datetime.fromisoformat(v) if v else None


@dataclass
class Stretch:
    """The stretch of heating or cooling being watched right now."""

    phase: str = "idle"  # idle | heating | settling
    at: datetime | None = None  # start of heating, or the cooling anchor
    temp: float | None = None
    first_at: datetime | None = None  # when the room first started to rise
    first_temp: float | None = None
    off_at: datetime | None = None
    off_temp: float | None = None
    peak: float | None = None
    out_sum: float = 0.0
    out_n: int = 0
    last: datetime | None = None

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        for k in ("at", "first_at", "off_at", "last"):
            d[k] = _iso(d[k])
        return d

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "Stretch":
        d = dict(raw)
        for k in ("at", "first_at", "off_at", "last"):
            d[k] = _dt(d.get(k))
        return cls(**d)


def _minutes(a: datetime, b: datetime) -> float:
    return (b - a).total_seconds() / 60.0


@dataclass
class RoomLearning:
    warm: list[dict] = field(default_factory=list)  # {t, out, mpd, delay, over}
    cool: list[dict] = field(default_factory=list)  # {t, k}: share of the indoor-outdoor gap lost per hour
    gain: list[dict] = field(default_factory=list)  # {t, hour, rate}: rise per hour with no heating
    ready: list[dict] = field(default_factory=list)  # {t, ok}: warm on time
    stretch: Stretch = field(default_factory=Stretch)
    since: datetime | None = None  # samples before this were thrown away by Relearn
    target: float | None = None  # the scheduled temperature last seen
    applied: dict | None = None  # what Apply changed, for Undo: {"at", "before": {...}}
    auto_at: str | None = None  # date of the last automatic change

    def to_dict(self) -> dict[str, Any]:
        return {"warm": self.warm, "cool": self.cool, "gain": self.gain, "ready": self.ready,
                "stretch": self.stretch.to_dict(), "since": _iso(self.since), "target": self.target,
                "applied": self.applied, "auto_at": self.auto_at}

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "RoomLearning":
        return cls(list(raw.get("warm", [])), list(raw.get("cool", [])), list(raw.get("gain", [])),
                   list(raw.get("ready", [])), Stretch.from_dict(raw.get("stretch", {})), _dt(raw.get("since")),
                   raw.get("target"), raw.get("applied"), raw.get("auto_at"))

    def _add(self, rows: list, row: dict) -> None:
        rows.append(row)
        del rows[:-MAX_SAMPLES]

    def relearn(self, now: datetime) -> None:
        self.warm, self.cool, self.gain = [], [], []
        self.stretch, self.since = Stretch(), now

    def note_target(self, now: datetime, target: float, temp: float | None) -> None:
        """When the times ask for more warmth, was the room already there?"""
        before, self.target = self.target, target
        if before is not None and temp is not None and target > before + 0.4:
            self._add(self.ready, {"t": _iso(now), "ok": temp >= target - 0.3})

    def observe(self, now: datetime, temp: float | None, heating: bool | None, outdoor: float | None,
                window_open: bool = False) -> None:
        s = self.stretch
        if temp is None or heating is None or outdoor is None or window_open \
                or (s.last and _minutes(s.last, now) > GAP_MIN):
            self.stretch = Stretch()
            if temp is None or heating is None or outdoor is None or window_open:
                return
            s = self.stretch
        s.last = now

        if s.phase == "settling":
            if heating and _minutes(s.off_at, now) <= MERGE_MIN:
                s.phase = "heating"
            else:
                s.peak = max(s.peak, temp)
                if heating or _minutes(s.off_at, now) >= SETTLE_MIN or temp < s.peak - 0.15:
                    self._finish()
                    s = self.stretch = Stretch(last=now)

        if s.phase == "idle":
            if heating:
                self.stretch = Stretch("heating", now, temp, out_sum=outdoor, out_n=1, last=now)
            else:
                self._cooling(now, temp, outdoor)
            return

        if s.phase == "heating":
            s.out_sum, s.out_n = s.out_sum + outdoor, s.out_n + 1
            if heating:
                if s.first_at is None and temp >= s.temp + 0.1 - 1e-9:
                    s.first_at, s.first_temp = now, temp
            else:
                s.phase, s.off_at, s.off_temp, s.peak = "settling", now, temp, temp

    def _finish(self) -> None:
        s = self.stretch
        if s.first_at is None or s.off_temp - s.first_temp < 0.4 - 1e-9:
            return
        total, climbing = _minutes(s.at, s.off_at), _minutes(s.first_at, s.off_at)
        if not 15 <= total <= 360 or climbing <= 0:
            return
        mpd = climbing / (s.off_temp - s.first_temp)
        if not 3 <= mpd <= 240:
            return
        delay = clamp(_minutes(s.at, s.first_at) - (s.first_temp - s.temp) * mpd, 0.0, DELAY_LIMIT)
        self._add(self.warm, {"t": _iso(s.off_at), "out": round(s.out_sum / s.out_n, 1), "mpd": round(mpd, 1),
                              "delay": round(delay, 1), "over": round(max(0.0, s.peak - s.off_temp), 2)})

    def _cooling(self, now: datetime, temp: float, outdoor: float) -> None:
        s = self.stretch
        if s.at is None:
            s.at, s.temp, s.out_sum, s.out_n = now, temp, outdoor, 1
            return
        s.out_sum, s.out_n = s.out_sum + outdoor, s.out_n + 1
        mins = _minutes(s.at, now)
        change = temp - s.temp
        if mins >= 60 and change >= 0.3:
            self._add(self.gain, {"t": _iso(now), "hour": s.at.hour, "rate": round(change * 60 / mins, 2)})
        elif mins >= 90:
            gap = (s.temp + temp) / 2 - s.out_sum / s.out_n
            if change <= -0.2 and gap >= 3:
                self._add(self.cool, {"t": _iso(now), "k": round(-change * 60 / mins / gap, 5)})
        else:
            return
        s.at, s.temp, s.out_sum, s.out_n = now, temp, outdoor, 1


# ------------------------------------------------------------------ what the samples say


def _weight(row: dict, now: datetime) -> float:
    age = max(0.0, (now - datetime.fromisoformat(row["t"])).total_seconds() / 86400.0)
    return 0.5 ** (age / HALF_LIFE_DAYS)


def _median(values: list[float]) -> float:
    s = sorted(values)
    n = len(s)
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2


def _mean(pairs: list[tuple[float, float]]) -> float:
    return sum(v * w for v, w in pairs) / sum(w for _v, w in pairs)


@dataclass(frozen=True)
class Fit:
    samples: int
    ready: bool
    confidence: str  # none | low | medium | high
    minutes_per_degree: float | None = None  # at MID_OUTDOOR
    per_outdoor_deg: float = 0.0
    delay: float | None = None
    overshoot: float | None = None
    cooling: float | None = None

    def mpd_at(self, outdoor: float) -> float | None:
        if self.minutes_per_degree is None:
            return None
        return clamp(self.minutes_per_degree + self.per_outdoor_deg * (outdoor - MID_OUTDOOR), *MPD_LIMITS)


def fit(room: RoomLearning, now: datetime) -> Fit:
    """A straight line of warm-up time against outside temperature, ignoring wild samples."""
    cooling = _median([r["k"] for r in room.cool]) if len(room.cool) >= 5 else None
    n = len(room.warm)
    if not n:
        return Fit(0, False, "none", cooling=cooling)
    mid = _median([r["mpd"] for r in room.warm])
    rows = [r for r in room.warm if 0.5 * mid <= r["mpd"] <= 2 * mid]
    w = [_weight(r, now) for r in rows]
    x = _mean([(r["out"], k) for r, k in zip(rows, w)])
    y = _mean([(r["mpd"], k) for r, k in zip(rows, w)])
    var = _mean([((r["out"] - x) ** 2, k) for r, k in zip(rows, w)])
    slope = 0.0
    if len(rows) >= MIN_SAMPLES and var >= 6.25:  # outside temperatures varied by about 2.5 degrees
        slope = clamp(_mean([((r["out"] - x) * (r["mpd"] - y), k) for r, k in zip(rows, w)]) / var, SLOPE_LIMIT, 0.0)
    ready = len(rows) >= MIN_SAMPLES
    confidence = "high" if len(rows) >= 25 and slope else "medium" if ready else "low"
    return Fit(
        len(rows), ready, confidence,
        round(clamp(y + slope * (MID_OUTDOOR - x), *MPD_LIMITS), 1), round(slope, 2),
        round(_mean([(r["delay"], k) for r, k in zip(rows, w)])),
        round(min(OVERSHOOT_LIMIT, _median([r["over"] for r in rows])), 1),
        cooling,
    )


def free_gain(room: RoomLearning, hour: int) -> float:
    """Degrees per hour this room tends to warm by itself around this time of day."""
    near = [r["rate"] for r in room.gain if abs(r["hour"] - hour) <= 1]
    return round(min(1.0, _median(near)), 2) if len(near) >= 3 else 0.0


# ------------------------------------------------------------------ applying

SETTINGS = ("minutes_per_degree", "mpd_per_outdoor_deg", "dead_time_minutes", "coast_margin", "cooling_rate")


def proposal(f: Fit) -> dict[str, float]:
    """The room settings the samples point to. Empty until there is enough to go on."""
    if not f.ready:
        return {}
    out = {"minutes_per_degree": round(f.minutes_per_degree), "mpd_per_outdoor_deg": f.per_outdoor_deg,
           "dead_time_minutes": f.delay, "coast_margin": f.overshoot}
    if f.cooling is not None:
        out["cooling_rate"] = round(f.cooling, 4)
    return out


def limited(current: dict[str, float | None], wanted: dict[str, float]) -> dict[str, float]:
    """One day's automatic step from the current settings towards the proposal."""
    floors = {"minutes_per_degree": 1.0, "mpd_per_outdoor_deg": 0.2, "dead_time_minutes": 2.0,
              "coast_margin": 0.1, "cooling_rate": 0.001}
    out = {}
    for key, target in wanted.items():
        now = current.get(key)
        if now is None:
            now = 0.0 if key != "cooling_rate" else target
        step = max(floors[key], abs(now) * AUTO_STEP)
        value = round(clamp(target, now - step, now + step), 4)
        if current.get(key) is None or abs(value - current[key]) > 1e-9:
            out[key] = value
    return out


# ------------------------------------------------------------------ replaying history


def replay(room: RoomLearning, rows: list[tuple[datetime, float | None, bool | None, float | None, bool]]) -> int:
    """Feed past readings (oldest first). Returns how many warm-ups were learned."""
    scratch = RoomLearning()
    for at, temp, heating, outdoor, window in rows:
        if room.since is None or at >= room.since:
            scratch.observe(at, temp, heating, outdoor, window)
    seen = {name: {r["t"][:15] for r in getattr(room, name)} for name in ("warm", "cool", "gain")}
    added = 0
    for name in seen:
        new = [r for r in getattr(scratch, name) if r["t"][:15] not in seen[name]]
        setattr(room, name, sorted(getattr(room, name) + new, key=lambda r: r["t"])[-MAX_SAMPLES:])
        added += len(new) if name == "warm" else 0
    return added
