# Changelog

Versions are MAJOR.MINOR.PATCH without zero padding: minor for features, patch for fixes,
1.0.0 once it has been trusted to run a house in Active mode.

## 0.19.0 - 2 January 2027

Keep warm time is now in the stats.

- **Insights** shows, for each room, how many of its heating minutes were keep warm. Counting starts with this
  version.
- **Insights** also shows how long the boiler ran only for keep warm, and about how much oil that used.

## 0.18.0 - 1 January 2027

Keep warm has its own colour on the temperature graphs, and room detail opens over your dashboard.

- Heating done by **keep warm** is now shaded purple. All other heating stays as before. The key shows both.
- Graphs for times before this update keep the old single colour.
- Tapping a room's name on a dashboard card now opens its detail and today's graph in a window over that
  dashboard, with a **Close** button. Before, it went to the Tempera page, which a kiosk display cannot leave.

## 0.17.2 - 1 January 2027

Keep-warm only runs while another room needs heat.

- **Keep warm while other rooms heat** now waits for another room to be calling for heat, and stops when it stops.
  Before, another room only had to be in a heating time, even if it was already warm, so keep-warm could run the
  boiler on its own.
- "trickle" is now called **keep warm** on screen.
- The help (the **?** button) on a room and on **Setup → Advanced** explains how keep-warm works.

## 0.17.1 - 1 January 2027

No more false "not warming" warnings after Home Assistant has been down.

- After a break of more than 5 minutes, a room is not judged until its temperature changes, or an hour has passed.
  Until then a sensor may still show the reading from before the break.
- Warming is now measured from the coldest reading, so a room that cools first and then warms counts as warming.

## 0.17.0 - 1 January 2027

Boiler run time is right after Home Assistant has been down.

- New Setup field under **Boiler**: **Relay turns itself off after**. Set it to your relay's cut-off in minutes.
  After an outage, a run that was on now counts up to that point, instead of the time before the outage being lost
  or the whole outage being counted as heating.
- Leave it at 0 if your relay has no cut-off: the run then counts up to the last time Tempera was running.
- New action **Correct boiler run time** (`tempera.correct_boiler_run`) to put a day's figures right by hand.

## 0.16.0 - 31 December 2026

Lock the heating for when you do not want it changed, and some things made simpler.

- **Heating off for a while** is now a button that opens a small window, instead of expanding in place.
- Several Setup labels are now in plain English.
- With **Radiators show** set to the room's temperature, a radiator no longer jumps to 35° while its valve is held
  open for the boiler to finish.
- **Radiator lock** (`switch.tempera_radiator_lock`) turns on every valve's child lock, and undoes any turn of a
  dial on a valve that has none. Turning it off unlocks the valves it locked. Rooms set to **Lock** stay locked, and
  so does a child lock you turned on yourself. It works in rooms that are Live.
- **Card lock** (`switch.tempera_card_lock`) stops changes from the Tempera cards, the Home screen, its thermostats,
  buttons and mode list. It applies to everyone signed in, administrators too: turn the lock off first. Voice
  assistants and automations still work, and so do the Setup pages for administrators.
- **Lock everything** (`switch.tempera_lock_everything`) does both at once.
- Under Setup you can have the locks turn themselves off after a number of hours.
- Only administrators can switch the locks from Home Assistant; automations and voice assistants can too.

## 0.15.0 - 31 December 2026

Safer when something goes wrong, and it looks after the radiator valves.

**If something goes wrong**

- If Tempera cannot update for 3 minutes, or stops updating altogether for 10, it turns the boiler off and its
  entities show unavailable until it works again. An automation can watch for that.
- A boiler switch that is unavailable, or does not switch when asked, is reported as a problem.
- A room with no temperature reading waits 5 minutes after a restart, then heats for only 15 minutes in each hour.
- Settings that are not numbers, or are far out of range, are refused when you save. A saved one like that is
  corrected at start-up and noted in the log.
- Problems also show under Settings, Repairs. You can download diagnostics from the Tempera integration page.
- A radiator valve battery at 20% or less turns on the new `binary_sensor.tempera_low_battery`, and shows on the
  room and under Repairs.

