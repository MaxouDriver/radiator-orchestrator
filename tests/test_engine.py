"""Scenario tests of the decision engine.

Each test reads as a sentence: "on a red day at 07:00, ... the target is ...".
Times are Europe/Paris wall clock, as Home Assistant gives them.
"""

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from ro_engine import (
    BudgetReason,
    Mode,
    Settings,
    Snapshot,
    TempoColor,
    ZoneInput,
    compute,
    requested_target,
    tempo_state,
    morning_start_time,
)

PARIS = ZoneInfo("Europe/Paris")
S = Settings()


def at(y, m, d, hh, mm=0, ss=0):
    return datetime(y, m, d, hh, mm, ss, tzinfo=PARIS)


def zones(temp=19.0, **kw):
    return (
        ZoneInput("bureau", "Bureau", 19.0, 1000, temp, **kw),
        ZoneInput("cuisine", "Cuisine", 19.0, 1000, temp, **kw),
        ZoneInput("salon", "Salon", 19.0, 1000, temp, night_lead_minutes=30, **kw),
        ZoneInput("towel", "Sèche-serviettes", 19.0, 500, temp, **kw),
    )


def snap(now, **kw):
    kw.setdefault("zones", zones())
    kw.setdefault("grid_power", 800.0)
    kw.setdefault("tempo_today", TempoColor.BLUE)
    kw.setdefault("tempo_tomorrow", TempoColor.BLUE)
    return Snapshot(now=now, **kw)


def target(plan, zone_id):
    return next(z for z in plan.zones if z.zone_id == zone_id).target


# --- Targets -----------------------------------------------------------------


def test_daytime_normal_target_is_comfort():
    plan = compute(snap(at(2026, 12, 7, 14)), S)
    assert target(plan, "bureau") == 19.0
    assert plan.zones[0].reason == "Comfort 19.0°C"


def test_night_setback_between_20_and_5():
    plan = compute(snap(at(2026, 12, 7, 23)), S)
    assert target(plan, "bureau") == 17.0
    plan = compute(snap(at(2026, 12, 8, 5, 0)), S)
    assert target(plan, "bureau") == 19.3  # + warm-up overshoot before 06:00
    plan = compute(snap(at(2026, 12, 8, 6, 0)), S)
    assert target(plan, "bureau") == 19.0


def test_inertia_zone_ends_night_30_min_earlier():
    plan = compute(snap(at(2026, 12, 8, 4, 40)), S)
    assert target(plan, "salon") == 19.3
    assert target(plan, "bureau") == 17.0


def test_schedule_entity_overrides_night_hours():
    plan = compute(snap(at(2026, 12, 7, 14), night_from_schedule=True), S)
    assert target(plan, "bureau") == 17.0
    plan = compute(snap(at(2026, 12, 7, 23), night_from_schedule=False), S)
    assert target(plan, "bureau") == 19.0


def test_heat_pump_priority_lowers_target_by_margin():
    plan = compute(snap(at(2026, 12, 7, 10), primary_heat_active=True), S)
    assert target(plan, "bureau") == 18.0


def test_away_uses_away_temperature_and_ignores_heat_pump_margin():
    plan = compute(snap(at(2026, 12, 7, 10), mode=Mode.AWAY, primary_heat_active=True), S)
    assert target(plan, "bureau") == 12.5


# --- Tempo -------------------------------------------------------------------


def test_red_day_peak_lowers_target():
    plan = compute(snap(at(2026, 12, 7, 7), tempo_today=TempoColor.RED), S)
    assert plan.red_now
    assert target(plan, "bureau") == 16.5


def test_red_day_ignores_night_and_heat_pump():
    plan = compute(snap(at(2026, 12, 7, 21), tempo_today=TempoColor.RED, primary_heat_active=True), S)
    assert target(plan, "bureau") == 16.5


def test_preheat_evening_before_red_day():
    plan = compute(snap(at(2026, 12, 7, 23), tempo_tomorrow=TempoColor.RED), S)
    assert plan.preheat
    assert target(plan, "bureau") == 21.5
    assert plan.budget_reason == BudgetReason.OFF_PEAK


