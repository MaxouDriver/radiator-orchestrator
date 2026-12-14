"""The VMC heater: a relay heater run on solar surplus in peak hours."""

from dataclasses import replace
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from ro_engine import HeaterInput, Mode, Settings, Snapshot, ZoneInput, compute

PARIS = ZoneInfo("Europe/Paris")
S = Settings()
NOON = datetime(2026, 12, 14, 12, 0, tzinfo=PARIS)
ZONES = (ZoneInput("salon", "Salon", 19.0, 1000, 19.0),)


def snap(now=NOON, grid=-600.0, relay=False, temp=20.0, manual=False, **kw):
    return Snapshot(
        now=now,
        zones=ZONES,
        grid_power=grid,
        radiators_power=0.0,
        heater=HeaterInput(relay_on=relay, temperature=temp, manual=manual),
        **kw,
    )


def carry(plan, snapshot, **kw):
    """Next snapshot, with the heater state the plan passes back."""
    return replace(
        snapshot,
        heater_solar_on=plan.heater_solar_on,
        heater_surplus_since=plan.heater_surplus_since,
        heater_import_since=plan.heater_import_since,
        heater_off_since=plan.heater_off_since,
        heater_on_since=plan.heater_on_since,
        **kw,
    )


def test_not_configured_gives_no_order():
    plan = compute(Snapshot(now=NOON, zones=ZONES, grid_power=-600.0), S)
    assert plan.heater is None


def test_surplus_must_last_five_minutes_before_switching_on():
    first = compute(snap(), S)
    assert first.heater.on is False
    assert first.heater.reason == "Surplus, waiting for it to last"
    later = compute(carry(first, snap(now=NOON + timedelta(minutes=5))), S)
    assert later.heater.on is True
    assert later.heater_solar_on


def test_a_break_in_the_surplus_restarts_the_wait():
    first = compute(snap(), S)
    gone = compute(carry(first, snap(now=NOON + timedelta(minutes=2), grid=100.0)), S)
    back = compute(carry(gone, snap(now=NOON + timedelta(minutes=5))), S)
    assert back.heater.on is False


def test_too_small_surplus_does_nothing():
    assert compute(snap(grid=-300.0), S).heater.reason == "No surplus"


def test_warm_room_keeps_it_off():
    assert compute(snap(temp=21.0), S).heater.on is False


def test_on_heater_counts_its_own_draw_in_the_surplus():
    on = compute(snap(), S)
    on = compute(carry(on, snap(now=NOON + timedelta(minutes=5))), S)
    # Running: the grid shows -100 W, the heater takes 600 W of sun.
    still = compute(carry(on, snap(now=NOON + timedelta(minutes=6), grid=-100.0, relay=True)), S)
    assert still.heater.on is True
    assert still.heater_surplus == 700


def test_import_must_last_before_switching_off():
    running = snap(relay=True, heater_solar_on=True)
    first = compute(replace(running, grid_power=400.0), S)
    assert first.heater.on is True
    later = compute(carry(first, replace(running, now=NOON + timedelta(minutes=5), grid_power=400.0)), S)
    assert later.heater.on is False
    assert later.heater.reason == "Surplus gone (importing)"


def test_rest_after_switch_off():
    off = compute(snap(relay=True, heater_solar_on=True, temp=21.5), S)
    assert off.heater.on is False
    soon = compute(carry(off, snap(now=NOON + timedelta(minutes=2))), S)
    assert soon.heater.reason == "Rest after switch-off"


def test_hysteresis_keeps_it_on_between_the_thresholds():
    plan = compute(snap(relay=True, heater_solar_on=True, temp=21.2, grid=-100.0), S)
    assert plan.heater.on is True


def test_manual_mode_is_left_alone():
    plan = compute(snap(relay=True, manual=True, grid=2000.0), S)
    assert plan.heater.on is None
    assert plan.heater.reason == "Manual mode"


def test_off_peak_switches_it_off():
    night = NOON.replace(hour=23)
    plan = compute(snap(now=night, relay=True, heater_solar_on=True), S)
    assert plan.heater.on is False
    assert plan.heater.reason == "Off-peak: solar only"


def test_away_and_unknown_grid_switch_it_off():
    assert compute(snap(mode=Mode.AWAY), S).heater.reason == "Away"
    assert compute(snap(grid=None), S).heater.reason == "Grid power unknown"


def test_relay_reporting_late_is_not_taken_for_a_switch_off():
    first = compute(snap(), S)
    on = compute(carry(first, snap(now=NOON + timedelta(minutes=5))), S)
    late = compute(carry(on, snap(now=NOON + timedelta(minutes=5, seconds=30))), S)
    assert late.heater.on is True
    gone = compute(carry(late, snap(now=NOON + timedelta(minutes=8))), S)
    assert gone.heater.reason == "Switched off"


def test_switched_off_by_someone_is_not_turned_back_on_at_once():
    plan = compute(snap(relay=False, heater_solar_on=True), S)
    assert plan.heater.on is False
    assert plan.heater.reason == "Switched off"


def test_overload_cut_switches_it_off():
    plan = compute(
        snap(relay=True, heater_solar_on=True,
             overload_cut_until=NOON + timedelta(minutes=3)),
        S,
    )
    assert plan.heater.on is False
    assert plan.heater.reason == "Overload cut"
