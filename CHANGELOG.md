# Changelog

Versions are MAJOR.MINOR.PATCH without zero padding: minor for features, patch for fixes,
1.0.0 once it has been trusted to run a house in Active mode.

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

- Redesigned screens: rooms with graphs and hold until the next change, drag schedule, groups and settings.

## 0.1.0 - 27 December 2026

- First release.
