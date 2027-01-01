# Configuring Tempera from a script or an AI model

All actions are admin only. Call them with `return_response` to get the result.

1. `tempera.get_config` returns `{rev, config, permissions}`.
2. `tempera.update_config` with `dry_run: true` checks a change and returns what it would produce.
3. `tempera.update_config` applies it and reloads Tempera before returning.

## Changes

Same shape as `config`, but `rooms` is an object keyed by room id. Objects merge, lists are replaced,
`null` removes a setting (back to its default). Unknown settings are refused.

| Goal | changes |
| --- | --- |
| Cap a room | `{"rooms": {"lounge": {"max_temp": 21}}}` |
| New times for one day | `{"rooms": {"lounge": {"ranges": {"sat": [["08:00", "22:00", "comfort"]]}}}}` |
| Room's own comfort temperature | `{"rooms": {"office": {"temp_overrides": {"comfort": {"home": 19.5}}}}}` |
| Create a mode | `{"params": {"house_temps": {"Cosy": {"home": 21}}}}` |
| Delete an unused mode | `{"params": {"house_temps": {"Cosy": null}}}` |
| All TRVs must be open before a room calls (or at least n) | `{"rooms": {"lounge": {"min_open_trvs": 0}}}` |
| How far open counts | `{"boiler": {"min_valve_pct": 80}}` |
| Boiler minimum run | `{"boiler": {"min_run_min": 10}}` |
| Heating style | `{"params": {"heating_style": "save"}}` (comfort, balanced, save) |
| Room learning | `{"rooms": {"lounge": {"learning": "auto"}}}` (off, suggest, auto) |
| Fault warning limits | `{"health": {"offline_minutes": 60}, "watchdog": {"stall_minutes": 60}}` |
| Ignore or lock a radiator's own dial | `{"rooms": {"lounge": {"dial": "lock"}}}` (follow, ignore, lock) |
| Lock switches turn off by themselves | `{"driver": {"lock_hours": 4}}` (0: stays on) |
| Valve exercise | `{"driver": {"exercise_days": 0}}` (0: off; also `exercise_minutes`, `exercise_hour`) |
| Low battery warning | `{"health": {"battery_low_pct": 15}}` |
| Warm weather cut-off averaging | `{"params": {"cutout_smoothing_hours": 0}}` |
| Turn off boiler cycling suggestions | `{"antibounce": {"mode": "off"}}` |
| Remove a room | `{"remove_rooms": ["office"]}` |
| Return-from-holiday warm-up | `{"params": {"holiday_return_margin": 1.5, "holiday_return_max_hours": 12, "holiday_return_grace_minutes": 120}}` |

Days: `mon`..`sun`, `bank_holiday`. Setting `mode` to `active` on the hub or a room also needs
`allow_active: true`. `permissions` replaces the whole list:
`{"groups": {"Kids": ["<user id>"]}, "grants": [{"who": "group:Kids", "rooms": ["lounge"], "can": ["boost"]}]}`.

## Quiet sensors

Room settings (or `room_defaults`): `stale_after_min` (240), `stale_trv_after_min` (720),
`quiet_warn_min` (1440). Extra fallback sensors: `"temp_source": {"kind": "thermometer",
"entities": ["sensor.a"], "extra": ["sensor.b"]}`.

## Defaults, groups and repeating days

`room_defaults` holds settings every room uses unless it sets its own. `groups` is a list; a room joins one
with `"group": "<id>"`. A group shares any of `times`, `temperatures`, `presence` and `heating`.
A room's own setting wins over its group, which wins over the house defaults, which win over built-in values.
`get_config` leaves out anything a room takes from those.

```json
{"room_defaults": {"tolerance_lower": 0.4},
 "groups": [{"id": "bedrooms", "name": "Bedrooms", "share": ["times"],
             "settings": {"ranges": {"mon": [["07:00", "08:00", "comfort"]]}}}],
 "rooms": {"spare_room": {"group": "bedrooms"}}}
```

`floors` is an ordered list of `{"id", "name"}`; empty follows Home Assistant's floors. A room's `floor`
is a floor id, `""` for none, or left out to follow its area. Rooms are shown in the order they are listed.

In `update_config`, `floors` replaces the whole list, `room_defaults` merges and `groups` replaces the whole list. Rooms in a deleted group are
released and keep only their own settings.

- A time range may end the next day, for example `["22:00", "01:00", "night"]`.
- `day_mode` (`single`, `weekday_weekend`, `weekday_sat_sun`, `seven`) only changes how the panel shows days.
- `skip_dates` is a list of dates on which a room's times are ignored.
- `stay_rule` limits a room to repeating days: `{"anchor": "2027-01-01", "days": [4, 5, 6], "every_weeks": 2,
  "first_day_evening_only": true, "last_day_morning_only": true, "bank_holidays": true, "skip": [], "extra": []}`.
  Days count from Monday as 0.
- `hub.weather_entity` is optional and only improves the predicted graphs.

## House modes

`house_modes` in the config is the whole list (a patch replaces it). Each mode has `id`, `name`, `base`
("schedule" or another mode's id), optional `context` (home, away, holiday: which temperature column) and
`ignore_presence`, `ready_for_end`, `nobody_home` (one mode only), `entity` (input_boolean, switch or
binary_sensor), `who` ("rooms": can change every room; "everyone"; "admins"; or a list of user ids), `house` (a
setting for everything else) and `floors`, `groups`, `rooms` (id to setting). A setting is
`{"follow": "schedule"}`, `{"target": "frost"}` or `{"ranges": [["07:00", "09:00", "comfort"]], "base": "eco"}`.
Day by day, in the shape of a room's own times: `{"week": {"ranges": {"sat": [["08:00", "22:00", "comfort"]]}, "base": "eco"}}`
(optional `day_mode` and `bank_holiday_follows`).

`tempera.set_house_mode` (admin): `mode` is "schedule" or a mode's id or name, with optional `until` (date and time)
or `days`. Websocket: `tempera/house_mode` (mode, until), `tempera/book_mode` (mode, start, end),
`tempera/cancel_booking` (booking). Bookings may not overlap.

`tempera.correct_boiler_run` (admin): `date`, and `actual_minutes` and/or `would_minutes` to add or take away from
that day's recorded boiler run time.

`tempera.pause_heating` (admin): any of `minutes`, `hours`, `days`, added together (5 minutes to 60 days). All rooms
go to frost protection, then carry on. `tempera.resume_heating` ends it. Websocket: `tempera/pause` (minutes),
`tempera/unpause`; allowed to whoever may switch the Off mode. The hub state has `paused_until`.
