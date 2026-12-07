"""House mode: Normal or Away."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import OrchestratorConfigEntry
from .const import MODE_AWAY, MODE_NORMAL
from .entity import HubEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: OrchestratorConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([ModeSelect(entry.runtime_data)])


class ModeSelect(HubEntity, SelectEntity, RestoreEntity):
    _attr_options = [MODE_NORMAL, MODE_AWAY]
    _attr_icon = "mdi:home-switch"

    def __init__(self, c) -> None:
        super().__init__(c, "mode")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last and last.state in self._attr_options:
            self.controller.state.mode = last.state

    @property
    def current_option(self) -> str:
        return self.controller.state.mode

    async def async_select_option(self, option: str) -> None:
        self.controller.state.mode = option
        if option == MODE_NORMAL:
            self.controller.state.away_until = None
        self.controller.request_refresh()
        self.async_write_ha_state()
