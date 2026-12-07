"""Base entities: one hub device, one device per zone."""

from __future__ import annotations

from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import Entity

from .const import DOMAIN
from .controller import Controller, ZoneConfig, signal_update


class HubEntity(Entity):
    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, controller: Controller, key: str) -> None:
        self.controller = controller
        entry = controller.entry
        self._attr_translation_key = key
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="Radiator Orchestrator",
            model="Hub",
        )

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, signal_update(self.controller.entry.entry_id), self._refresh
            )
        )

    @callback
    def _refresh(self) -> None:
        self.async_write_ha_state()


class ZoneEntity(HubEntity):
    def __init__(self, controller: Controller, zone: ZoneConfig, key: str) -> None:
        super().__init__(controller, key)
        self.zone = zone
        self._attr_unique_id = f"{zone.zone_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, zone.zone_id)},
            name=zone.name,
            manufacturer="Radiator Orchestrator",
            model="Zone",
            via_device=(DOMAIN, controller.entry.entry_id),
        )

    @property
    def zone_plan(self):
        plan = self.controller.plan
        if plan is None:
            return None
        return next((z for z in plan.zones if z.zone_id == self.zone.zone_id), None)
