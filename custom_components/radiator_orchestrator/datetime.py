"""Away return date: back to Normal automatically at that time."""

from __future__ import annotations

from datetime import datetime

from homeassistant.components.datetime import DateTimeEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.util import dt as dt_util

from . import OrchestratorConfigEntry
from .entity import HubEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: OrchestratorConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([AwayUntil(entry.runtime_data)])


class AwayUntil(HubEntity, DateTimeEntity, RestoreEntity):
    _attr_icon = "mdi:calendar-arrow-right"

    def __init__(self, c) -> None:
        super().__init__(c, "away_until")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last and last.state not in ("unknown", "unavailable"):
            parsed = dt_util.parse_datetime(last.state)
            if parsed is not None:
                self.controller.state.away_until = dt_util.as_utc(parsed)

    @property
    def native_value(self) -> datetime | None:
        return self.controller.state.away_until

    async def async_set_value(self, value: datetime) -> None:
        self.controller.state.away_until = dt_util.as_utc(value)
        self.controller.request_refresh()
        self.async_write_ha_state()
