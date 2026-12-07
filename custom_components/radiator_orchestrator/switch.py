"""Switches: apply vs observe, Tempo saving, solar priority, managed per zone."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import STATE_ON, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import OrchestratorConfigEntry
from .engine import Settings
from .entity import HubEntity, ZoneEntity
from .tunables import SWITCHES


async def async_setup_entry(
    hass: HomeAssistant,
    entry: OrchestratorConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    c = entry.runtime_data
    async_add_entities([ApplySwitch(c)] + [SettingSwitch(c, key) for key in SWITCHES])
    for zone in c.zones.values():
        async_add_entities([ManagedSwitch(c, zone)], config_subentry_id=zone.zone_id)


class _RestoringSwitch(SwitchEntity, RestoreEntity):
    _default: bool

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        self._store(last.state == STATE_ON if last else self._default)

    async def async_turn_on(self, **kwargs: Any) -> None:
        self._store(True)
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        self._store(False)
        self.async_write_ha_state()

    def _store(self, value: bool) -> None:
        raise NotImplementedError


class ApplySwitch(HubEntity, _RestoringSwitch):
    """Off (default) = observation: compute and explain, never touch a thermostat."""

    _attr_icon = "mdi:play-pause"
    _default = False

    def __init__(self, c) -> None:
        super().__init__(c, "apply")

    @property
    def is_on(self) -> bool:
        return self.controller.state.apply

    def _store(self, value: bool) -> None:
        self.controller.state.apply = value
        self.controller.request_refresh()


class SettingSwitch(HubEntity, _RestoringSwitch):
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, c, key: str) -> None:
        super().__init__(c, key)
        self.key = key
        self._default = bool(getattr(Settings(), key))

    @property
    def is_on(self) -> bool:
        return bool(self.controller.state.settings.get(self.key, self._default))

    def _store(self, value: bool) -> None:
        self.controller.set_setting(self.key, value)


class ManagedSwitch(ZoneEntity, _RestoringSwitch):
    """Off = the orchestrator leaves this room's thermostat alone."""

    _attr_icon = "mdi:robot"
    _default = True

    def __init__(self, c, zone) -> None:
        super().__init__(c, zone, "managed")

    @property
    def is_on(self) -> bool:
        return self.controller.runtime[self.zone.zone_id].managed

    def _store(self, value: bool) -> None:
        rt = self.controller.runtime[self.zone.zone_id]
        rt.managed = value
        if value:
            rt.hold_until = None  # turning management back on clears a manual hold
        self.controller.request_refresh()