def test_preheat_early_morning_of_red_day():
    plan = compute(snap(at(2026, 12, 7, 3), tempo_today=TempoColor.RED), S)
    assert plan.preheat
    assert target(plan, "bureau") == 21.5


def test_unknown_tomorrow_never_preheats():
    plan = compute(snap(at(2026, 12, 7, 23), tempo_tomorrow=TempoColor.UNKNOWN), S)
    assert not plan.preheat
    assert target(plan, "bureau") == 17.0


def test_unknown_today_warns_and_does_not_apply_red():
    plan = compute(snap(at(2026, 12, 7, 10), tempo_today=TempoColor.UNKNOWN), S)
    assert not plan.red_now
    assert any("Tempo" in w for w in plan.warnings)


def test_tempo_saving_off_ignores_red():
    s = Settings(tempo_saving=False)
    assert tempo_state(at(2026, 12, 7, 10), s, TempoColor.RED, TempoColor.RED) == (False, False)


def test_away_on_red_day_keeps_frost_floor():
    plan = compute(snap(at(2026, 12, 7, 10), mode=Mode.AWAY, tempo_today=TempoColor.RED), S)
    # 12.5 - 2.5 = 10.0, exactly the floor
    assert target(plan, "bureau") == 10.0
    s = Settings(tempo_offset=4)
    plan = compute(snap(at(2026, 12, 7, 10), mode=Mode.AWAY, tempo_today=TempoColor.RED), s)
    assert target(plan, "bureau") == 10.0
    assert "Frost floor" in plan.zones[0].reason


# --- Budget and max power ----------------------------------------------------


def test_daytime_smooth_budget_one_radiator():
    plan = compute(snap(at(2026, 12, 7, 14), zones=zones(18.9)), S)
    assert plan.budget_reason == BudgetReason.SMOOTH
    assert plan.heating_budget == 1000


def test_off_peak_full_budget():
    plan = compute(snap(at(2026, 12, 7, 23)), S)
    assert plan.heating_budget == 3500


def test_catch_up_when_room_far_below_target():
    plan = compute(snap(at(2026, 12, 7, 14), zones=zones(18.4),
                        catch_up_gap_since=at(2026, 12, 7, 13, 55)), S)
    assert plan.budget_reason == BudgetReason.CATCH_UP
    assert plan.heating_budget == 3500


def test_catch_up_continues_until_target_reached():
    plan = compute(snap(at(2026, 12, 7, 14), zones=zones(18.7), radiators_power=2000, grid_power=2600,
                        catch_up_running=True), S)
    assert plan.budget_reason == BudgetReason.CATCH_UP
    plan = compute(snap(at(2026, 12, 7, 14), zones=zones(19.1), radiators_power=2000, grid_power=2600,
                        catch_up_running=True), S)
    assert plan.budget_reason == BudgetReason.SMOOTH


def test_radiators_all_on_after_a_restart_do_not_start_a_catch_up():
    # Seen live on 2026-12-13: after a restart VTherm starts every radiator
    # at once (3.35 kW). A 0.25 °C gap must not turn that into a catch-up.
    plan = compute(snap(at(2026, 12, 13, 12, 12), zones=zones(18.75), radiators_power=3354,
                        grid_power=5137), S)
    assert plan.budget_reason == BudgetReason.SMOOTH
    assert plan.heating_budget == S.smooth_budget


def test_max_power_is_base_load_plus_budget():
    # house uses 600 W without radiators, radiators 1000 W -> grid 1600 W
    plan = compute(snap(at(2026, 12, 7, 14), grid_power=1600, radiators_power=1000), S)
    assert plan.base_load == 600
    assert plan.max_power == 1600


def test_max_power_capped_by_overload_limit():
    plan = compute(snap(at(2026, 12, 7, 23), grid_power=4000, radiators_power=0), S)
    assert plan.max_power == 5200


def test_battery_charging_from_grid_counts_in_base_load():
    # 2000 W battery charge + 500 W house = 2500 W base load
    plan = compute(snap(at(2026, 12, 7, 23), grid_power=2500, radiators_power=0), S)
    assert plan.max_power == min(2500 + 3500, 5200)


