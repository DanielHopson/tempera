# Changelog

Versions are MAJOR.MINOR.PATCH without zero padding: minor for features, patch for fixes,
1.0.0 once it has been trusted to run a house in Active mode.

## 0.7.0 - 28 December 2026

- Every room now has its own device in Home Assistant, placed in the room's area, with its mode, target and a new "calling for heat" sensor.
- Groups and floors have their own "calling for heat" sensor, listing which rooms are asking.
- Deleting a room, group or floor now removes its devices and entities.
- Your own temperature types work everywhere: when nobody is home, valve limits, card editing and card colours.
- The Boost button shows the length you have set, not always 2 hours.
- New "Fault checks and suggestions" settings: how long before a valve, TRV or room is reported.
- The warm-up time used when a room temperature is unknown can now be changed.
- The schedule graph stretches to fit very low or high temperatures.

## 0.6.0 - 28 December 2026

Five new dashboard cards:

- **Tempera room**: one room with a dial, - and +, temperature types, Advance and Boost, and today's graph if
  you want it. Made for a display in that room.
- **Tempera tiles**: a small tile per room, in one to four columns, with - and + if you want them.
- **Tempera graph**: one room's temperature, target and heating, past and predicted.
- **Tempera schedule**: one room's next seven days. Tap a day and drag its times, then save.
- **Tempera boiler**: whether it is firing, today's on times and figures, and past days for Tempera admins.

Each card has its own settings for which rooms and parts to show. All cards, including the three you had,
except the schedule, have a "Large" size for displays read from across a room.

## 0.5.1 - 28 December 2026

- A boiler run that is under way when Home Assistant restarts now keeps its start time, so the day's actual
  run time is right. (After a break of more than 30 minutes it is still left out.)
- Overshoot now only counts a room that has been heated. A warm room cooling after its target drops, to eco
  for example, no longer shows as several degrees over.
- Figures already recorded are not changed.

## 0.5.0 - 28 December 2026

- Rooms are headed by floor and then by group, on the Tempera Rooms screen and on all three dashboard cards.
  A group that spans floors appears under each.
- Each card has a new "Headings" setting: floor then group (the default), floor, group, or no headings.
- The admin "Groups" tab is now "Floors & groups", so the floor settings are easier to find.

## 0.4.0 - 28 December 2026

- Choose a temperature type (Comfort, Eco or your own) from the room screen and the control card.
- New Advance button: starts the next scheduled setting now, until the one after it. Press again to cancel.
- Floors: rooms are shown by floor (from Home Assistant to start with). On the Groups screen you can rename,
  add and reorder floors, move and reorder rooms, and reorder groups.
- New "Tempera house" card for a wall display or pop-up: whether the boiler is firing, when it has been on
  today, and every room with type buttons, + and −, Advance and Return to schedule.

## 0.3.0 - 28 December 2026

- A quiet room sensor is no longer treated as broken. Fresh radiator valves and any extra sensors take
  over, corrected by how far they usually read from the room sensor; if all are quiet, the last reading is kept.
- New settings: how long a room sensor (4 h) and a valve (12 h) may be quiet, when to warn (24 h),
  and extra sensors to fall back on.
- Cards and the rooms screen say when a temperature is not coming from the usual sensor.
- Fixed: rooms without a room sensor could call for full heat just because a valve was quiet.
- Fixed: the "using fallback reading" warning appeared while the old reading was still being used.

## 0.2.1 - 27 December 2026

- Added the Tempera icon.

## 0.2.0 - 27 December 2026

- Redesigned screens: Rooms, One room, Schedule, Groups and Settings.
- Daily temperature graph per room with history and a prediction.
- Hold a temperature until the next change, or skip a day's times.
- Drag-to-set schedule, with times that can run overnight.
- House defaults and room groups that share times, temperatures, who is home or heating settings.
- Stays that repeat on chosen days, with skipped and extra dates.

## 0.1.0 - 27 December 2026

First release.

- Rooms from Home Assistant areas, with time ranges per day, bank holidays and presence.
- Radiator valve control and boiler call, only once a valve has confirmed it is open.
- Observe mode: decisions are shown and logged, nothing is changed.
- Dashboard cards, per-person permissions, temperature limits and your own named modes.
- Fault checks with a problem sensor.
- Actions to read and change settings.
