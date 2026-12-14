"""The journal behind the "Chauffage" panel, fed a simulated night."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from ro_engine import Settings, Snapshot, TempoColor, ZoneInput, compute
from ro_journal import Journal

PARIS = ZoneInfo("Europe/Paris")
S = Settings(night_setback=1.5)


def zones(temp):
    return (
        ZoneInput("bureau", "Bureau", 18.5, 1000, temp),
        ZoneInput("salon", "Salon", 18.5, 1000, temp, night_lead_minutes=30),
    )


def night(journal, start, end, outdoor=4.0, step=timedelta(minutes=1)):
    """Run the engine minute by minute with a crude house: it cools 0.3 °C/h
    and warms 1.6 °C/h while some target is above the room temperature."""
    temp, now, plans = 18.5, start, []
    started = {}
    while now < end:
        snap = Snapshot(
            now=now, zones=zones(round(temp, 2)), grid_power=900.0,
            radiators_power=0.0, tempo_today=TempoColor.BLUE,
            tempo_tomorrow=TempoColor.BLUE, outdoor_temperature=outdoor,
            morning_started=started,
        )
        plan = compute(snap, S)
        started = plan.morning_started
        journal.observe(snap, plan, S)
        heating = any(z.target > temp + 0.05 for z in plan.zones)
        temp += (1.6 if heating else -0.3) * step.total_seconds() / 3600
        plans.append(plan)
        now += step
    return plans


def at(d, hh, mm=0):
    return datetime(2026, 12, d, hh, mm, tzinfo=PARIS)


def test_night_decisions_are_recorded_in_order():
    j = Journal()
    night(j, at(14, 19), at(15, 8))
    kinds = [(d["kind"], d.get("reason")) for d in j.decisions]
    assert ("budget", "off_peak") in kinds  # 22:00
    targets = [d for d in j.decisions if d["kind"] == "targets"]
    # 20:00: every room down by the setback.
    first = targets[0]
    assert first["t"].startswith("2026-12-14T20:00")
    assert {z["to"] for z in first["zones"]} == {17.0}
    assert all(z["components"].get("night") == -1.5 for z in first["zones"])


def test_morning_report_follows_the_warm_up():
    j = Journal()
    night(j, at(14, 19), at(15, 12, 5))
    assert len(j.mornings) == 1
    m = j.mornings[0]
    assert m["day"] == "2026-12-15"
    assert m["target"] == 18.5
    start = datetime.fromisoformat(m["start"])
    # The salon leaves the night first, 30 min before the others, at night.
    assert at(15, 3) <= start < at(15, 5)
    assert m["outdoor"] == 4.0
    assert m["temp_at_peak"] is not None
    assert m["reached"] is not None
    assert datetime.fromisoformat(m["reached"]) < at(15, 6, 30)


def test_samples_every_five_minutes_and_payload():
    j = Journal()
    night(j, at(14, 19), at(15, 8))
    p = j.payload(at(15, 8))
    ts = [datetime.fromisoformat(s["t"]) for s in p["samples"]]
    assert all(b - a == timedelta(minutes=5) for a, b in zip(ts, ts[1:]))
    assert ts[0] == at(14, 19)
    s = p["samples"][0]
    assert abs(s["temp"] - 18.5) < 0.05 and s["target"] == 18.5 and s["budget"] == 1000
    assert p["grid_peak"]["w"] == 900
    assert p["overload_cuts"] == 0


def test_grid_peak_between_runs_is_kept():
    j = Journal()
    night(j, at(14, 19), at(14, 19, 10))
    j.note_grid(at(14, 19, 12), 5300.0)
    night(j, at(14, 19, 13), at(14, 19, 20))
    p = j.payload(at(14, 19, 20))
    assert p["grid_peak"] == {"w": 5300, "t": at(14, 19, 10).isoformat()}


def test_store_round_trip_keeps_the_open_morning():
    j = Journal()
    night(j, at(14, 19), at(15, 5, 30))
    data = j.to_store()
    k = Journal()
    k.load(data)
    assert k._morning is not None and k._morning.start is not None
    night(k, at(15, 5, 30), at(15, 12, 5))
    assert len(k.mornings) == 1


def test_backfill_only_adds_older_samples():
    j = Journal()
    night(j, at(14, 19), at(14, 19, 30))
    j.backfill([
        {"t": at(14, 18).isoformat(), "temp": 18.2},
        {"t": at(14, 19).isoformat(), "temp": 99.0},
    ])
    assert j.samples[0]["t"] == at(14, 18).isoformat()
    assert all(s["temp"] != 99.0 for s in j.samples)
