"""Pure decision engine of Radiator Orchestrator.

This module has NO Home Assistant import on purpose: it takes a snapshot of
the house (temperatures, time, Tempo colours, grid power...) and returns a
plan (one target temperature per zone, a power budget for the radiators and
the reasons behind every number). Everything here is deterministic and
covered by ``tests/test_engine.py``.

Division of work with Versatile Thermostat (VTherm):
- VTherm regulates each room: it decides when the radiator heats (TPI cycles),
  handles its own safety mode and window detection, and sheds radiators when
  the house would exceed its "max power".
- The orchestrator decides WHAT each room should aim for (target temperature)
  and HOW MUCH power the radiators may use together (it publishes the
  "max power" sensor that VTherm reads).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from enum import StrEnum
from typing import Any


def requested_target(attributes: Mapping[str, Any]) -> float | None:
    """Target a thermostat was asked for, ignoring VTherm's own overrides.

    While VTherm sheds a radiator (preset "power") or applies its safety or
    window logic, the ``temperature`` attribute shows the temporary value
    (e.g. 13 °C), not the one the orchestrator set. VTherm keeps the asked-for
    value in ``requested_state``; read that first so a shed is neither taken
    for a manual change nor "corrected" every minute.
    """
    requested = attributes.get("requested_state")
    value = requested.get("target_temperature") if isinstance(requested, Mapping) else None
    if value is None:
        value = attributes.get("temperature")
    try:
        return None if value is None else float(value)
    except (TypeError, ValueError):
        return None


class TempoColor(StrEnum):
    BLUE = "blue"
    WHITE = "white"
    RED = "red"
    UNKNOWN = "unknown"


class Mode(StrEnum):
    NORMAL = "normal"
    AWAY = "away"


class BudgetReason(StrEnum):
    OFF_PEAK = "off_peak"
    SMOOTH = "smooth"
    CATCH_UP = "catch_up"
    SOLAR = "solar"
    GRID_UNKNOWN = "grid_unknown"
    OVERLOAD_CUT = "overload_cut"


@dataclass(frozen=True)
class Settings:
    """Tunable values. Defaults reproduce the user's previous automation."""

    # Power (W)
    full_budget: float = 3500.0
    smooth_budget: float = 1000.0
    overload_limit: float = 5200.0
    # The contract's power (the meter trips above it). Shown on the panel;
    # overload_limit stays below it to keep a margin.
    subscription_power: float = 6000.0
    base_load_fallback: float = 1500.0
    # Hours (local wall clock). Peak = smooth budget applies.
    peak_start: int = 6
    peak_end: int = 22
    night_start: float = 20.0
    night_end: float = 5.0
    # Temperatures (°C)
    away_temperature: float = 12.5
    night_setback: float = 2.0
    tempo_offset: float = 2.5
    primary_heat_margin: float = 1.0
    catch_up_gap: float = 0.5
    # Minutes the catch-up gap must last before the full budget opens. The
    # corridor sensor flickers every few seconds; the old automation only
    # looked every 5 minutes, so a single low reading never opened it.
    catch_up_confirm_minutes: float = 5.0
    # Catch-up ends once every room is within this of its target. VTherm's TPI
    # slows down near the target and often settles a little below it: waiting
    # for the exact target kept the full budget on for hours in peak.
    catch_up_release: float = 0.2
    # Longest catch-up in peak hours, minutes. Past it, back to the smooth
    # budget until the gap has closed (no new catch-up before that).
    catch_up_max_minutes: float = 45.0
    # A spent catch-up is armed again if a room falls this far below its
    # target anyway (the smooth budget cannot hold the house).
    catch_up_rearm_gap: float = 1.5
    frost_floor: float = 10.0
    solar_max_boost: float = 1.0
    # Switches
    tempo_saving: bool = True
    solar_priority: bool = False
    # Solar: minimum surplus (W) before solar is used at all
    solar_min_surplus: float = 300.0
    # Morning start: end the night early enough for the rooms to be back at
    # their day target when the peak hours begin (peak_start), from the indoor
    # and outdoor temperatures. The night never ends later than night_end, and
    # never earlier than morning_max_lead hours before peak_start.
    morning_start: bool = True
    morning_max_lead: float = 3.0
    # Heat lost per hour per degree between the day target and outdoors
    # (°C/h per °C). Slows the predicted warm-up when it is cold outside.
    heat_loss: float = 0.04
    # Spare time added to the predicted warm-up, minutes.
    morning_margin_minutes: float = 15.0
    # During the morning warm-up (before peak_start) aim this much above the
    # target: TPI then runs at full power to the end, and its slow last
    # tenths happen in off-peak hours instead of opening a catch-up at 06:00.
    morning_overshoot: float = 0.3
    # Overload cut: grid above overload_limit for this long (VTherm's own
    # shedding had its chance) puts every managed room to the frost floor,
    # for overload_cut_minutes.
    overload_cut_seconds: float = 30.0
    overload_cut_minutes: float = 5.0
    # The cut only acts if the radiators draw at least this much (W): cutting
    # them while another load is over the limit would change nothing.
    overload_cut_min_radiators: float = 200.0
    # VMC heater: a relay heater (no thermostat) run on solar surplus in peak
    # hours. Its own power, W, and the room temperatures it works between.
    heater_control: bool = False
    heater_power: float = 600.0
    heater_on_below: float = 21.0
    heater_off_above: float = 21.5
    # Export (W, own draw included) that must last heater_on_delay_minutes.
    heater_min_surplus: float = 450.0
    heater_on_delay_minutes: float = 5.0
    # Once on, import above this for heater_off_delay_minutes switches it off.
    heater_off_import: float = 300.0
    heater_off_delay_minutes: float = 5.0
    # Rest after a switch-off before it may start again.
    heater_min_off_minutes: float = 5.0


