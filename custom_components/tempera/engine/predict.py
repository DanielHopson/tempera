"""What a room's day is planned to be, and a simple forecast of its temperature. No Home Assistant imports.

The forecast is deliberately plain: a room loses heat in proportion to how much warmer it is than outside,
and gains a degree every `minutes_per_degree` while heated. It is an estimate for the graphs only and never
drives the heating.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from statistics import median
from typing import Callable

from .history import History
from .room import HubParams, RoomConfig, day_steps, resolve_temp, stay_active, Context

STEP = 15  # minutes between predicted points
DEFAULT_COOLING = 0.03  # share of the indoor-outdoor difference lost per hour
HEAT_STOPS_AT = 0.0


def day_plan(
    cfg: RoomConfig, hub: HubParams, d: date, bank_holiday: bool = False, prev_bank_holiday: bool = False,
    next_bank_holiday: bool = False,
) -> list[list]:
    """[[start minute, temperature, type name or None]] assuming people it follows are home."""
    steps = day_steps(cfg, hub, d, bank_holiday, prev_bank_holiday)
    starts = sorted({s.start for s in steps} | ({720} if cfg.stay_rule else set()))
    out: list[list] = []
    for start in starts:
        step = [s for s in steps if s.start <= start][-1]
        name = step.target if isinstance(step.target, str) else None
        temp = resolve_temp(cfg, hub, name, Context.HOME) if name else float(step.target)
        if cfg.stay_rule is not None:
            when = datetime.combine(d, time(start // 60, start % 60))
            workday = not (bank_holiday and d.weekday() < 5)
            if not stay_active(cfg.stay_rule, when, workday, next_bank_holiday, prev_bank_holiday):
                away = resolve_temp(cfg, hub, cfg.unoccupied_mode.value, Context.HOME)
                if away < temp:
                    temp, name = away, cfg.unoccupied_mode.value
        if cfg.max_temp is not None:
            temp = min(temp, cfg.max_temp)
        if not out or out[-1][1:] != [temp, name]:
            out.append([start, temp, name])
    return out


def plan_at(plan: list[list], minute: float) -> float:
    return [row for row in plan if row[0] <= minute][-1][1]


def learn_cooling(history: History, room_id: str) -> float:
    """The room's heat loss per hour, from hours when it was not asking for heat."""
    rates = []
    for key, day in history.days.items():
        outs = day.get("out", [])
        rows = day.get("rooms", {}).get(room_id, [])
        i = 0
        while i < len(rows):
            start = rows[i]
            j = i
            while j + 1 < len(rows) and not rows[j + 1][3] and rows[j + 1][0] - start[0] <= 60:
                j += 1
            end = rows[j]
            minutes = end[0] - start[0]
            if minutes >= 45 and not start[3] and start[1] is not None and end[1] is not None and outs:
                out = min(outs, key=lambda o: abs(o[0] - start[0]))[1]
                gap = start[1] - out
                if gap >= 4:
                    rates.append((start[1] - end[1]) / gap / (minutes / 60.0))
            i = j + 1
    if len(rates) < 6:
        return DEFAULT_COOLING
    return min(0.2, max(0.005, median(rates)))


def predict(
    temp: float, start: float, end: float, target_at: Callable[[float], float],
    outdoor_at: Callable[[float], float], cooling: float, minutes_per_degree: float,
    tolerance: float = 0.3, heating: bool = False,
) -> list[tuple[float, float, bool]]:
    """(minute, temperature, heating) from `start` to `end`, minutes counted from today's midnight."""
    out = [(start, temp, heating)]
    now = start
    per_degree = max(1.0, minutes_per_degree)
    while now < end:
        step = min(end - now, STEP - (now % STEP))
        goal = target_at(now + step)
        # start early enough for the next rise
        ahead = now + step + STEP
        while ahead <= now + step + 180:
            later = target_at(ahead)
            if later > goal and ahead - now <= (later - temp) * per_degree:
                goal = later
                break
            ahead += STEP
        heating = temp < goal - tolerance or (heating and temp < goal - HEAT_STOPS_AT)
        loss = cooling * (temp - outdoor_at(now)) * step / 60.0
        if heating:
            temp = min(goal, temp + step / per_degree)
        else:
            temp -= loss
        now += step
        out.append((now, round(temp, 2), heating))
    return out


def spans(flags: list[tuple[float, bool]], last: float) -> list[list[float]]:
    """[(minute, on)] -> [[from, to]] while on."""
    out: list[list[float]] = []
    since = None
    for minute, on in flags:
        if on and since is None:
            since = minute
        elif not on and since is not None:
            out.append([since, minute])
            since = None
    if since is not None:
        out.append([since, last])
    return out
