"""Warm-on-time score, the oil comparison and plain-English suggestions. Pure."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from .learning import RoomLearning, _median

DEGREE_DAY_BASE = 15.5  # the usual UK base for heating degree days


def on_time(room: RoomLearning, now: datetime, days: int = 14) -> tuple[int, int]:
    """(times warm when asked, times asked) lately."""
    since = (now - timedelta(days=days)).isoformat()
    rows = [r for r in room.ready if r["t"] >= since]
    return sum(1 for r in rows if r["ok"]), len(rows)


def savings(rollups: dict, outdoor: dict[str, list[float]], today: date, litres_per_hour: float | None,
            days: int = 7) -> dict:
    """The real boiler against what Tempera would have run, over the last whole days, with the weather."""
    used = [today - timedelta(days=i) for i in range(1, days + 1)]
    used = [d for d in used if d in rollups and rollups[d].actual_boiler_run_minutes > 0]
    actual = sum(rollups[d].actual_boiler_run_minutes for d in used)
    would = sum(rollups[d].boiler_run_minutes for d in used)
    degree_days = sum(max(0.0, DEGREE_DAY_BASE - s / n) for d in used
                      for s, n in [outdoor.get(d.isoformat(), [0, 0])] if n)
    litres = (lambda m: round(m / 60 * litres_per_hour, 1)) if litres_per_hour else (lambda m: None)
    return {
        "days": len(used), "actual_minutes": round(actual), "would_minutes": round(would),
        "actual_litres": litres(actual), "would_litres": litres(would),
        "degree_days": round(degree_days, 1),
        "actual_per_degree_day": round(actual / degree_days, 1) if degree_days else None,
        "would_per_degree_day": round(would / degree_days, 1) if degree_days else None,
    }


def suggestions(name: str, room: RoomLearning, changes: list[float], now: datetime) -> list[str]:
    """`changes` are the degrees people moved this room by hand lately (+ warmer, - cooler)."""
    out = []
    for sign, word, action in ((-1, "down", "Lower"), (1, "up", "Raise")):
        count = sum(1 for c in changes if c * sign > 0)
        if count >= 4:
            out.append(f"{name} has been turned {word} by hand {count} times in two weeks. {action} its times or type?")
    week = (now - timedelta(days=7)).isoformat()
    recent = [r["mpd"] for r in room.warm if r["t"] >= week]
    older = [r["mpd"] for r in room.warm if r["t"] < week]
    if len(recent) >= 4 and len(older) >= MIN_OLDER and _median(recent) > 1.3 * _median(older):
        out.append(f"{name} is heating more slowly than it used to. Check the radiator and valve.")
    ok, asked = on_time(room, now)
    if asked >= 5 and ok / asked < 0.7:
        out.append(f"{name} was warm on time {ok} of {asked} times. Apply what has been learned, or choose Comfort first.")
    return out


MIN_OLDER = 6