# Warm-up speed (°C/h) with every radiator on and nothing lost outdoors, used
# until the controller has learned the house's own figure. Measured on
# 2026-12-14: 16.4 -> 18.5 °C at ~1.4 °C/h with 3.8 °C outside.
DEFAULT_WARMUP_GAIN = 2.0


@dataclass(frozen=True)
class ZoneInput:
    zone_id: str
    name: str
    base_target: float
    radiator_power: float
    temperature: float | None = None
    temperature_stale: bool = False
    # Minutes this zone ends its night setback early (inertia head start).
    night_lead_minutes: int = 0
    # Zone is excluded from orchestration (manual hold or switched off).
    held: bool = False
    # Its thermostat is not heating (VTherm off or unavailable): it cannot use
    # the budget, so it must not open the catch-up budget for the others.
    thermostat_off: bool = False


@dataclass(frozen=True)
class HeaterInput:
    """The VMC heater: a relay, the room it warms, and the manual-mode flag."""

    relay_on: bool
    temperature: float | None = None
    # Someone switched it on by hand: the orchestrator leaves it alone.
    manual: bool = False


@dataclass(frozen=True)
class HeaterOrder:
    on: bool | None  # None = leave the relay as it is
    reason: str


@dataclass(frozen=True)
class Snapshot:
    now: datetime
    zones: tuple[ZoneInput, ...]
    mode: Mode = Mode.NORMAL
    tempo_today: TempoColor = TempoColor.UNKNOWN
    tempo_tomorrow: TempoColor = TempoColor.UNKNOWN
    # Total grid power, W. Positive = import, negative = export. None = unknown.
    grid_power: float | None = None
    # Power drawn by all radiators right now, W (measured). None = unknown.
    radiators_power: float | None = 0.0
    # A cheaper heat source (heat pump) is available and running its schedule.
    primary_heat_active: bool = False
    # Night setback from an HA schedule entity. None = use settings hours.
    night_from_schedule: bool | None = None
    # Indoor temperature trend, °C per hour (negative = house cooling down).
    temperature_trend: float | None = None
    # Power the home battery is charging from the grid, W (0 when it is not).
    # It is taken off the full budget so the house stays under the contract.
    battery_from_grid: float = 0.0
    # The previous run was in catch-up. Catch-up then lasts until every room
    # has reached its target, as the old automation did once its boost began.
    catch_up_running: bool = False
    # Since when the catch-up gap has been seen without a break (from the
    # previous plan). None = not seen at the previous run.
    catch_up_gap_since: datetime | None = None
    # Outdoor temperature, °C. None = unknown: the night ends at night_end.
    outdoor_temperature: float | None = None
    # Learned warm-up speed (see DEFAULT_WARMUP_GAIN). None = default.
    warmup_gain: float | None = None
    # Zones whose morning warm-up has begun, and when (from the previous plan):
    # once begun it is never undone by the room getting warmer.
    morning_started: Mapping[str, datetime] = field(default_factory=dict)
    # Catch-up state from the previous plan: when the running one began, and
    # whether its time ran out (no new catch-up until the gap has closed).
    catch_up_since: datetime | None = None
    catch_up_spent: bool = False
    # Overload state from the previous plan.
    overload_since: datetime | None = None
    overload_cut_until: datetime | None = None
    # VMC heater (None = not configured) and its state from the previous plan.
    heater: HeaterInput | None = None
    heater_solar_on: bool = False
    heater_surplus_since: datetime | None = None
    heater_import_since: datetime | None = None
    heater_off_since: datetime | None = None
    heater_on_since: datetime | None = None