def test_grid_unknown_falls_back_to_smooth_budget():
    plan = compute(snap(at(2026, 12, 7, 23), grid_power=None), S)
    assert plan.budget_reason == BudgetReason.GRID_UNKNOWN
    assert plan.heating_budget == 1000
    assert plan.max_power == 2500
    assert plan.warnings


def test_radiators_power_unknown_uses_assumed_house_load():
    # grid 3000 W includes radiators we cannot measure: never trust it as base load
    plan = compute(snap(at(2026, 12, 7, 23), grid_power=3000, radiators_power=None), S)
    assert plan.base_load is None
    assert plan.max_power == 5000  # assumed 1500 W + full budget 3500 W
    assert any("Radiators power" in w for w in plan.warnings)


def test_stale_sensor_is_reported_and_ignored_for_catch_up():
    zs = (ZoneInput("bureau", "Bureau", 19.0, 1000, 15.0, temperature_stale=True),)
    plan = compute(snap(at(2026, 12, 7, 14), zones=zs), S)
    assert plan.budget_reason == BudgetReason.SMOOTH
    assert any("Bureau" in w for w in plan.warnings)


def test_held_zone_is_reported_and_excluded():
    zs = (ZoneInput("bureau", "Bureau", 19.0, 1000, 17.0, held=True),
          ZoneInput("cuisine", "Cuisine", 19.0, 1000, 19.0))
    plan = compute(snap(at(2026, 12, 7, 14), zones=zs), S)
    assert plan.zones[0].held
    assert plan.zones[0].reason == "Held (manual)"
    assert plan.budget_reason == BudgetReason.SMOOTH


# --- Solar -------------------------------------------------------------------

SOLAR = Settings(solar_priority=True)


def test_solar_surplus_raises_budget_and_target_when_cooling():
    # exporting 1200 W while radiators draw 0
    plan = compute(snap(at(2026, 12, 7, 13), grid_power=-1200, temperature_trend=-0.3), SOLAR)
    assert plan.solar_surplus == 1200
    assert plan.budget_reason == BudgetReason.SOLAR
    assert plan.heating_budget == 1200
    assert target(plan, "bureau") == 20.0


def test_solar_surplus_counts_power_already_used_by_radiators():
    plan = compute(snap(at(2026, 12, 7, 13), grid_power=-200, radiators_power=1000), SOLAR)
    assert plan.solar_surplus == 1200


def test_no_solar_boost_when_house_warming():
    plan = compute(snap(at(2026, 12, 7, 13), grid_power=-1200, temperature_trend=0.4), SOLAR)
    assert target(plan, "bureau") == 19.0
    assert plan.heating_budget == 1200  # budget still allows using the sun


def test_small_surplus_ignored():
    plan = compute(snap(at(2026, 12, 7, 13), grid_power=-200), SOLAR)
    assert plan.budget_reason == BudgetReason.SMOOTH


def test_solar_disabled_by_default():
    plan = compute(snap(at(2026, 12, 7, 13), grid_power=-1200, temperature_trend=-0.3), S)
    assert plan.budget_reason == BudgetReason.SMOOTH
    assert target(plan, "bureau") == 19.0


def test_solar_on_red_day_stacks_with_tempo():
    plan = compute(snap(at(2026, 12, 7, 13), grid_power=-1200, temperature_trend=-0.3,
                        tempo_today=TempoColor.RED), SOLAR)
    assert target(plan, "bureau") == 17.5


# --- Clock edge cases --------------------------------------------------------


@pytest.mark.parametrize("now", [
    at(2026, 3, 29, 1, 30), at(2026, 3, 29, 3, 30),  # spring forward
    at(2026, 10, 25, 2, 30), at(2026, 10, 25, 3, 30),  # fall back
])
def test_dst_nights_are_still_night(now):
    plan = compute(snap(now), S)
    assert target(plan, "bureau") == 17.0


