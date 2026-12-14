"""Radiator Orchestrator: sets targets and the power budget of Versatile Thermostats."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN, PLATFORMS
from .controller import Controller
from .card import async_register_card
from .websocket import async_register as async_register_websocket

type OrchestratorConfigEntry = ConfigEntry[Controller]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Once per start, whatever the number of hubs: the card, the panel and
    the panel's websocket feed."""
    await async_register_card(hass)
    async_register_websocket(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: OrchestratorConfigEntry) -> bool:
    controller = Controller(hass, entry)
    entry.runtime_data = controller
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    await controller.async_start()
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: OrchestratorConfigEntry) -> bool:
    await entry.runtime_data.async_stop()
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def _async_reload(hass: HomeAssistant, entry: OrchestratorConfigEntry) -> None:
    """Options changed or a zone was added/removed: rebuild everything."""
    await hass.config_entries.async_reload(entry.entry_id)