@dataclass
class ZonePlan:
    zone_id: str
    name: str
    target: float
    held: bool
    components: dict[str, float] = field(default_factory=dict)
    reasons: list[str] = field(default_factory=list)
    gap: float | None = None
    # Planned end of tonight's setback for this zone (morning start), if any.
    morning_start: datetime | None = None
    # Its morning warm-up has begun (the night setback is over for today).
    morning_begun: bool = False

    @property
    def reason(self) -> str:
        return " + ".join(self.reasons) if self.reasons else "Normal"


@dataclass
class Plan:
    zones: list[ZonePlan]
    heating_budget: float
    budget_reason: BudgetReason
    max_power: float
    base_load: float | None
    red_now: bool
    preheat: bool
    solar_surplus: float
    warnings: list[str] = field(default_factory=list)
    # Since when the catch-up gap has lasted (passed back in the next snapshot).
    catch_up_gap_since: datetime | None = None
    # Zones whose morning warm-up has begun (passed back in the next snapshot).
    morning_started: dict[str, datetime] = field(default_factory=dict)
    # Predicted warm-up speed this morning, °C/h (None = no outdoor reading).
    warmup_rate: float | None = None
    catch_up_since: datetime | None = None
    catch_up_spent: bool = False
    overload_since: datetime | None = None
    overload_cut_until: datetime | None = None
    # VMC heater order and its state (passed back in the next snapshot).
    heater: HeaterOrder | None = None
    heater_surplus: float = 0.0
    heater_solar_on: bool = False
    heater_surplus_since: datetime | None = None
    heater_import_since: datetime | None = None
    heater_off_since: datetime | None = None
    heater_on_since: datetime | None = None

    @property
    def overload_cut(self) -> bool:
        return self.budget_reason == BudgetReason.OVERLOAD_CUT

    @property
    def summary(self) -> str:
        parts = [z.name + " " + f"{z.target:.1f}°C" for z in self.zones if not z.held]
        head = f"Budget {self.heating_budget:.0f} W ({self.budget_reason.value})"
        if self.warnings:
            head += " ⚠ " + "; ".join(self.warnings)
        return head + " | " + ", ".join(parts)


# ---------------------------------------------------------------------------
# Time helpers
# ---------------------------------------------------------------------------


def _hour_float(now: datetime) -> float:
    return now.hour + now.minute / 60


def _in_window(h: float, start: float, end: float) -> bool:
    """True if h is in [start, end), windows may cross midnight."""
    if start == end:
        return False
    if start < end:
        return start <= h < end
    return h >= start or h < end