def test_midnight_is_night_and_off_peak():
    plan = compute(snap(at(2026, 12, 8, 0, 0)), S)
    assert target(plan, "bureau") == 17.0
    assert plan.budget_reason == BudgetReason.OFF_PEAK


# --- reading a thermostat's target --------------------------------------------


def test_shed_radiator_keeps_the_target_it_was_asked_for():
    # VTherm shedding: it shows 13 °C (preset "power") but was asked for 18.5.
    shed = {
        "temperature": 13,
        "preset_mode": "power",
        "requested_state": {"hvac_mode": "heat", "target_temperature": 18.5, "preset": "none"},
    }
    assert requested_target(shed) == 18.5


def test_plain_climate_falls_back_to_its_temperature():
    assert requested_target({"temperature": 19}) == 19.0


def test_missing_or_broken_target_reads_as_none():
    assert requested_target({}) is None
    assert requested_target({"temperature": "n/a"}) is None
    assert requested_target({"requested_state": None, "temperature": 20}) == 20.0


# --- catch-up latch and thermostats that are off ------------------------------


def test_catch_up_keeps_running_until_every_room_reaches_its_target():
    # 14:00, the house was 0.6 °C below: catch-up began. It is now 0.3 °C below
    # and VTherm happens to have only one radiator on at this instant.
    p = compute(
        snap(at(2026, 12, 14, 14), zones=zones(temp=18.7), radiators_power=1000.0,
             catch_up_running=True),
        S,
    )
    assert p.budget_reason == BudgetReason.CATCH_UP
    assert p.heating_budget == S.full_budget


def test_catch_up_ends_once_every_room_has_reached_its_target():
    p = compute(
        snap(at(2026, 12, 14, 14), zones=zones(temp=19.0), radiators_power=1000.0,
             catch_up_running=True),
        S,
    )
    assert p.budget_reason == BudgetReason.SMOOTH


def test_small_gap_without_a_running_catch_up_stays_smooth():
    p = compute(snap(at(2026, 12, 14, 14), zones=zones(temp=18.8), radiators_power=0.0), S)
    assert p.budget_reason == BudgetReason.SMOOTH


def test_a_cold_room_whose_thermostat_is_off_does_not_open_catch_up():
    # Cuisine's VTherm is off and the room is cold: the others must not get
    # the full budget in peak hours because of it.
    z = list(zones(temp=19.0))
    z[1] = ZoneInput("cuisine", "Cuisine", 19.0, 1000, 15.0, thermostat_off=True)
    p = compute(snap(at(2026, 12, 14, 14), zones=tuple(z)), S)
    assert p.budget_reason == BudgetReason.SMOOTH


# --- home battery charging from the grid ---------------------------------------


def test_battery_charging_from_grid_comes_off_the_full_budget_off_peak():
    # 23:00, battery charging at 1200 W from the grid: radiators get 2300 W.
    p = compute(snap(at(2026, 12, 14, 23), radiators_power=0.0, battery_from_grid=1200.0), S)
    assert p.budget_reason == BudgetReason.OFF_PEAK
    assert p.heating_budget == 2300


def test_battery_charging_from_grid_comes_off_catch_up_too():
    p = compute(snap(at(2026, 12, 14, 14), zones=zones(18.0), battery_from_grid=3000.0,
                     catch_up_gap_since=at(2026, 12, 14, 13, 50)), S)
    assert p.budget_reason == BudgetReason.CATCH_UP
    assert p.heating_budget == 500


def test_smooth_budget_never_exceeds_what_the_battery_leaves():
    p = compute(snap(at(2026, 12, 14, 14), battery_from_grid=3000.0), S)
    assert p.budget_reason == BudgetReason.SMOOTH
    assert p.heating_budget == 500


def test_battery_charging_more_than_the_budget_leaves_nothing():
    p = compute(snap(at(2026, 12, 14, 23), battery_from_grid=5000.0), S)
    assert p.heating_budget == 0


def test_battery_discharging_reads_as_zero():
    p = compute(snap(at(2026, 12, 14, 23), battery_from_grid=-800.0), S)
    assert p.heating_budget == S.full_budget


