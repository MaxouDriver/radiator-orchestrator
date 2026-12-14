"""Serve the dashboard cards and the "Chauffage" panel shipped with the integration.

Plain JavaScript files in ``frontend/``: no build step, versioned with the
integration. They are served by Home Assistant and loaded on every
dashboard, so nothing has to be added to the dashboard resources by hand.
"""

from __future__ import annotations

from pathlib import Path

from homeassistant.components import panel_custom
from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant
from homeassistant.loader import async_get_integration

from .const import DOMAIN

CARD_FILE = "radiator-orchestrator-card.js"
PANEL_FILE = "radiator-orchestrator-panel.js"
CARD_URL = f"/{DOMAIN}/{CARD_FILE}"
PANEL_URL = f"/{DOMAIN}/{PANEL_FILE}"
PANEL_PATH = "chauffage"


async def async_register_card(hass: HomeAssistant) -> None:
    integration = await async_get_integration(hass, DOMAIN)
    folder = Path(__file__).parent / "frontend"
    await hass.http.async_register_static_paths(
        [
            StaticPathConfig(CARD_URL, str(folder / CARD_FILE), cache_headers=False),
            StaticPathConfig(PANEL_URL, str(folder / PANEL_FILE), cache_headers=False),
        ]
    )
    # The version in the URL makes browsers fetch the new files after an update.
    version = f"?v={integration.version}"
    add_extra_js_url(hass, CARD_URL + version)
    # Also loaded on dashboards: the overview exists as a card too.
    add_extra_js_url(hass, PANEL_URL + version)
    await panel_custom.async_register_panel(
        hass,
        frontend_url_path=PANEL_PATH,
        webcomponent_name="radiator-orchestrator-panel",
        sidebar_title="Chauffage",
        sidebar_icon="mdi:radiator",
        module_url=PANEL_URL + version,
        require_admin=False,
    )
