"""Type and range checks for numbers in the settings. Pure.

Every route that loads settings goes through `config_from_dict`, which calls these, so text where a
number belongs, or a silly value, is refused when it is saved instead of breaking a refresh later."""
from __future__ import annotations

import copy
import math
from typing import Any

# key: (lowest, highest)
BOILER = {
    "activation_threshold": (1, 100), "start_delay_s": (0, 3600), "min_run_min": (0, 240),
    "min_gap_min": (0, 240), "keep_alive_s": (30, 86400), "heartbeat_timeout_s": (120, 86400),
    "min_valve_pct": (0, 100), "short_run_min": (0, 240), "offline_cutoff_min": (0, 240),
}
DRIVER = {
    "resend_seconds": (0, 86400), "setpoint_tolerance": (0, 5), "exercise_days": (0, 365),
    "exercise_minutes": (1, 60), "exercise_hour": (0, 23), "lock_hours": (0, 168),
}
PARAMS = {
    "coast_minutes": (0, 1440), "coast_outdoor_temp": (-30, 40), "trickle_target": (4, 30),
    "trickle_lead_minutes": (0, 1440), "trickle_hysteresis": (0, 5), "holiday_return_margin": (0, 10),
    "holiday_return_max_hours": (0, 168), "holiday_return_grace_minutes": (0, 1440),
    "preheat_cap_minutes": (0, 1440), "preheat_horizon_minutes": (0, 1440), "cold_outdoor_below": (-30, 30),
    "cold_multiplier": (0, 10), "unknown_temp_lead_minutes": (0, 1440), "boost_hold_minutes": (1, 1440),
    "cutout_margin": (-30, 30), "cutout_smoothing_hours": (0, 168),
    "forecast_skip_preheat_high": (-30, 50), "team_window_minutes": (0, 1440),
}
ROOM = {
    "minutes_per_degree": (0, 1440), "dead_time_minutes": (0, 1440), "presence_on_delay_min": (0, 1440),
    "presence_off_delay_min": (0, 1440), "long_absence_temp": (0, 35), "min_temp": (0, 35),
    "max_temp": (0, 35), "tolerance_lower": (0, 10), "tolerance_upper": (0, 10), "coast_margin": (0, 10),
    "coef_int": (0, 100), "coef_ext": (0, 100), "call_open_pct": (0, 100), "min_open_pct": (0, 100),
    "window_open_delay_min": (0, 1440), "window_close_delay_min": (0, 1440), "default_on_percent": (0, 100),
    "mpd_per_outdoor_deg": (-1000, 1000), "cooling_rate": (0, 100),
}
# None is a meaning of its own for these ("not set"); for the rest it means "leave the default"
WHOLE = ("activation_threshold", "exercise_days", "exercise_hour")


def check_numbers(where: str, raw: dict[str, Any], table: dict[str, tuple[float, float]]) -> None:
    for key, (low, high) in table.items():
        value = raw.get(key)
        if value is None:
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError(f"{where}{key} must be a number, not {value!r}")
        if not low <= value <= high:
            raise ValueError(f"{where}{key} must be between {low:g} and {high:g}, not {value:g}")
        if key in WHOLE and value != int(value):
            raise ValueError(f"{where}{key} must be a whole number")


def repair(raw: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """For settings already saved (by an older version, say): turn text that reads as a number into one, and
    drop what cannot be used so that its default applies. Returns (settings, what was changed)."""
    out = copy.deepcopy(raw)
    notes: list[str] = []

    def fix(where: str, block: Any, table: dict[str, tuple[float, float]]) -> None:
        if not isinstance(block, dict):
            return
        for key, limits in table.items():
            value = block.get(key)
            if value is None:
                continue
            try:
                check_numbers(where, block, {key: limits})
                continue
            except ValueError as err:
                problem = str(err)
            try:
                number = float(value)
                number = int(number) if number == int(number) else number
                check_numbers(where, {key: number}, {key: limits})
                block[key] = number
            except (TypeError, ValueError, OverflowError):
                del block[key]
            notes.append(problem)

    for name, table in (("params", PARAMS), ("boiler", BOILER), ("driver", DRIVER)):
        fix(f"{name}.", out.get(name), table)
    fix("defaults.", out.get("defaults"), ROOM)
    for block in (*out.get("groups", []), *out.get("rooms", [])):
        if isinstance(block, dict):
            fix(f"{block.get('name', block.get('id'))}: ", block, ROOM)
    return out, notes
