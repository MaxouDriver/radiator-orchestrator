"""UI configuration: one hub, then one sub-entry ("zone") per thermostat."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    OptionsFlow,
    SubentryFlowResult,
)
from homeassistant.core import callback
from homeassistant.helpers import selector

from .const import (
    CONF_BATTERY_GRID,
    CONF_CLIMATE,
    CONF_COMFORT_SCHEDULE,
    CONF_GRID_POWER,
    CONF_HEATER_MANUAL,
    CONF_HEATER_SWITCH,
    CONF_HEATER_TEMPERATURE,
    CONF_NIGHT_LEAD,
    CONF_OUTDOOR_TEMP,
    CONF_PRIMARY_HEAT,
    CONF_RADIATOR_POWER,
    CONF_RADIATORS_POWER,
    CONF_TEMPERATURE,
    CONF_TEMPO_TODAY,
    CONF_TEMPO_TOMORROW,
    CONF_TREND,
    DOMAIN,
    SUBENTRY_ZONE,
)


def _entity(domains: list[str], device_class: str | None = None) -> selector.EntitySelector:
    cfg: dict[str, Any] = {"domain": domains}
    if device_class:
        cfg["device_class"] = device_class
    return selector.EntitySelector(selector.EntitySelectorConfig(**cfg))


def _hub_schema(defaults: dict[str, Any]) -> vol.Schema:
    def opt(key: str):
        if defaults.get(key):
            return vol.Optional(key, description={"suggested_value": defaults[key]})
        return vol.Optional(key)

    return vol.Schema(
        {
            vol.Required(CONF_GRID_POWER, default=defaults.get(CONF_GRID_POWER, vol.UNDEFINED)):
                _entity(["sensor"], "power"),
            opt(CONF_RADIATORS_POWER): _entity(["sensor"], "power"),
            opt(CONF_TEMPO_TODAY): _entity(["sensor", "select", "input_select"]),
            opt(CONF_TEMPO_TOMORROW): _entity(["sensor", "select", "input_select"]),
            opt(CONF_COMFORT_SCHEDULE): _entity(["schedule", "binary_sensor", "input_boolean"]),
            opt(CONF_PRIMARY_HEAT): _entity(
                ["binary_sensor", "input_boolean", "switch", "climate"]
            ),
            opt(CONF_TREND): _entity(["sensor"]),
            opt(CONF_BATTERY_GRID): _entity(["sensor"], "power"),
            opt(CONF_OUTDOOR_TEMP): _entity(["sensor", "weather"]),
            opt(CONF_HEATER_SWITCH): _entity(["switch", "input_boolean"]),
            opt(CONF_HEATER_TEMPERATURE): _entity(["sensor"], "temperature"),
            opt(CONF_HEATER_MANUAL): _entity(["input_boolean", "binary_sensor", "switch"]),
        }
    )


class OrchestratorConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(title="Radiator Orchestrator", data=user_input)
        return self.async_show_form(step_id="user", data_schema=_hub_schema({}))

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return OrchestratorOptionsFlow()

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        return {SUBENTRY_ZONE: ZoneSubentryFlow}


class OrchestratorOptionsFlow(OptionsFlow):
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        current = {**self.config_entry.data, **self.config_entry.options}
        return self.async_show_form(step_id="init", data_schema=_hub_schema(current))


def _zone_schema(defaults: dict[str, Any]) -> vol.Schema:
    temp_key = (
        vol.Optional(CONF_TEMPERATURE, description={"suggested_value": defaults[CONF_TEMPERATURE]})
        if defaults.get(CONF_TEMPERATURE)
        else vol.Optional(CONF_TEMPERATURE)
    )
    return vol.Schema(
        {
            vol.Required("name", default=defaults.get("name", vol.UNDEFINED)): str,
            vol.Required(CONF_CLIMATE, default=defaults.get(CONF_CLIMATE, vol.UNDEFINED)):
                _entity(["climate"]),
            temp_key: _entity(["sensor"], "temperature"),
            vol.Required(CONF_RADIATOR_POWER, default=defaults.get(CONF_RADIATOR_POWER, 1000)):
                selector.NumberSelector(
                    selector.NumberSelectorConfig(min=0, max=5000, step=50, unit_of_measurement="W")
                ),
            vol.Required(CONF_NIGHT_LEAD, default=defaults.get(CONF_NIGHT_LEAD, 0)):
                selector.NumberSelector(
                    selector.NumberSelectorConfig(min=0, max=180, step=5, unit_of_measurement="min")
                ),
        }
    )


class ZoneSubentryFlow(ConfigSubentryFlow):
    """Add or edit one room: which Versatile Thermostat it drives."""

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        if user_input is not None:
            name = user_input.pop("name")
            return self.async_create_entry(title=name, data=user_input)
        return self.async_show_form(step_id="user", data_schema=_zone_schema({}))

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        subentry = self._get_reconfigure_subentry()
        if user_input is not None:
            name = user_input.pop("name")
            return self.async_update_and_abort(
                self._get_entry(), subentry, title=name, data=user_input
            )
        defaults = {"name": subentry.title, **subentry.data}
        return self.async_show_form(step_id="reconfigure", data_schema=_zone_schema(defaults))
