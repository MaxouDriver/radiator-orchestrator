"""The single controller: reads Home Assistant, runs the engine, applies the plan.

Only this class talks to Versatile Thermostat. Entities never decide anything:
they show what the controller computed (sensors) or feed it settings
(numbers, switches, select, datetime).
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from typing import Any

from homeassistant.components.climate import ATTR_TEMPERATURE, HVACMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import CALLBACK_TYPE, Context, Event, HomeAssistant, State, callback
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.debounce import Debouncer
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import (
    async_call_later,
    async_track_state_change_event,
    async_track_time_interval,
)
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import (
    CONF_BATTERY_GRID,
    CONF_CLIMATE,
    CONF_COMFORT_SCHEDULE,
    CONF_GRID_POWER,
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
    EVENT_DECISION,
    GRID_STALE_MINUTES,
    LOGGER,
    MODE_AWAY,
    MODE_NORMAL,
    OUTDOOR_STALE_MINUTES,
    SENSOR_STALE_MINUTES,
    STARTUP_GRACE_SECONDS,
    SUBENTRY_ZONE,
    TARGET_TOLERANCE,
    TEMPO_ALIASES,
    TICK_SECONDS,
)
from .engine import (
    DEFAULT_WARMUP_GAIN,
    BudgetReason,
    Mode,
    Plan,
    Settings,
    Snapshot,
    TempoColor,
    ZoneInput,
    calendar_tempo,
    compute,
    requested_target,
)

STORAGE_VERSION = 1
# Learning of the warm-up speed: weight of each new morning, and the bounds
# outside which a measure is taken for a glitch rather than for the house.
WARMUP_LEARN_WEIGHT = 0.3
WARMUP_GAIN_BOUNDS = (0.5, 6.0)
WARMUP_MIN_RISE = 0.7  # °C: smaller warm-ups say too little
WARMUP_MAX_HOURS = 5.0

BAD_STATES = (STATE_UNAVAILABLE, STATE_UNKNOWN, None, "")


def signal_update(entry_id: str) -> str:
    return f"{DOMAIN}_{entry_id}_update"


@dataclass
class ZoneConfig:
    zone_id: str  # = subentry id
    name: str
    climate: str
    temperature: str | None
    radiator_power: float
    night_lead: int


@dataclass
class ZoneRuntime:
    base_target: float = 19.0
    managed: bool = True
    hold_until: datetime | None = None
    last_applied: float | None = None


@dataclass
class Warmup:
    """A morning warm-up being measured (every zone started, none held)."""

    started: datetime
    start_temp: float
    target: float
    outdoor_sum: float = 0.0
    outdoor_n: int = 0


@dataclass
class ControllerState:
    settings: dict[str, Any] = field(default_factory=dict)
    mode: str = MODE_NORMAL
    away_until: datetime | None = None
    apply: bool = False  # False = observation mode (computes, never writes)
    hold_hours: float = 2.0


class Controller:
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.conf: dict[str, Any] = {**entry.data, **entry.options}
        self.zones: dict[str, ZoneConfig] = {}
        for sub in entry.subentries.values():
            if sub.subentry_type != SUBENTRY_ZONE:
                continue
            self.zones[sub.subentry_id] = ZoneConfig(
                zone_id=sub.subentry_id,
                name=sub.title,
                climate=sub.data[CONF_CLIMATE],
                temperature=sub.data.get(CONF_TEMPERATURE),
                radiator_power=float(sub.data.get(CONF_RADIATOR_POWER, 1000)),
                night_lead=int(sub.data.get(CONF_NIGHT_LEAD, 0)),
            )
        self.runtime: dict[str, ZoneRuntime] = {z: ZoneRuntime() for z in self.zones}
        self.state = ControllerState()
        self.plan: Plan | None = None
        self.snap: Snapshot | None = None  # inputs of the last plan, for display
        self.last_run: datetime | None = None
        self.last_actions: list[str] = []
        self._ready = False
        self._our_contexts: set[str] = set()
        self._unsubs: list[CALLBACK_TYPE] = []
        self._debouncer = Debouncer(
            hass, LOGGER, cooldown=5, immediate=False, function=self.async_run
        )
        # Learned warm-up speed (°C/h with no loss), kept across restarts.
        self._store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}.learning"
        )
        self.warmup_gain: float | None = None
        self.warmup_history: list[dict[str, Any]] = []
        self._warmup: Warmup | None = None
        # Morning warm-ups under way, saved so a restart does not undo them.
        self._saved_morning: dict[str, datetime] = {}

    # ------------------------------------------------------------------ setup

    async def async_start(self) -> None:
        stored = await self._store.async_load() or {}
        gain = stored.get("warmup_gain")
        self.warmup_gain = float(gain) if gain is not None else None
        self.warmup_history = list(stored.get("history", []))[-20:]
        for zone_id, when in (stored.get("morning_started") or {}).items():
            began = dt_util.parse_datetime(when)
            if zone_id in self.zones and began is not None:
                self._saved_morning[zone_id] = began
        watched = [
            e
            for e in (
                self.conf.get(CONF_GRID_POWER),
                self.conf.get(CONF_TEMPO_TODAY),
                self.conf.get(CONF_TEMPO_TOMORROW),
                self.conf.get(CONF_COMFORT_SCHEDULE),
                self.conf.get(CONF_PRIMARY_HEAT),
            )
            if e
        ]
        watched += [z.temperature for z in self.zones.values() if z.temperature]
        if watched:
            self._unsubs.append(
                async_track_state_change_event(self.hass, watched, self._on_input)
            )
        climates = [z.climate for z in self.zones.values()]
        if climates:
            self._unsubs.append(
                async_track_state_change_event(self.hass, climates, self._on_climate)
            )
        self._unsubs.append(
            async_track_time_interval(
                self.hass, self._on_tick, timedelta(seconds=TICK_SECONDS)
            )
        )
        # Startup grace: let entities restore and the radiators report first.
        self._unsubs.append(
            async_call_later(self.hass, STARTUP_GRACE_SECONDS, self._on_ready)
        )

    async def async_stop(self) -> None:
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        self._debouncer.async_cancel()

    @callback
    def _on_ready(self, _now: datetime) -> None:
        self._ready = True
        self.hass.async_create_task(self.async_run())

    @callback
    def _on_tick(self, _now: datetime) -> None:
        if self._ready:
            self.hass.async_create_task(self.async_run())

    @callback
    def _on_input(self, _event: Event) -> None:
        if self._ready:
            self.hass.async_create_task(self._debouncer.async_call())

    @callback
    def _on_climate(self, event: Event) -> None:
        """Detect a target changed by someone else and put the zone on hold."""
        new: State | None = event.data.get("new_state")
        old: State | None = event.data.get("old_state")
        if new is None or old is None:
            return
        # A reload or a radio drop passes through unavailable: nobody touched
        # the target, so it must not put the room on hold.
        if new.state in BAD_STATES or old.state in BAD_STATES:
            return
        before, after = requested_target(old.attributes), requested_target(new.attributes)
        if before is None or after is None:
            return
        # Compare what was asked for, not what VTherm applies: a shed or a
        # safety override changes ``temperature`` without anyone touching it.
        if before == after:
            return
        if new.context.id in self._our_contexts:
            return
        if not self.state.apply:
            return  # in observation mode every change is someone else's
        for zone in self.zones.values():
            if zone.climate == new.entity_id:
                until = dt_util.utcnow() + timedelta(hours=self.state.hold_hours)
                self.runtime[zone.zone_id].hold_until = until
                LOGGER.info("%s: target changed manually, hold until %s", zone.name, until)
        self.request_refresh()

    @callback
    def request_refresh(self) -> None:
        if self._ready:
            self.hass.async_create_task(self._debouncer.async_call())

    # ----------------------------------------------------------- read inputs

    def _state(self, entity_id: str | None) -> State | None:
        if not entity_id:
            return None
        st = self.hass.states.get(entity_id)
        if st is None or st.state in BAD_STATES:
            return None
        return st

    def _float(self, entity_id: str | None, max_age_min: float | None = None) -> float | None:
        st = self._state(entity_id)
        if st is None:
            return None
        if max_age_min is not None:
            seen = getattr(st, "last_reported", None) or st.last_updated
            if dt_util.utcnow() - seen > timedelta(minutes=max_age_min):
                return None
        try:
            return float(st.state)
        except ValueError:
            return None

    def _tempo(self, entity_id: str | None) -> tuple[TempoColor, date | None]:
        """The sensor's colour, and the day it applies to when it says so."""
        st = self._state(entity_id)
        if st is None:
            return TempoColor.UNKNOWN, None
        colour = TempoColor(TEMPO_ALIASES.get(st.state.strip().lower(), "unknown"))
        day = dt_util.parse_date(str(st.attributes.get("date") or ""))
        return colour, day

    def _tempo_days(self, now: datetime) -> tuple[TempoColor, TempoColor]:
        return calendar_tempo(
            now.date(),
            self._tempo(self.conf.get(CONF_TEMPO_TODAY)),
            self._tempo(self.conf.get(CONF_TEMPO_TOMORROW)),
        )

    def _zone_input(self, zone: ZoneConfig) -> ZoneInput:
        rt = self.runtime[zone.zone_id]
        temp: float | None
        stale = False
        if zone.temperature:
            temp = self._float(zone.temperature)
            fresh = self._float(zone.temperature, SENSOR_STALE_MINUTES)
            stale = temp is not None and fresh is None
        else:
            st = self._state(zone.climate)
            temp = None
            if st is not None:
                try:
                    temp = float(st.attributes.get("current_temperature"))
                except (TypeError, ValueError):
                    temp = None
        held = (not rt.managed) or (
            rt.hold_until is not None and dt_util.utcnow() < rt.hold_until
        )
        return ZoneInput(
            zone_id=zone.zone_id,
            name=zone.name,
            base_target=rt.base_target,
            radiator_power=zone.radiator_power,
            temperature=temp,
            temperature_stale=stale,
            night_lead_minutes=zone.night_lead,
            held=held,
            thermostat_off=self._thermostat_off(zone),
        )

    def _thermostat_off(self, zone: ZoneConfig) -> bool:
        st = self._state(zone.climate)
        return st is None or st.state != HVACMode.HEAT

    def _primary_heat(self) -> bool:
        st = self._state(self.conf.get(CONF_PRIMARY_HEAT))
        return st is not None and st.state in ("on", "heat", "heating", "true")

    def _night_from_schedule(self) -> bool | None:
        st = self._state(self.conf.get(CONF_COMFORT_SCHEDULE))
        if st is None:
            return None
        return st.state == "off"  # schedule = comfort periods; off = night

    def _outdoor(self) -> float | None:
        entity_id = self.conf.get(CONF_OUTDOOR_TEMP)
        if entity_id and entity_id.startswith("weather."):
            st = self._state(entity_id)
            try:
                return float(st.attributes.get("temperature")) if st else None
            except (TypeError, ValueError):
                return None
        return self._float(entity_id, OUTDOOR_STALE_MINUTES)

    def settings(self) -> Settings:
        return replace(Settings(), **self.state.settings)

    def snapshot(self) -> Snapshot:
        radiators = self._float(self.conf.get(CONF_RADIATORS_POWER))
        now = dt_util.now()
        tempo_today, tempo_tomorrow = self._tempo_days(now)
        return Snapshot(
            now=now,
            zones=tuple(self._zone_input(z) for z in self.zones.values()),
            mode=Mode.AWAY if self.state.mode == MODE_AWAY else Mode.NORMAL,
            tempo_today=tempo_today,
            tempo_tomorrow=tempo_tomorrow,
            grid_power=self._float(self.conf.get(CONF_GRID_POWER), GRID_STALE_MINUTES),
            radiators_power=radiators,
            primary_heat_active=self._primary_heat(),
            night_from_schedule=self._night_from_schedule(),
            temperature_trend=self._float(self.conf.get(CONF_TREND)),
            # Unknown or unavailable reads as 0, as the old automation did.
            battery_from_grid=self._float(self.conf.get(CONF_BATTERY_GRID)) or 0.0,
            catch_up_running=(
                self.plan is not None and self.plan.budget_reason == BudgetReason.CATCH_UP
            ),
            catch_up_gap_since=self.plan.catch_up_gap_since if self.plan else None,
            outdoor_temperature=self._outdoor(),
            warmup_gain=self.warmup_gain,
            morning_started=(
                dict(self.plan.morning_started) if self.plan else dict(self._saved_morning)
            ),
        )

    # ------------------------------------------------------------------- run

    async def async_run(self) -> None:
        self._check_away_return()
        snap = self.snapshot()
        plan = compute(snap, self.settings())
        self.plan = plan
        self.snap = snap
        self.last_run = dt_util.utcnow()
        self._update_issues(plan)
        if self.state.apply:
            await self._apply(plan)
            self._learn_warmup(snap, plan)
        if plan.morning_started != self._saved_morning:
            self._saved_morning = dict(plan.morning_started)
            self._save()
        async_dispatcher_send(self.hass, signal_update(self.entry.entry_id))

    def _check_away_return(self) -> None:
        until = self.state.away_until
        if self.state.mode == MODE_AWAY and until is not None and dt_util.utcnow() >= until:
            LOGGER.info("Away return time reached, back to normal")
            self.state.mode = MODE_NORMAL
            self.state.away_until = None

    async def _apply(self, plan: Plan) -> None:
        actions: list[str] = []
        for zp in plan.zones:
            if zp.held:
                continue
            zone = self.zones[zp.zone_id]
            st = self._state(zone.climate)
            if st is None or st.state != HVACMode.HEAT:
                continue  # VTherm off or unavailable: leave it alone
            current = requested_target(st.attributes)
            if current is not None and abs(current - zp.target) < TARGET_TOLERANCE:
                continue
            ctx = Context()
            self._our_contexts.add(ctx.id)
            if len(self._our_contexts) > 200:
                self._our_contexts = set(list(self._our_contexts)[-100:])
            try:
                await self.hass.services.async_call(
                    "climate",
                    "set_temperature",
                    {"entity_id": zone.climate, ATTR_TEMPERATURE: zp.target},
                    blocking=True,
                    context=ctx,
                )
            except Exception as err:  # noqa: BLE001 - keep the other zones going
                LOGGER.warning("%s: could not set target: %s", zone.name, err)
                continue
            self.runtime[zp.zone_id].last_applied = zp.target
            msg = f"{zone.name}: {current} -> {zp.target}°C ({zp.reason})"
            actions.append(msg)
            self.hass.bus.async_fire(
                EVENT_DECISION,
                {
                    "zone": zone.name,
                    "entity_id": zone.climate,
                    "from": current,
                    "to": zp.target,
                    "reason": zp.reason,
                    "budget": plan.heating_budget,
                },
                context=ctx,
            )
        if actions:
            self.last_actions = actions

    def _learn_warmup(self, snap: Snapshot, plan: Plan) -> None:
        """Measure each morning warm-up and adjust the predicted speed.

        A warm-up is measured from the moment every managed zone has started
        until every one of them is back at its target. The speed seen, plus
        what the outdoor cold took (heat_loss), gives the house's warm-up gain.
        """
        s = self.settings()
        by_id = {z.zone_id: z for z in snap.zones}
        zones = [
            zp for zp in plan.zones
            if not zp.held
            and not by_id[zp.zone_id].thermostat_off
            and by_id[zp.zone_id].temperature is not None
            and not by_id[zp.zone_id].temperature_stale
        ]
        if not zones or snap.mode == Mode.AWAY:
            self._warmup = None
            return
        temps = [by_id[zp.zone_id].temperature for zp in zones]
        w = self._warmup
        if w is None:
            if all(zp.zone_id in plan.morning_started for zp in zones):
                started = max(plan.morning_started[zp.zone_id] for zp in zones)
                # Only a warm-up that begins now: not one found under way after
                # a restart, whose start temperature is unknown.
                if snap.now - started <= timedelta(minutes=5):
                    self._warmup = Warmup(
                        started=snap.now,
                        start_temp=min(temps),
                        target=max(zp.target for zp in zones),
                    )
            return
        if snap.outdoor_temperature is not None:
            w.outdoor_sum += snap.outdoor_temperature
            w.outdoor_n += 1
        hours = (snap.now - w.started).total_seconds() / 3600
        if hours > WARMUP_MAX_HOURS:
            self._warmup = None
            return
        if any(t < zp.target - 0.1 for t, zp in zip(temps, zones, strict=True)):
            return
        self._warmup = None
        rise = min(temps) - w.start_temp
        if rise < WARMUP_MIN_RISE or hours < 0.25 or w.outdoor_n == 0:
            return
        outdoor = w.outdoor_sum / w.outdoor_n
        seen = rise / hours + s.heat_loss * (w.target - outdoor)
        if not WARMUP_GAIN_BOUNDS[0] <= seen <= WARMUP_GAIN_BOUNDS[1]:
            LOGGER.info("Warm-up measure ignored: %.2f °C/h gain looks wrong", seen)
            return
        old = self.warmup_gain or DEFAULT_WARMUP_GAIN
        self.warmup_gain = round(old + WARMUP_LEARN_WEIGHT * (seen - old), 3)
        self.warmup_history = (self.warmup_history + [{
            "date": w.started.isoformat(),
            "rise": round(rise, 2),
            "hours": round(hours, 2),
            "outdoor": round(outdoor, 1),
            "gain_seen": round(seen, 3),
            "gain": self.warmup_gain,
        }])[-20:]
        LOGGER.info(
            "Morning warm-up: +%.1f °C in %.2f h at %.1f °C outside; gain %.2f -> %.2f",
            rise, hours, outdoor, old, self.warmup_gain,
        )
        self._save()

    def _save(self) -> None:
        self._store.async_delay_save(
            lambda: {
                "warmup_gain": self.warmup_gain,
                "history": self.warmup_history,
                "morning_started": {
                    zone_id: when.isoformat() for zone_id, when in self._saved_morning.items()
                },
            },
            10,
        )

    def _update_issues(self, plan: Plan) -> None:
        issue_id = f"warnings_{self.entry.entry_id}"
        sensor_warnings = [w for w in plan.warnings if not w.startswith("Tempo")]
        if sensor_warnings:
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                issue_id,
                is_fixable=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key="degraded",
                translation_placeholders={"details": "; ".join(sensor_warnings)},
            )
        else:
            ir.async_delete_issue(self.hass, DOMAIN, issue_id)

    # ------------------------------------------------------------- settings

    @callback
    def set_setting(self, key: str, value: Any) -> None:
        self.state.settings[key] = value
        self.request_refresh()