**Radiator valves**

- Turning a valve's own dial now holds that room at your temperature until the next scheduled change. Set
  **Turning the radiator's own dial** for a room to ignore it, or to lock the dial with the child lock. Note that
  anything else that sets a valve's temperature, such as your own automation, is treated the same way.
- A valve that has not opened for a week is opened for 5 minutes around 11:00 while the boiler is off, so that it
  does not stick.

**Warm weather**

- Whether it is too warm outside to heat is now judged on the temperature averaged over about 6 hours, so a brief
  sunny spell does not stop the heating.

## 0.14.1 - 31 December 2026

Fewer commands to the radiator valves, and fewer false messages.

- A valve is only sent a command when the setting changes, when it reports something different, or when it has not
  acted on the last one after 5 minutes. Before, every valve was re-sent its settings every 5 minutes, which uses
  its batteries.
- Valves that are unavailable, for example just after a restart, are left alone until they are back.
- Tempera no longer reports "switched outside Tempera" while the boiler switch is still catching up.
- If the outdoor sensor stops, the weather entity or the last reading is used, so the heating carries on.

## 0.14.0 - 31 December 2026

Turn the heating off for a while, and see how far rooms will cool.

- **Heating off for a while** on the Rooms tab, the house cards and the Modes tab: 30 minutes, 1 hour, 3 hours,
  1 day, or your own number of minutes, hours or days.
- Every room drops to frost protection and stays there until the time is up, then carries on as before. It does not
  start warming early. **Resume now** ends it sooner.
- Turning the heating off drops any boosts and temporary temperatures. While it is off, new ones are refused.
- The house mode underneath is left as it was.
- New actions `tempera.pause_heating` and `tempera.resume_heating` for automations.
- A warm time missed while the heating was off is not counted against a room in Insights.
- Rooms, a room's page and the Schedule tab show how far each room is likely to fall, such as "Falls to about 16°
  by 07:00". The forecast and the graphs now use the cooling Tempera has learned for the room.
- A room's Learning tab shows how fast it cools.
- Fewer false warnings: heat left in a radiator after its valve shuts is no longer reported as a passing valve, and
  missing temperatures just after a restart are not reported as a fault.

## 0.13.1 - 29 December 2026

- Every tab is now the same width, so the screen no longer resizes as you move around. On wide screens the
  **Detail** view puts rooms side by side.
- Cards no longer say "no more changes today". They show the next change up to a week ahead, naming the day when it
  is not today, such as "Next: tomorrow 20.0° at 09:00".
- The next change now allows for rooms that are only used on some days, and for the temperatures of the house mode
  that is on.

## 0.13.0 - 29 December 2026

The Schedule tab now covers your house modes, not only the main week.

- Choose **Main** or a mode (Away, Holiday and so on) at the top of **Schedule** to see what each room will really do
  in that mode, at that mode's temperatures.
- Rooms that take their times from somewhere else are read only. **Set own times** copies what you see so you can change
  it for that mode alone, for a room, a group or the whole house.
- A mode's times can now differ by day of the week, like the main schedule.
- **Back to main** (or **Remove own times**) takes a mode's own times away again, after asking.
- Each mode on the **Modes** tab links to its schedule. Settings you already have in modes carry on as before.
- A temperature type that only a mode uses can no longer be deleted by mistake.

## 0.12.0 - 29 December 2026

One Tempera in the sidebar.

- **Tempera Admin** is no longer a separate sidebar entry. Its tabs are in **Tempera** for those allowed to use them,
  and old links to it still work.
- The first tab is now **Rooms**, with two views: **Control**, the whole-house card with every room's buttons, and
  **Detail**, the list with each room's status and graph. Each screen remembers the one you used last.

## 0.11.1 - 29 December 2026

- The Tempera rooms card puts groups side by side on wide screens, and only starts a new row when there is no room.
  Phones look as before.

## 0.11.0 - 29 December 2026

A new dashboard card for the whole house.

- **Tempera rooms** card: builds itself from your floors, groups and rooms. Add it and there is nothing to set up.
- Each room has its temperature, + and -, a button for each temperature type, Boost, Advance, Return to schedule
  and a power button. A room that is off stays at frost protection until you turn it on.