def tempo_state(now: datetime, s: Settings, today: TempoColor, tomorrow: TempoColor) -> tuple[bool, bool]:
    """Return (red_now, preheat).

    ``today``/``tomorrow`` are CALENDAR days (as published by the Tempo APIs).
    A red peak runs 06:00-22:00 of a red calendar day. The cheap hours before it
    are 22:00-24:00 of the previous day (tomorrow is red) and 00:00-06:00 of the
    red day itself (today is red). An unknown colour never triggers anything.
    """
    if not s.tempo_saving:
        return False, False
    h = _hour_float(now)
    red_now = today == TempoColor.RED and _in_window(h, s.peak_start, s.peak_end)
    preheat = (h >= s.peak_end and tomorrow == TempoColor.RED) or (
        h < s.peak_start and today == TempoColor.RED
    )
    return red_now, preheat


def calendar_tempo(
    calendar_day: date,
    today: tuple[TempoColor, date | None],
    tomorrow: tuple[TempoColor, date | None],
) -> tuple[TempoColor, TempoColor]:
    """Return the colours of ``calendar_day`` and the day after it.

    Each input is a sensor's colour with the date it applies to, when the
    sensor gives one (a ``date`` attribute). Some integrations follow the
    Tempo day, 06:00 to 06:00: between midnight and 06:00 their "today" is
    still yesterday's colour and their "tomorrow" is today's. The dates put
    each colour back on its calendar day. Without dates the sensors are taken
    as calendar days, as before. A day no sensor covers is unknown.
    """
    if today[1] is None and tomorrow[1] is None:
        return today[0], tomorrow[0]
    by_day = {d: c for c, d in (today, tomorrow) if d is not None}
    next_day = calendar_day + timedelta(days=1)
    return (
        by_day.get(calendar_day, TempoColor.UNKNOWN),
        by_day.get(next_day, TempoColor.UNKNOWN),
    )


# ---------------------------------------------------------------------------
# Targets
# ---------------------------------------------------------------------------


def power_share(snap: Snapshot, s: Settings) -> float:
    """Share of the radiators' power the night budget allows (battery off it)."""
    total = sum(z.radiator_power for z in snap.zones if not z.held) or s.full_budget
    battery = max(snap.battery_from_grid or 0.0, 0.0)
    return min(1.0, max(0.3, (s.full_budget - battery) / total))


def warmup_rate(gain: float, s: Settings, target: float, outdoor: float,
                share: float = 1.0) -> float:
    """Predicted warm-up speed, °C/h: slower the colder it is outside, and
    slower when part of the power is taken (battery charging)."""
    return max(0.2, gain * share - s.heat_loss * (target - outdoor))


def morning_start_time(snap: Snapshot, s: Settings, zone: ZoneInput, day_target: float) -> datetime | None:
    """When this zone's night must end to be at day_target by peak_start.

    None when it cannot be predicted (feature off, schedule-driven night, no
    outdoor or fresh room temperature): the night then ends at night_end.
    """
    if (
        not s.morning_start
        or snap.night_from_schedule is not None
        or snap.outdoor_temperature is None
        or zone.temperature is None
        or zone.temperature_stale
    ):
        return None
    gain = snap.warmup_gain or DEFAULT_WARMUP_GAIN
    rate = warmup_rate(gain, s, day_target, snap.outdoor_temperature, power_share(snap, s))
    hours = max(0.0, day_target - zone.temperature) / rate + s.morning_margin_minutes / 60
    day = snap.now.replace(hour=0, minute=0, second=0, microsecond=0)
    deadline = day + timedelta(hours=s.peak_start)
    latest = day + timedelta(hours=min(s.night_end, s.peak_start))
    earliest = deadline - timedelta(hours=s.morning_max_lead)
    start = min(max(deadline - timedelta(hours=hours), earliest), latest)
    # The zone's own head start (inertia) comes on top.
    return start - timedelta(minutes=zone.night_lead_minutes)