# --- catch-up needs a gap that lasts -------------------------------------------


def test_one_low_reading_does_not_open_catch_up():
    # Seen live on 2026-12-13 16:16: the corridor sensor read 18.0 °C for 5 s
    # (target 18.5, real temperature about 18.15) and opened 3500 W at once.
    p = compute(snap(at(2026, 12, 13, 16, 16), zones=zones(18.4)), S)
    assert p.budget_reason == BudgetReason.SMOOTH
    assert p.heating_budget == S.smooth_budget
    assert p.catch_up_gap_since == at(2026, 12, 13, 16, 16)


def test_gap_seen_for_less_than_five_minutes_stays_smooth():
    p = compute(snap(at(2026, 12, 13, 16, 20), zones=zones(18.4),
                     catch_up_gap_since=at(2026, 12, 13, 16, 16)), S)
    assert p.budget_reason == BudgetReason.SMOOTH
    assert p.catch_up_gap_since == at(2026, 12, 13, 16, 16)


def test_gap_that_lasts_five_minutes_opens_catch_up():
    p = compute(snap(at(2026, 12, 13, 16, 21), zones=zones(18.4),
                     catch_up_gap_since=at(2026, 12, 13, 16, 16)), S)
    assert p.budget_reason == BudgetReason.CATCH_UP
    assert p.heating_budget == S.full_budget


def test_gap_that_closes_starts_the_wait_again():
    p = compute(snap(at(2026, 12, 13, 16, 17), zones=zones(18.7),
                     catch_up_gap_since=at(2026, 12, 13, 16, 16)), S)
    assert p.budget_reason == BudgetReason.SMOOTH
    assert p.catch_up_gap_since is None


# ---------------------------------------------------------------------------
# Tempo colours with dates (integrations that follow the 06:00-06:00 Tempo day)
# ---------------------------------------------------------------------------

from datetime import date  # noqa: E402

from ro_engine import calendar_tempo  # noqa: E402

B, W, R, U = TempoColor.BLUE, TempoColor.WHITE, TempoColor.RED, TempoColor.UNKNOWN


def test_tempo_without_dates_is_read_as_calendar_days():
    assert calendar_tempo(date(2026, 12, 14), (B, None), (R, None)) == (B, R)


def test_tempo_day_sensor_before_6am_is_realigned():
    # 03:00 on the 15th, a red day: the sensor still shows the 14th as "today"
    # and the 15th as "tomorrow". The 15th is today on the calendar.
    today, tomorrow = calendar_tempo(
        date(2026, 12, 15), (B, date(2026, 12, 14)), (R, date(2026, 12, 15))
    )
    assert (today, tomorrow) == (R, U)


def test_night_before_red_day_preheats_with_tempo_day_sensor():
    # Same night: once realigned, 03:00 is the cheap end of the night before
    # the red peak, so pre-heating must be on.
    today, tomorrow = calendar_tempo(
        date(2026, 12, 15), (B, date(2026, 12, 14)), (R, date(2026, 12, 15))
    )
    assert tempo_state(at(2026, 12, 15, 3), S, today, tomorrow) == (False, True)


def test_night_after_red_day_does_not_preheat():
    # 03:00 on the 16th after a red 15th: the sensor's "today" is still the red
    # 15th. Read raw it would pre-heat; realigned it must not.
    today, tomorrow = calendar_tempo(
        date(2026, 12, 16), (R, date(2026, 12, 15)), (B, date(2026, 12, 16))
    )
    assert tempo_state(at(2026, 12, 16, 3), S, today, tomorrow) == (False, False)


def test_tempo_with_dates_in_the_day_is_unchanged():
    today, tomorrow = calendar_tempo(
        date(2026, 12, 14), (B, date(2026, 12, 14)), (R, date(2026, 12, 15))
    )
    assert (today, tomorrow) == (B, R)


# --- Morning start (warm-up timed from the outdoor temperature) ---------------


def night_zones(temp):
    return (
        ZoneInput("bureau", "Bureau", 18.5, 1000, temp),
        ZoneInput("salon", "Salon", 18.5, 1000, temp, night_lead_minutes=30),
    )


