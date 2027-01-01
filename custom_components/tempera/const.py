"""Constants for Tempera."""

DOMAIN = "tempera"
NAME = "Tempera"

STORAGE_VERSION = 1
STORAGE_KEY_CONFIG = f"{DOMAIN}.config"
STORAGE_KEY_EVENTS = f"{DOMAIN}.events"
STORAGE_KEY_ROLLUPS = f"{DOMAIN}.rollups"
STORAGE_KEY_HISTORY = f"{DOMAIN}.history"
STORAGE_KEY_LEARNING = f"{DOMAIN}.learning"
STORAGE_KEY_ALIVE = f"{DOMAIN}.alive"

DEFAULT_EVENT_RETENTION_DAYS = 90
# Platforms that never represent a physical thermostat or thermometer.
DEFAULT_IGNORE_PLATFORMS = ("template", "min_max", "statistics", "filter", "derivative", "integration")
