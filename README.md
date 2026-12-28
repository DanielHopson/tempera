# Tempera

Area-based heating management for Home Assistant: rooms, thermostatic radiator valves, schedules,
presence and boiler call-for-heat, with its own sidebar panel and dashboard cards.

**Early release.** It starts in Observe mode and writes nothing to your heating until you switch a room
to Active. Use at your own risk, and keep an independent failsafe on your boiler.

## Install

1. In Home Assistant, open Settings, Marketplace, and add this repository from its link as an integration.
2. Download Tempera and restart Home Assistant.
3. Settings, Devices & services, Add integration, Tempera.

Updates then appear under Settings, Updates. Restart after installing one.

## Configuring

The Tempera panel has the rooms with today's graph, a drag-to-set schedule, room groups and settings. Scripts and AI assistants can use the admin-only actions
`tempera.discover`, `tempera.get_config`, `tempera.update_config` and `tempera.import_config`.
See [docs/api.md](docs/api.md).

## Dashboard cards

Add them from the dashboard's card picker: Tempera house, controls and overview for the whole house, and room,
tiles, graph, schedule and boiler for a single room or job.