def test_without_outdoor_temperature_the_night_ends_at_night_end():
    plan = compute(snap(at(2026, 12, 14, 4, 0), zones=night_zones(17.0)), S)
    assert target(plan, "bureau") == 16.5
    plan = compute(snap(at(2026, 12, 14, 5, 0), zones=night_zones(17.0)), S)
    assert target(plan, "bureau") == 18.8


def test_cold_night_starts_the_warm_up_earlier():
    # 1.5 °C to gain (setback 2 °C, house at 17 °C) at -5 °C outside: 2.0 - 0.04*23.5 = 1.06 °C/h -> ~1h25
    # + 15 min margin: start ~04:20 to be at 18.5 by 06:00.
    z = night_zones(17.0)[0]
    start = morning_start_time(snap(at(2026, 12, 14, 2), outdoor_temperature=-5.0), S, z, 18.5)
    assert abs((start - at(2026, 12, 14, 4, 20)).total_seconds()) < 120
    plan = compute(snap(at(2026, 12, 14, 4, 10), zones=night_zones(17.0), outdoor_temperature=-5.0), S)
    assert target(plan, "bureau") == 16.5
    assert "until 04:" in plan.zones[0].reason
    plan = compute(snap(at(2026, 12, 14, 4, 25), zones=night_zones(17.0), outdoor_temperature=-5.0), S)
    assert target(plan, "bureau") == 18.8
    assert plan.zones[0].reason.startswith("Comfort 18.5°C + Morning warm-up since 04:25")


def test_mild_night_never_ends_later_than_night_end():
    z = night_zones(18.0)[0]
    start = morning_start_time(snap(at(2026, 12, 14, 2), outdoor_temperature=12.0), S, z, 18.5)
    assert start == at(2026, 12, 14, 5)


def test_very_cold_night_starts_no_earlier_than_the_max_lead():
    z = night_zones(13.0)[0]
    start = morning_start_time(snap(at(2026, 12, 14, 1), outdoor_temperature=-15.0), S, z, 18.5)
    assert start == at(2026, 12, 14, 3)


def test_zone_head_start_comes_on_top_of_the_morning_start():
    z = night_zones(13.0)[1]
    start = morning_start_time(snap(at(2026, 12, 14, 1), outdoor_temperature=-15.0), S, z, 18.5)
    assert start == at(2026, 12, 14, 2, 30)


def test_learned_gain_changes_the_start():
    z = night_zones(17.0)[0]
    slow = morning_start_time(
        snap(at(2026, 12, 14, 2), outdoor_temperature=0.0, warmup_gain=1.5), S, z, 18.5)
    fast = morning_start_time(
        snap(at(2026, 12, 14, 2), outdoor_temperature=0.0, warmup_gain=3.0), S, z, 18.5)
    assert slow < fast


def test_warm_up_once_begun_is_not_undone_by_the_room_warming():
    s0 = snap(at(2026, 12, 14, 4, 25), zones=night_zones(17.0), outdoor_temperature=-5.0)
    plan = compute(s0, S)
    assert "bureau" in plan.morning_started
    # Ten minutes later the room is warmer, so a fresh prediction would say
    # "too early"; the warm-up keeps going.
    later = snap(at(2026, 12, 14, 4, 35), zones=night_zones(17.6), outdoor_temperature=-5.0,
                 morning_started=plan.morning_started)
    assert target(compute(later, S), "bureau") == 18.8
    no_memory = snap(at(2026, 12, 14, 4, 35), zones=night_zones(17.6), outdoor_temperature=-5.0)
    assert target(compute(no_memory, S), "bureau") == 16.5


def test_evening_part_of_the_night_is_never_shortened():
    plan = compute(snap(at(2026, 12, 13, 21), zones=night_zones(15.0), outdoor_temperature=-10.0), S)
    assert target(plan, "bureau") == 16.5


def test_morning_start_off_keeps_fixed_night_end():
    from dataclasses import replace
    off = replace(S, morning_start=False)
    plan = compute(snap(at(2026, 12, 14, 4, 30), zones=night_zones(17.0), outdoor_temperature=-5.0), off)
    assert target(plan, "bureau") == 16.5