def _morning_started(snap: Snapshot, s: Settings, zone: ZoneInput, day_target: float,
                     ) -> tuple[bool, datetime | None]:
    """(warm-up begun, when) for the morning part of the night.

    ``when`` is the moment the warm-up began once it has (not the planned
    time, which moves with every sensor step), else the planned start.
    The morning part runs until the night ends (night_end, or peak_start if
    later), so the evening part of the night is never shortened.
    """
    h = _hour_float(snap.now)
    if s.night_end < s.night_start and h >= max(s.peak_start, s.night_end):
        return False, None
    began = snap.morning_started.get(zone.zone_id)
    if began is not None and snap.now - began < timedelta(hours=12):
        return True, began
    start = morning_start_time(snap, s, zone, day_target)
    if start is None:
        return False, None
    if snap.now >= start:
        return True, snap.now
    return False, start


def _zone_night(snap: Snapshot, s: Settings, zone: ZoneInput) -> bool:
    if snap.night_from_schedule is not None:
        night = snap.night_from_schedule
        if not night or zone.night_lead_minutes <= 0:
            return night
        # Schedule-driven: lead handled by ending the night earlier.
    h = _hour_float(snap.now)
    end = (s.night_end - zone.night_lead_minutes / 60) % 24
    if snap.night_from_schedule is not None:
        # Schedule says night; only cut it short within the lead window.
        return not _in_window(h, end, s.night_end)
    return _in_window(h, s.night_start, end)


def _solar_surplus(snap: Snapshot) -> float:
    """Power the radiators could use without importing from the grid."""
    if snap.grid_power is None:
        return 0.0
    return max(0.0, (snap.radiators_power or 0.0) - snap.grid_power)


def zone_target(snap: Snapshot, s: Settings, zone: ZoneInput, red_now: bool, preheat: bool,
                solar_boost: float) -> ZonePlan:
    away = snap.mode == Mode.AWAY
    base = s.away_temperature if away else zone.base_target
    comp: dict[str, float] = {"base": base}
    reasons: list[str] = ["Away" if away else "Comfort " + f"{base:.1f}°C"]
    morning_begun, morning_at = False, None

    if red_now:
        comp["tempo"] = -s.tempo_offset
        reasons.append(f"Red day -{s.tempo_offset:g}°C")
    elif preheat:
        comp["tempo"] = s.tempo_offset
        reasons.append(f"Pre-heat before red day +{s.tempo_offset:g}°C")
    else:
        morning_begun, morning_at = _morning_started(snap, s, zone, base)
        if _zone_night(snap, s, zone) and not morning_begun:
            comp["night"] = -s.night_setback
            text = f"Night -{s.night_setback:g}°C"
            if morning_at is not None and morning_at > snap.now:
                text += f" until {morning_at:%H:%M}"
            reasons.append(text)
        elif morning_begun and morning_at is not None and _zone_night(snap, s, zone):
            reasons.append(f"Morning warm-up since {morning_at:%H:%M}")
        if (
            s.morning_overshoot > 0
            and not away
            and "night" not in comp
            and _hour_float(snap.now) < s.peak_start
            and (morning_begun or _in_window(
                _hour_float(snap.now),
                (s.night_end - zone.night_lead_minutes / 60) % 24,
                s.peak_start,
            ))
        ):
            comp["morning"] = s.morning_overshoot
            reasons.append(f"Warm-up +{s.morning_overshoot:g}°C before peak")
        if snap.primary_heat_active and not away:
            comp["primary_heat"] = -s.primary_heat_margin
            reasons.append(f"Heat pump first -{s.primary_heat_margin:g}°C")

    if solar_boost > 0:
        comp["solar"] = solar_boost
        reasons.append(f"Solar +{solar_boost:g}°C")

    target = sum(comp.values())
    if target < s.frost_floor:
        comp["frost_floor"] = s.frost_floor - target
        target = s.frost_floor
        reasons.append(f"Frost floor {s.frost_floor:g}°C")

    # The gap drives the catch-up budget. It ignores the solar boost: being
    # below a solar-raised target must never pull power from the grid.
    gap = None
    if zone.temperature is not None and not zone.temperature_stale:
        gap = round(target - comp.get("solar", 0.0) - comp.get("morning", 0.0)
                    - zone.temperature, 2)

    return ZonePlan(
        zone_id=zone.zone_id,
        name=zone.name,
        target=round(target, 1),
        held=zone.held,
        components=comp,
        reasons=(["Held (manual)"] if zone.held else reasons),
        gap=gap,
        morning_start=morning_at,
        morning_begun=morning_begun,
    )


