"""Settings exposed as number / switch entities (adjustable from a dashboard).

Each entry maps to a field of ``engine.Settings``; the defaults come from
there, so there is only one place that defines them.
"""

from __future__ import annotations

from dataclasses import dataclass

from .engine import Settings

_D = Settings()


@dataclass(frozen=True)
class NumberSpec:
    key: str
    minimum: float
    maximum: float
    step: float
    unit: str
    icon: str

    @property
    def default(self) -> float:
        return float(getattr(_D, self.key))


NUMBERS: tuple[NumberSpec, ...] = (
    NumberSpec("full_budget", 0, 9000, 100, "W", "mdi:flash"),
    NumberSpec("smooth_budget", 0, 9000, 100, "W", "mdi:flash-outline"),
    NumberSpec("overload_limit", 1000, 36000, 100, "W", "mdi:flash-alert"),
    NumberSpec("subscription_power", 1000, 36000, 100, "W", "mdi:meter-electric"),
    NumberSpec("base_load_fallback", 0, 9000, 100, "W", "mdi:home-lightning-bolt"),
    NumberSpec("away_temperature", 7, 20, 0.5, "°C", "mdi:airplane"),
    NumberSpec("night_setback", 0, 6, 0.5, "°C", "mdi:weather-night"),
    NumberSpec("night_start", 0, 23.5, 0.5, "h", "mdi:clock-start"),
    NumberSpec("night_end", 0, 23.5, 0.5, "h", "mdi:clock-end"),
    NumberSpec("tempo_offset", 0, 6, 0.5, "°C", "mdi:calendar-alert"),
    NumberSpec("primary_heat_margin", 0, 3, 0.1, "°C", "mdi:heat-pump"),
    NumberSpec("catch_up_gap", 0.1, 3, 0.1, "°C", "mdi:run-fast"),
    NumberSpec("frost_floor", 5, 15, 0.5, "°C", "mdi:snowflake-thermometer"),
    NumberSpec("solar_max_boost", 0, 3, 0.5, "°C", "mdi:solar-power"),
    NumberSpec("solar_min_surplus", 0, 5000, 50, "W", "mdi:solar-power-variant"),
    NumberSpec("morning_max_lead", 0.5, 6, 0.5, "h", "mdi:weather-sunset-up"),
    NumberSpec("heat_loss", 0, 0.2, 0.01, "°C/h/°C", "mdi:home-thermometer-outline"),
    NumberSpec("morning_overshoot", 0, 1, 0.1, "°C", "mdi:thermometer-chevron-up"),
    NumberSpec("catch_up_release", 0, 1, 0.1, "°C", "mdi:run"),
    NumberSpec("catch_up_max_minutes", 0, 240, 5, "min", "mdi:timer-sand"),
    NumberSpec("heater_power", 100, 3000, 50, "W", "mdi:radiator"),
    NumberSpec("heater_on_below", 15, 25, 0.5, "°C", "mdi:thermometer-chevron-down"),
    NumberSpec("heater_off_above", 15, 26, 0.5, "°C", "mdi:thermometer-chevron-up"),
    NumberSpec("heater_min_surplus", 0, 3000, 50, "W", "mdi:solar-power-variant-outline"),
)

SWITCHES: tuple[str, ...] = ("tempo_saving", "solar_priority", "morning_start", "heater_control")
