"""Constants for Radiator Orchestrator."""

from __future__ import annotations

import logging

DOMAIN = "radiator_orchestrator"
LOGGER = logging.getLogger(__package__)

PLATFORMS = ["sensor", "number", "switch", "select", "datetime"]

SUBENTRY_ZONE = "zone"

# Hub configuration keys
CONF_GRID_POWER = "grid_power_entity"
CONF_RADIATORS_POWER = "radiators_power_entity"
CONF_TEMPO_TODAY = "tempo_today_entity"
CONF_TEMPO_TOMORROW = "tempo_tomorrow_entity"
CONF_COMFORT_SCHEDULE = "comfort_schedule_entity"
CONF_PRIMARY_HEAT = "primary_heat_entity"
CONF_TREND = "temperature_trend_entity"
CONF_BATTERY_GRID = "battery_grid_power_entity"
CONF_OUTDOOR_TEMP = "outdoor_temperature_entity"
# VMC heater (optional): its relay, the room it warms, its manual-mode flag.
CONF_HEATER_SWITCH = "heater_switch_entity"
CONF_HEATER_TEMPERATURE = "heater_temperature_entity"
CONF_HEATER_MANUAL = "heater_manual_entity"

# Zone (subentry) keys
CONF_CLIMATE = "climate_entity"
CONF_TEMPERATURE = "temperature_entity"
CONF_RADIATOR_POWER = "radiator_power"
CONF_NIGHT_LEAD = "night_lead_minutes"

# Tuning: run cadence and safety
TICK_SECONDS = 60
STARTUP_GRACE_SECONDS = 60
SENSOR_STALE_MINUTES = 60
GRID_STALE_MINUTES = 5
TARGET_TOLERANCE = 0.05
# Outdoor reading older than this is ignored (the night then ends at night_end).
OUTDOOR_STALE_MINUTES = 60

MODE_NORMAL = "normal"
MODE_AWAY = "away"

EVENT_DECISION = f"{DOMAIN}_decision"

# Accepted states of a Tempo source entity (lower-cased), mapped to a colour.
TEMPO_ALIASES = {
    "blue": "blue", "bleu": "blue", "1": "blue", "tempo_bleu": "blue",
    "white": "white", "blanc": "white", "2": "white", "tempo_blanc": "white",
    "red": "red", "rouge": "red", "3": "red", "tempo_rouge": "red",
}
