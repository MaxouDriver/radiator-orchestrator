"""Sensors: what the orchestrator decided, and why."""

from __future__ import annotations

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import UnitOfPower, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import OrchestratorConfigEntry
from .const import CONF_HEATER_SWITCH
from .entity import HubEntity, ZoneEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: OrchestratorConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    c = entry.runtime_data
    async_add_entities(
        [
            MaxPowerSensor(c),
            BudgetSensor(c),
            SummarySensor(c),
            BaseLoadSensor(c),
            MorningStartSensor(c),
        ]
    )
    if c.conf.get(CONF_HEATER_SWITCH):
        async_add_entities([HeaterSensor(c)])
    for zone in c.zones.values():
        async_add_entities(
            [ZoneTargetSensor(c, zone), ZoneReasonSensor(c, zone)],
            config_subentry_id=zone.zone_id,
        )


class MaxPowerSensor(HubEntity, SensorEntity):
    """The value Versatile Thermostat must use as its 'max power' sensor."""

    _attr_device_class = SensorDeviceClass.POWER
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfPower.WATT

    def __init__(self, c) -> None:
        super().__init__(c, "max_power")

    @property
    def native_value(self):
        if self.controller.plan is not None:
            return self.controller.plan.max_power
        # Before the first plan (startup grace), never leave VTherm without a
        # limit: unknown means "no shedding" and every radiator would start at
        # once. Publish a cautious figure: assumed house load + smooth budget.
        s = self.controller.settings()
        return round(min(s.base_load_fallback + s.smooth_budget, s.overload_limit))


class BudgetSensor(HubEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.POWER
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfPower.WATT

    def __init__(self, c) -> None:
        super().__init__(c, "heating_budget")

    @property
    def native_value(self):
        return self.controller.plan.heating_budget if self.controller.plan else None

    @property
    def extra_state_attributes(self):
        p = self.controller.plan
        if p is None:
            return None
        snap = self.controller.snap
        return {
            "reason": p.budget_reason.value,
            "red_day_peak": p.red_now,
            "preheat": p.preheat,
            "solar_surplus_w": p.solar_surplus,
            # Inputs shown by the dashboard card next to the budget.
            "tempo_today": snap.tempo_today.value if snap else None,
            "radiators_power_w": (
                round(snap.radiators_power)
                if snap and snap.radiators_power is not None
                else None
            ),
            "outdoor_temperature": snap.outdoor_temperature if snap else None,
        }


class MorningStartSensor(HubEntity, SensorEntity):
    """When tonight's setback ends (first zone), from the outdoor temperature."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_icon = "mdi:weather-sunset-up"

    def __init__(self, c) -> None:
        super().__init__(c, "morning_start")

    @property
    def native_value(self):
        p = self.controller.plan
        if p is None:
            return None
        times = [z.morning_start for z in p.zones if z.morning_start and not z.held]
        return min(times) if times else None

    @property
    def extra_state_attributes(self):
        p = self.controller.plan
        return {
            "warmup_rate": p.warmup_rate if p else None,
            "warmup_gain": self.controller.warmup_gain,
            "learned": self.controller.warmup_gain is not None,
            "zones": {
                z.name: z.morning_start.isoformat()
                for z in (p.zones if p else [])
                if z.morning_start
            },
        }


class HeaterSensor(HubEntity, SensorEntity):
    """What the orchestrator wants from the VMC heater, and why."""

    _attr_icon = "mdi:radiator"

    def __init__(self, c) -> None:
        super().__init__(c, "heater")

    @property
    def native_value(self):
        p = self.controller.plan
        if p is None or p.heater is None:
            return None
        return "unchanged" if p.heater.on is None else ("on" if p.heater.on else "off")

    @property
    def extra_state_attributes(self):
        p = self.controller.plan
        if p is None or p.heater is None:
            return None
        return {
            "reason": p.heater.reason,
            "surplus_w": p.heater_surplus,
            "control": self.controller.settings().heater_control,
        }


class BaseLoadSensor(HubEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.POWER
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfPower.WATT
    _attr_entity_registry_enabled_default = False

    def __init__(self, c) -> None:
        super().__init__(c, "base_load")

    @property
    def native_value(self):
        return self.controller.plan.base_load if self.controller.plan else None


class SummarySensor(HubEntity, SensorEntity):
    """One readable line, plus the last actions taken."""

    _unrecorded_attributes = frozenset({"last_actions", "warnings"})

    def __init__(self, c) -> None:
        super().__init__(c, "summary")

    @property
    def native_value(self):
        p = self.controller.plan
        if p is None:
            return "Starting"
        text = p.summary
        if not self.controller.state.apply:
            text = "[Observation] " + text
        return text[:255]

    @property
    def extra_state_attributes(self):
        p = self.controller.plan
        return {
            "applying": self.controller.state.apply,
            "warnings": p.warnings if p else [],
            "last_actions": self.controller.last_actions,
            "last_run": self.controller.last_run,
        }


class ZoneTargetSensor(ZoneEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _unrecorded_attributes = frozenset({"components"})

    def __init__(self, c, zone) -> None:
        super().__init__(c, zone, "effective_target")

    @property
    def native_value(self):
        zp = self.zone_plan
        return zp.target if zp else None

    @property
    def extra_state_attributes(self):
        zp = self.zone_plan
        if zp is None:
            return None
        return {
            "components": zp.components,
            "gap": zp.gap,
            "held": zp.held,
            "thermostat": self.zone.climate,
        }


class ZoneReasonSensor(ZoneEntity, SensorEntity):
    def __init__(self, c, zone) -> None:
        super().__init__(c, zone, "reason")

    @property
    def native_value(self):
        zp = self.zone_plan
        return zp.reason[:255] if zp else None