- The house modes and the boiler's time on today are at the top.
- A Labels button shows or hides the words under the icons. Each screen remembers its own choice. To start with
  labels on, set `labels: true` on the card.
- The other cards and the panel work as before.

## 0.10.0 - 28 December 2026

A tidier panel.

- Five tabs: Home, Schedule, Modes, Insights and Setup.
- Tap a room for its own page: Now, Times, Learning and Settings.
- Schedule shows every schedule in one place, with a bar for each day. Copy a week to other rooms, groups,
  floors or the whole house, or copy one day to other days.
- Each mode has its own page.
- Insights holds boiler and oil figures, learning and the log. Repeated log lines are grouped and the raw
  details are tucked away.
- Setup is a short menu: temperatures, rooms and groups, boiler and sensors, people and access, advanced.
- A ? button in the title bar explains the page you are on, and small ⓘ tips explain individual choices.
- Your settings and schedules are unchanged.

## 0.9.2 - 28 December 2026

Ready for Home Assistant in 2027.

- Updated the thermostats and devices to Home Assistant's new names, so they keep working after the old ones are
  removed during 2027. Older Home Assistant versions still work.
- Nothing changes in how your heating behaves.

## 0.9.1 - 28 December 2026

Help where you need it.

- A "How this works" box on the Rooms, Schedule, Modes, Floors & groups, Learning and Settings screens.
- Short hints under each choice on the Modes screen. "Everything else" is now called "Whole house".
- Fixed: the "Book a mode" form no longer closes and empties itself when the screen updates.

## 0.9.0 - 28 December 2026

Voice control, and house modes you make yourself.

- **Modes** tab: add, copy, change and delete house modes (Holiday, Pet Sitter and so on). A mode can start from the
  normal schedule or from another mode. For the whole house, a floor, a group or a room it can follow the schedule,
  hold one temperature type, or have its own times. It can ignore who is home.
- Away, Holiday and Off are now ordinary modes you can change. Schedule is the normal week.
- A mode can be turned on by a Home Assistant switch, when nobody is home, or by booking it in advance.
  Tempera only flips a linked switch itself when it is Active.
- Each mode says who may switch it.
- **End time**: say when a mode finishes and rooms start early enough to be back on schedule by then. Presence
  sensors are ignored while they warm and for two hours afterwards (Settings, Heating behaviour).
- **Thermostats** for every room, group and floor, for dashboards and Google Home. Set a temperature and it holds
  until the next scheduled change. Off means frost protection until you turn it back on.
- **Buttons** to advance, boost or resume a room ("Hey Google, activate advance Lounge"), and one for each mode
  ("activate Heating Holiday"). `select.tempera_heating_mode` shows and sets the mode.
- New action `tempera.set_house_mode` with a mode and an end time or a number of days.
- The "Holiday mode" switch under Settings has moved to the Holiday mode as its linked switch.
- Voice assistants and automations are not limited by permissions. Room minimum and maximum temperatures
  still apply, and people signed in to Home Assistant are held to their permissions.
- In Observe these only change what Tempera would do, not your heating.

## 0.8.0 - 28 December 2026

Tempera now learns your rooms, on a new **Learning** tab.

- It watches real warm-ups and cool-downs, including while another system is doing the heating, and learns
  how long each room takes to warm at different outside temperatures, the delay before it starts, how far it
  overshoots and how fast it cools. It never turns the heating on to learn.
- Choose per room: Suggest (you press Apply) or Auto (small steps, at most about 10% a day). Undo and Relearn.
- Apply, relearn or switch mode for a room, group, floor or the whole house.
- "Learn from history" starts from what Home Assistant still remembers, usually about ten days.
- Once applied, rooms start heating as late as they can and stop early when they will stay warm enough.
- Rooms due to warm up at about the same time now start together, so the boiler runs fewer times.
- A sunny forecast and a room's own free warmth are allowed for.
- New heating style in Settings: Comfort first, Balanced or Save oil.
- Warm-on-time score, a weekly oil comparison against your real boiler, and suggestions.
- The Rooms screen says when a room will be ready and when heating will start.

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
