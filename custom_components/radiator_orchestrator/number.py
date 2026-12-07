"""Adjustable settings, restored after a restart."""

from __future__ import annotations

from homeassistant.components.number import NumberMode, RestoreNumber
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import OrchestratorConfigEntry
from .entity import HubEntity, ZoneEntity
from .tunables import NUMBERS, NumberSpec


async def async_setup_entry(
    hass: HomeAssistant,
    entry: OrchestratorConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    c = entry.runtime_data
    async_add_entities([SettingNumber(c, spec) for spec in NUMBERS] + [HoldHoursNumber(c)])
    for zone in c.zones.values():
        async_add_entities([BaseTargetNumber(c, zone)], config_subentry_id=zone.zone_id)


class _Restoring(RestoreNumber):
    _attr_mode = NumberMode.BOX
    _default: float

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_number_data()
        value = last.native_value if last and last.native_value is not None else self._default
        self._store(value)

    async def async_set_native_value(self, value: float) -> None:
        self._store(value)
        self.async_write_ha_state()

    def _store(self, value: float) -> None:
        raise NotImplementedError


class SettingNumber(HubEntity, _Restoring):
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, c, spec: NumberSpec) -> None:
        super().__init__(c, spec.key)
        self.spec = spec
        self._default = spec.default
        self._attr_native_min_value = spec.minimum
        self._attr_native_max_value = spec.maximum
        self._attr_native_step = spec.step
        self._attr_native_unit_of_measurement = spec.unit
        self._attr_icon = spec.icon

    @property
    def native_value(self):
        return self.controller.state.settings.get(self.spec.key, self._default)

    def _store(self, value: float) -> None:
        self.controller.set_setting(self.spec.key, float(value))


class HoldHoursNumber(HubEntity, _Restoring):
    _attr_entity_category = EntityCategory.CONFIG
    _attr_native_min_value = 0
    _attr_native_max_value = 24
    _attr_native_step = 0.5
    _attr_native_unit_of_measurement = "h"
    _attr_icon = "mdi:hand-back-right"
    _default = 2.0

    def __init__(self, c) -> None:
        super().__init__(c, "manual_hold_hours")

    @property
    def native_value(self):
        return self.controller.state.hold_hours

    def _store(self, value: float) -> None:
        self.controller.state.hold_hours = float(value)


class BaseTargetNumber(ZoneEntity, _Restoring):
    """The comfort temperature of the room (before Tempo, night, away...)."""

    _attr_native_min_value = 10
    _attr_native_max_value = 25
    _attr_native_step = 0.5
    _attr_native_unit_of_measurement = "°C"
    _attr_icon = "mdi:thermometer"
    _default = 19.0

    def __init__(self, c, zone) -> None:
        super().__init__(c, zone, "comfort_target")

    @property
    def native_value(self):
        return self.controller.runtime[self.zone.zone_id].base_target

    def _store(self, value: float) -> None:
        self.controller.runtime[self.zone.zone_id].base_target = float(value)
        self.controller.request_refresh()
