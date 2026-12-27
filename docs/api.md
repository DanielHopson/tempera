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
| Remove a room | `{"remove_rooms": ["office"]}` |

Days: `mon`..`sun`, `bank_holiday`. Setting `mode` to `active` on the hub or a room also needs
`allow_active: true`. `permissions` replaces the whole list:
`{"groups": {"Kids": ["<user id>"]}, "grants": [{"who": "group:Kids", "rooms": ["lounge"], "can": ["boost"]}]}`.