def test_stale_room_temperature_keeps_fixed_night_end():
    zs = (ZoneInput("bureau", "Bureau", 18.5, 1000, 15.0, temperature_stale=True),)
    plan = compute(snap(at(2026, 12, 14, 4, 30), zones=zs, outdoor_temperature=-5.0), S)
    assert target(plan, "bureau") == 16.5


def test_warm_up_records_when_it_actually_began():
    # The planned start was a while ago (the room cooled one sensor step):
    # the latch keeps the real moment, so the learning can measure from it.
    now = at(2026, 12, 14, 4, 40)
    plan = compute(snap(now, zones=night_zones(16.5), outdoor_temperature=-10.0), S)
    assert plan.morning_started["bureau"] == now


def test_night_end_after_peak_start_keeps_the_warm_up_going():
    from dataclasses import replace
    late = replace(S, night_end=6.5)
    plan = compute(snap(at(2026, 12, 14, 5, 30), zones=night_zones(17.0), outdoor_temperature=-5.0), late)
    assert target(plan, "bureau") == 18.8
    later = snap(at(2026, 12, 14, 6, 1), zones=night_zones(17.3), outdoor_temperature=-5.0,
                 morning_started=plan.morning_started)
    assert target(compute(later, late), "bureau") == 18.5


# --- Warm-up overshoot, catch-up release and time limit -----------------------


def test_no_overshoot_in_away_mode_or_after_peak_start():
    plan = compute(snap(at(2026, 12, 14, 5, 30), mode=Mode.AWAY), S)
    assert "morning" not in plan.zones[0].components
    plan = compute(snap(at(2026, 12, 14, 6, 0)), S)
    assert "morning" not in plan.zones[0].components


def test_overshoot_does_not_count_in_the_catch_up_gap():
    plan = compute(snap(at(2026, 12, 14, 5, 30), zones=zones(19.0)), S)
    assert plan.zones[0].target == 19.3
    assert plan.zones[0].gap == 0.0


def test_gap_carried_from_the_night_waits_five_minutes_after_6am():
    # 05:50, 0.8 °C below: off-peak, the gap is not counted yet.
    p = compute(snap(at(2026, 12, 14, 5, 50), zones=zones(18.2)), S)
    assert p.catch_up_gap_since is None
    p = compute(snap(at(2026, 12, 14, 6, 0), zones=zones(18.2)), S)
    assert p.budget_reason == BudgetReason.SMOOTH
    p = compute(snap(at(2026, 12, 14, 6, 5), zones=zones(18.2),
                     catch_up_gap_since=p.catch_up_gap_since), S)
    assert p.budget_reason == BudgetReason.CATCH_UP


def test_catch_up_ends_within_release_of_the_target():
    # TPI settles 0.1-0.2 °C below the target: that is close enough.
    p = compute(snap(at(2026, 12, 14, 7), zones=zones(18.85),
                     catch_up_since=at(2026, 12, 14, 6, 30)), S)
    assert p.budget_reason == BudgetReason.SMOOTH
    assert p.catch_up_since is None


def test_catch_up_stops_after_45_minutes_and_does_not_restart_until_the_gap_closes():
    p = compute(snap(at(2026, 12, 14, 6, 44), zones=zones(18.5),
                     catch_up_since=at(2026, 12, 14, 6, 0)), S)
    assert p.budget_reason == BudgetReason.CATCH_UP
    p = compute(snap(at(2026, 12, 14, 6, 45), zones=zones(18.5),
                     catch_up_since=at(2026, 12, 14, 6, 0),
                     catch_up_gap_since=at(2026, 12, 14, 5, 59)), S)
    assert p.budget_reason == BudgetReason.SMOOTH
    assert p.catch_up_spent
    # Still 0.5 below an hour later: no new catch-up.
    p = compute(snap(at(2026, 12, 14, 7, 45), zones=zones(18.5), catch_up_spent=True,
                     catch_up_gap_since=at(2026, 12, 14, 6, 0)), S)
    assert p.budget_reason == BudgetReason.SMOOTH
    # The gap closes: armed again.
    p = compute(snap(at(2026, 12, 14, 9), zones=zones(18.9), catch_up_spent=True), S)
    assert not p.catch_up_spent