# ---------------------------------------------------------------------------
# VMC heater
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _HeaterState:
    solar_on: bool = False
    surplus_since: datetime | None = None
    import_since: datetime | None = None
    off_since: datetime | None = None
    # When the orchestrator switched it on: the relay may report a little late.
    on_since: datetime | None = None


# The relay must show "on" within this time after being switched on, or it is
# taken for switched off by someone.
HEATER_REPORT_SECONDS = 120


def heater_surplus(snap: Snapshot, s: Settings) -> float:
    """Export the VMC heater could use, its own draw included (W, >= 0)."""
    if snap.grid_power is None:
        return 0.0
    own = s.heater_power if snap.heater is not None and snap.heater.relay_on else 0.0
    return max(0.0, own - snap.grid_power)


def decide_heater(
    snap: Snapshot, s: Settings, peak: bool, cut: bool
) -> tuple[HeaterOrder | None, _HeaterState]:
    """Run the VMC heater on solar surplus during peak hours.

    It comes before the radiators' solar boost: once it runs, its draw shows
    on the grid and the radiators only see what is left.
    """
    h = snap.heater
    now = snap.now
    st = _HeaterState(
        snap.heater_solar_on, snap.heater_surplus_since,
        snap.heater_import_since, snap.heater_off_since, snap.heater_on_since,
    )
    if h is None:
        return None, _HeaterState()
    if h.manual:
        return HeaterOrder(None, "Manual mode"), _HeaterState(
            solar_on=h.relay_on, off_since=st.off_since
        )

    def off(reason: str) -> tuple[HeaterOrder, _HeaterState]:
        was_on = h.relay_on or st.solar_on
        return HeaterOrder(False, reason), _HeaterState(
            off_since=now if was_on else st.off_since
        )

    if cut:
        return off("Overload cut")
    if snap.mode == Mode.AWAY:
        return off("Away")
    if not peak:
        return off("Off-peak: solar only")
    if snap.grid_power is None:
        return off("Grid power unknown")
    if h.temperature is None:
        return off("No room temperature")
    temp = h.temperature
    surplus = heater_surplus(snap, s)

    if st.solar_on and not h.relay_on:
        if st.on_since is not None and now - st.on_since < timedelta(
            seconds=HEATER_REPORT_SECONDS
        ):
            return HeaterOrder(True, "Solar surplus"), st
        # Switched off by someone (or the write failed): rest, then start again.
        return off("Switched off")
    if st.solar_on:
        if temp >= s.heater_off_above:
            return off(f"Room warm ({temp:.1f}°C)")
        if snap.grid_power > s.heater_off_import:
            since = st.import_since or now
            if now - since >= timedelta(minutes=s.heater_off_delay_minutes):
                return off("Surplus gone (importing)")
            return HeaterOrder(True, "Importing, waiting before cut"), replace(
                st, import_since=since, surplus_since=None
            )
        return HeaterOrder(True, "Solar surplus"), replace(
            st, import_since=None, surplus_since=None
        )

    if temp >= s.heater_on_below:
        return HeaterOrder(False, f"Room warm enough ({temp:.1f}°C)"), replace(
            st, surplus_since=None
        )
    if st.off_since is not None and now - st.off_since < timedelta(
        minutes=s.heater_min_off_minutes
    ):
        return HeaterOrder(False, "Rest after switch-off"), replace(st, surplus_since=None)
    if surplus >= s.heater_min_surplus:
        since = st.surplus_since or now
        if now - since >= timedelta(minutes=s.heater_on_delay_minutes):
            return HeaterOrder(True, "Solar surplus"), _HeaterState(
                solar_on=True, off_since=st.off_since, on_since=now
            )
        return HeaterOrder(False, "Surplus, waiting for it to last"), replace(
            st, surplus_since=since
        )
    return HeaterOrder(False, "No surplus"), replace(st, surplus_since=None)


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------


