"""Diagnostics download: the full snapshot and plan, to share when asking for help."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.core import HomeAssistant

from . import OrchestratorConfigEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: OrchestratorConfigEntry
) -> dict[str, Any]:
    c = entry.runtime_data
    snap = c.snapshot()
    return {
        "config": {**entry.data, **entry.options},
        "zones": {zid: asdict(z) for zid, z in c.zones.items()},
        "runtime": {zid: asdict(r) for zid, r in c.runtime.items()},
        "state": asdict(c.state),
        "settings": asdict(c.settings()),
        "snapshot": asdict(snap),
        "plan": asdict(c.plan) if c.plan else None,
        "last_actions": c.last_actions,
        "warmup_gain": c.warmup_gain,
        "warmup_history": c.warmup_history,
    }