# --- Overload cut ---------------------------------------------------------------


def test_short_overload_is_left_to_vtherm():
    p = compute(snap(at(2026, 12, 14, 23), grid_power=5600, radiators_power=3000,
                     overload_since=at(2026, 12, 14, 22, 59, 50)), S)
    assert p.budget_reason == BudgetReason.OFF_PEAK
    assert p.overload_since == at(2026, 12, 14, 22, 59, 50)


def test_overload_lasting_30_s_cuts_every_managed_room():
    p = compute(snap(at(2026, 12, 14, 23), grid_power=5600, radiators_power=3000,
                     overload_since=at(2026, 12, 14, 22, 59, 30)), S)
    assert p.overload_cut
    assert p.heating_budget == 0
    assert all(z.target == S.frost_floor for z in p.zones)
    assert p.zones[0].reason.startswith("Overload cut until 23:05")


def test_overload_cut_holds_then_ends():
    until = at(2026, 12, 14, 23, 5)
    p = compute(snap(at(2026, 12, 14, 23, 3), grid_power=900, overload_cut_until=until), S)
    assert p.overload_cut
    p = compute(snap(at(2026, 12, 14, 23, 5), grid_power=900, overload_cut_until=until), S)
    assert not p.overload_cut
    assert p.overload_cut_until is None


# --- Prediction with the power actually available -----------------------------


def test_battery_charging_at_night_starts_the_warm_up_earlier():
    z = night_zones(17.0)[0]
    free = morning_start_time(snap(at(2026, 12, 14, 2), zones=zones(17.0), outdoor_temperature=0.0), S, z, 18.5)
    busy = morning_start_time(snap(at(2026, 12, 14, 2), zones=zones(17.0), outdoor_temperature=0.0,
                                   battery_from_grid=1500.0), S, z, 18.5)
    assert busy < free


def test_overload_without_the_radiators_only_warns():
    # Water heater + battery over the limit, radiators idle: cutting them
    # would change nothing.
    p = compute(snap(at(2026, 12, 14, 23), grid_power=5600, radiators_power=0,
                     overload_since=at(2026, 12, 14, 22, 50)), S)
    assert not p.overload_cut
    assert p.overload_since is None
    assert any("without the radiators" in w for w in p.warnings)


def test_running_overload_cut_is_not_extended():
    until = at(2026, 12, 14, 23, 5)
    p = compute(snap(at(2026, 12, 14, 23, 4), grid_power=5600, radiators_power=3000,
                     overload_cut_until=until, overload_since=at(2026, 12, 14, 22, 59)), S)
    assert p.overload_cut_until == until


def test_overload_cut_does_not_lead_to_a_peak_catch_up():
    # 10:00, cut under way: rooms 0.8 °C below. Once it ends, no catch-up.
    p = compute(snap(at(2026, 12, 14, 10, 3), zones=zones(18.2), grid_power=900, radiators_power=0,
                     overload_cut_until=at(2026, 12, 14, 10, 5),
                     catch_up_gap_since=at(2026, 12, 14, 9, 50)), S)
    assert p.overload_cut and p.catch_up_spent and p.catch_up_gap_since is None
    p = compute(snap(at(2026, 12, 14, 10, 15), zones=zones(18.2), grid_power=900,
                     catch_up_spent=p.catch_up_spent,
                     catch_up_gap_since=at(2026, 12, 14, 10, 5)), S)
    assert p.budget_reason == BudgetReason.SMOOTH


def test_spent_catch_up_rearms_if_the_house_gets_far_too_cold():
    p = compute(snap(at(2026, 12, 14, 15), zones=zones(17.4), catch_up_spent=True,
                     catch_up_gap_since=at(2026, 12, 14, 14, 50)), S)
    assert p.budget_reason == BudgetReason.CATCH_UP