def compute(snap: Snapshot, s: Settings) -> Plan:
    warnings: list[str] = []
    red_now, preheat = tempo_state(snap.now, s, snap.tempo_today, snap.tempo_tomorrow)
    if s.tempo_saving and snap.tempo_today == TempoColor.UNKNOWN:
        warnings.append("Tempo colour of today unknown")

    surplus = _solar_surplus(snap)
    smallest = min((z.radiator_power for z in snap.zones), default=0.0)
    solar_on = s.solar_priority and surplus >= max(s.solar_min_surplus, 0.0)
    # Store solar heat only if the house is losing heat (or the trend is unknown
    # and there is enough surplus to run at least one radiator).
    solar_boost = 0.0
    if solar_on and surplus >= smallest and snap.mode != Mode.AWAY:
        losing = snap.temperature_trend is None or snap.temperature_trend < 0
        if losing:
            solar_boost = s.solar_max_boost

    zones = [zone_target(snap, s, z, red_now, preheat, solar_boost) for z in snap.zones]

    stale = [z.name for z in snap.zones if z.temperature is None or z.temperature_stale]
    if stale:
        warnings.append("No fresh temperature for " + ", ".join(stale))

    # --- Heating budget --------------------------------------------------
    h = _hour_float(snap.now)
    off = {z.zone_id for z in snap.zones if z.thermostat_off}
    active = [z for z in zones if not z.held and z.gap is not None and z.zone_id not in off]
    max_gap = max((z.gap for z in active), default=0.0)
    peak = _in_window(h, s.peak_start, s.peak_end)
    in_peak = peak and not preheat
    # A room far below its target must stay there for a few minutes before it
    # counts: one low reading of a noisy sensor must not open the full budget.
    # Only peak hours count: off-peak already has the full budget, and a gap
    # carried over from the night must not open catch-up the minute peak begins.
    gap_since = (
        (snap.catch_up_gap_since or snap.now)
        if in_peak and max_gap >= s.catch_up_gap
        else None
    )
    gap_confirmed = gap_since is not None and (
        snap.now - gap_since >= timedelta(minutes=s.catch_up_confirm_minutes)
    )
    # Catch-up latch: runs until every room is within catch_up_release of its
    # target, for at most catch_up_max_minutes; then none until the gap closes.
    gap_closed = max_gap <= s.catch_up_release
    running_since = snap.catch_up_since or (snap.now if snap.catch_up_running else None)
    spent = snap.catch_up_spent and not gap_closed and max_gap < s.catch_up_rearm_gap
    timed_out = running_since is not None and (
        snap.now - running_since >= timedelta(minutes=s.catch_up_max_minutes)
    )
    if timed_out:
        spent = True
    catch_up_since: datetime | None = None
    if in_peak and not spent and not gap_closed:
        if running_since is not None:
            catch_up_since = running_since
        elif gap_confirmed:
            catch_up_since = snap.now

    # Overload cut: the grid above the limit for overload_cut_seconds while
    # the radiators draw power (unknown radiator power counts as drawing).
    # A running cut is never extended: once it ends, the radiators are back
    # and a new overload must last overload_cut_seconds again.
    cut_until = snap.overload_cut_until
    if cut_until is not None and snap.now >= cut_until:
        cut_until = None
    radiators_drawing = (
        snap.radiators_power is None or snap.radiators_power >= s.overload_cut_min_radiators
    )
    over = (
        cut_until is None
        and snap.grid_power is not None
        and snap.grid_power > s.overload_limit
        and radiators_drawing
    )
    overload_since = (snap.overload_since or snap.now) if over else None
    if overload_since is not None and (
        snap.now - overload_since >= timedelta(seconds=s.overload_cut_seconds)
    ):
        cut_until = snap.now + timedelta(minutes=s.overload_cut_minutes)
        overload_since = None
    if (
        snap.grid_power is not None
        and snap.grid_power > s.overload_limit
        and not radiators_drawing
    ):
        warnings.append("Grid above the overload limit without the radiators")
    if cut_until is not None:
        # The rooms cooled because of the cut: that must not open a catch-up
        # in peak hours once it ends.
        gap_since = None
        catch_up_since = None
        spent = True

    # Battery charging from the grid comes off the full budget, and the smooth
    # budget never exceeds what is left (as the old automation did).
    battery = max(snap.battery_from_grid or 0.0, 0.0)
    full = max(s.full_budget - battery, 0.0)
    smooth = min(s.smooth_budget, full)

    if cut_until is not None:
        budget, reason = 0.0, BudgetReason.OVERLOAD_CUT
        warnings.append(f"Overload: radiators cut until {cut_until:%H:%M}")
        catch_up_since = None
    elif snap.grid_power is None:
        # VTherm reads the same grid sensor and cannot shed blind: stay small,
        # off-peak too (the water heater may be running).
        budget, reason = smooth, BudgetReason.GRID_UNKNOWN
        warnings.append("Grid power unknown: smooth budget only")
    elif not in_peak:
        budget, reason = full, BudgetReason.OFF_PEAK
    elif catch_up_since is not None:
        # Catch-up: a room is far below its target. The latch follows the
        # previous run, not the measured radiator power: VTherm cycles
        # radiators on and off (rarely all on at the instant of a run), and
        # starts them all at once after a restart, which must not open the
        # full budget by itself.
        budget, reason = full, BudgetReason.CATCH_UP
    else:
        budget, reason = smooth, BudgetReason.SMOOTH

    if cut_until is not None:
        for zp in zones:
            if not zp.held:
                zp.components = {**zp.components, "overload_cut": s.frost_floor - zp.target}
                zp.target = round(s.frost_floor, 1)
                zp.reasons = [f"Overload cut until {cut_until:%H:%M}"]

    if solar_on and reason in (BudgetReason.SMOOTH, BudgetReason.CATCH_UP):
        solar_budget = min(surplus, full)
        if solar_budget > budget:
            budget, reason = solar_budget, BudgetReason.SOLAR

    # --- Max power published to VTherm ------------------------------------
    # VTherm sheds radiators when (house power + radiator power) > max power.
    # max power = what the house uses WITHOUT the radiators + radiator budget,
    # never above the overload limit (contract / breaker protection).
    if snap.grid_power is None or snap.radiators_power is None:
        # Without both measures the house load is a guess: use the fallback.
        if snap.radiators_power is None:
            warnings.append("Radiators power unknown: assumed house load used")
        base_load = None
        max_power = min(s.base_load_fallback + budget, s.overload_limit)
    else:
        base_load = max(0.0, snap.grid_power - snap.radiators_power)
        max_power = min(base_load + budget, s.overload_limit)

    heater, hs = decide_heater(snap, s, peak, cut_until is not None)

    return Plan(
        heater=heater,
        heater_surplus=round(heater_surplus(snap, s)),
        heater_solar_on=hs.solar_on,
        heater_surplus_since=hs.surplus_since,
        heater_import_since=hs.import_since,
        heater_off_since=hs.off_since,
        heater_on_since=hs.on_since,
        zones=zones,
        heating_budget=round(budget),
        budget_reason=reason,
        max_power=round(max_power),
        base_load=None if base_load is None else round(base_load),
        red_now=red_now,
        preheat=preheat,
        solar_surplus=round(surplus),
        warnings=warnings,
        catch_up_gap_since=gap_since,
        catch_up_since=catch_up_since,
        catch_up_spent=spent,
        overload_since=overload_since,
        overload_cut_until=cut_until,
        morning_started={
            z.zone_id: z.morning_start for z in zones if z.morning_begun and z.morning_start
        },
        warmup_rate=(
            None
            if snap.outdoor_temperature is None or not snap.zones
            else round(
                warmup_rate(
                    snap.warmup_gain or DEFAULT_WARMUP_GAIN,
                    s,
                    max(z.base_target for z in snap.zones),
                    snap.outdoor_temperature,
                    power_share(snap, s),
                ),
                2,
            )
        ),
    )
