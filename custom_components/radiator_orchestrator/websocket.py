"""Websocket feed of the "Chauffage" panel.

``radiator_orchestrator/subscribe`` sends ``Controller.insights()`` at once,
then after every run of the orchestrator, at most every THROTTLE seconds
(it runs on every grid reading, a few seconds apart).
"""

from __future__ import annotations

import time
from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.event import async_call_later

from .const import DOMAIN
from .controller import Controller, signal_update

THROTTLE = 15.0


def _controller(hass: HomeAssistant, entry_id: str | None) -> Controller | None:
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.state is not ConfigEntryState.LOADED:
            continue
        if entry_id is None or entry.entry_id == entry_id:
            return entry.runtime_data
    return None


@callback
def async_register(hass: HomeAssistant) -> None:
    websocket_api.async_register_command(hass, ws_subscribe)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/subscribe",
        vol.Optional("entry_id"): str,
    }
)
@callback
def ws_subscribe(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    controller = _controller(hass, msg.get("entry_id"))
    if controller is None:
        connection.send_error(msg["id"], "not_found", "Radiator Orchestrator is not set up")
        return
    entry_id = controller.entry.entry_id
    last = 0.0
    pending: CALLBACK_TYPE | None = None

    @callback
    def send(*_: Any) -> None:
        nonlocal last, pending
        wait = THROTTLE - (time.monotonic() - last)
        if wait > 0:
            if pending is None:
                pending = async_call_later(hass, wait, flush)
            return
        # Looked up each time: a reload replaces the controller.
        current = _controller(hass, entry_id)
        if current is None:
            return
        last = time.monotonic()
        connection.send_message(websocket_api.event_message(msg["id"], current.insights()))

    @callback
    def flush(_now: Any) -> None:
        nonlocal pending
        pending = None
        send()

    unsub = async_dispatcher_connect(hass, signal_update(entry_id), send)

    @callback
    def unsubscribe() -> None:
        unsub()
        if pending is not None:
            pending()

    connection.subscriptions[msg["id"]] = unsubscribe
    connection.send_result(msg["id"])
    send()
