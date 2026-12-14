"""What the orchestrator did, kept for the "Chauffage" panel.

Pure Python like the engine (no Home Assistant import), fed by the controller
after every run:

- **samples**: one point every 5 minutes over the last day (room
  temperature, target sent, budget, radiators power, grid peak, outdoor);
- **decisions**: what changed and why (budget reason, targets, mode,
  warnings), newest last;
- **mornings**: one report per morning warm-up (start, temperature at the
  start of peak hours, when the target was reached, heating spent in peak
  hours on catch-up).

Everything is plain data (dicts, ISO strings) so it can be saved in a
``Store`` and sent to the frontend as is.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

BUCKET_MINUTES = 5
KEEP_SAMPLES_HOURS = 26
KEEP_DECISIONS_HOURS = 48
KEEP_DECISIONS = 150
KEEP_MORNINGS = 14
# A morning report is closed at this hour: the warm-up and its catch-up are over.
MORNING_CLOSE_HOUR = 12
# Within this of the day target counts as reached (sensor steps are ~0.06 °C).
REACHED_TOLERANCE = 0.1
TARGET_CHANGE = 0.05
# Longest step counted as catch-up time (a gap between runs is not heating).
MAX_STEP = timedelta(minutes=5)


def bucket_start(when: datetime) -> datetime:
    return when.replace(minute=when.minute - when.minute % BUCKET_MINUTES, second=0, microsecond=0)


def _iso(when: datetime | None) -> str | None:
    return when.isoformat() if when is not None else None


def _parse(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value))
    except ValueError:
        return None


def _round(value: float | None, digits: int = 0) -> float | None:
    if value is None:
        return None
    return round(value, digits) if digits else round(value)


@dataclass
class _Bucket:
    """Running averages of one 5-minute bucket."""

    start: datetime
    temp_sum: float = 0.0
    temp_n: int = 0
    radiators_sum: float = 0.0
    radiators_n: int = 0
    outdoor_sum: float = 0.0
    outdoor_n: int = 0
    target: float | None = None
    budget: float | None = None
    reason: str | None = None
    grid_max: float | None = None

    def grid(self, value: float | None) -> None:
        if value is not None and (self.grid_max is None or value > self.grid_max):
            self.grid_max = value

    def as_sample(self) -> dict[str, Any]:
        return {
            "t": self.start.isoformat(),
            "temp": round(self.temp_sum / self.temp_n, 2) if self.temp_n else None,
            "target": self.target,
            "budget": _round(self.budget),
            "radiators": round(self.radiators_sum / self.radiators_n) if self.radiators_n else None,
            "grid_max": _round(self.grid_max),
            "outdoor": round(self.outdoor_sum / self.outdoor_n, 1) if self.outdoor_n else None,
            "reason": self.reason,
        }


@dataclass
class _Morning:
    """The morning being followed (one per calendar day)."""

    day: str
    target: float | None = None
    start: datetime | None = None
    start_temp: float | None = None
    outdoor: float | None = None
    temp_at_peak: float | None = None
    reached: datetime | None = None
    peak_catch_up: timedelta = field(default_factory=timedelta)

    def as_dict(self) -> dict[str, Any]:
        return {
            "day": self.day,
            "target": self.target,
            "start": _iso(self.start),
            "start_temp": self.start_temp,
            "outdoor": self.outdoor,
            "temp_at_peak": self.temp_at_peak,
            "reached": _iso(self.reached),
            "peak_catch_up_minutes": round(self.peak_catch_up.total_seconds() / 60),
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> _Morning:
        return cls(
            day=d["day"],
            target=d.get("target"),
            start=_parse(d.get("start")),
            start_temp=d.get("start_temp"),
            outdoor=d.get("outdoor"),
            temp_at_peak=d.get("temp_at_peak"),
            reached=_parse(d.get("reached")),
            peak_catch_up=timedelta(minutes=d.get("peak_catch_up_minutes") or 0),
        )


def _room_temperature(snap: Any) -> float | None:
    """Coldest fresh room: the one the morning warm-up waits for."""
    temps = [
        z.temperature for z in snap.zones
        if z.temperature is not None and not z.temperature_stale and not z.thermostat_off
    ]
    return min(temps) if temps else None


def _sent_target(plan: Any) -> float | None:
    """Highest target among the rooms the orchestrator drives."""
    targets = [z.target for z in plan.zones if not z.held]
    return max(targets) if targets else None


def _day_target(plan: Any) -> float | None:
    """Target of the day: without the night setback nor the warm-up overshoot."""
    targets = [
        z.target - z.components.get("morning", 0.0) - z.components.get("night", 0.0)
        for z in plan.zones if not z.held
    ]
    return max(targets) if targets else None


class Journal:
    def __init__(self) -> None:
        self.samples: list[dict[str, Any]] = []
        self.decisions: list[dict[str, Any]] = []
        self.mornings: list[dict[str, Any]] = []
        self._bucket: _Bucket | None = None
        self._morning: _Morning | None = None
        self._prev: dict[str, Any] | None = None  # last plan, reduced
        self._last_seen: datetime | None = None
        self._prev_night = False
        self.dirty = False  # something worth saving happened

    # -------------------------------------------------------------- storage

    def to_store(self) -> dict[str, Any]:
        samples = list(self.samples)
        if self._bucket is not None:
            samples.append(self._bucket.as_sample())
        return {
            "samples": samples,
            "decisions": self.decisions,
            "mornings": self.mornings,
            "morning": self._morning.as_dict() if self._morning else None,
        }

    def load(self, data: dict[str, Any] | None) -> None:
        data = data or {}
        self.samples = [s for s in data.get("samples") or [] if _parse(s.get("t"))]
        self.decisions = [d for d in data.get("decisions") or [] if _parse(d.get("t"))]
        self.mornings = list(data.get("mornings") or [])[-KEEP_MORNINGS:]
        if data.get("morning"):
            self._morning = _Morning.from_dict(data["morning"])

    def backfill(self, samples: list[dict[str, Any]]) -> None:
        """Samples rebuilt from the recorder, for the hours before the journal."""
        first = _parse(self.samples[0]["t"]) if self.samples else None
        older = [s for s in samples if first is None or _parse(s["t"]) < first]
        if older:
            self.samples = sorted(older, key=lambda s: s["t"]) + self.samples
            self.dirty = True

    # ------------------------------------------------------------- feeding

    def note_start(self, now: datetime) -> None:
        self._decide(now, {"kind": "start"})

    def note_grid(self, now: datetime, value: float | None) -> None:
        """Every grid reading, so a short peak between two runs is not missed."""
        self._roll(now)
        if self._bucket is not None:
            self._bucket.grid(value)

    def observe(self, snap: Any, plan: Any, settings: Any) -> None:
        now = snap.now
        self._roll(now)
        b = self._bucket
        temp = _room_temperature(snap)
        if temp is not None:
            b.temp_sum += temp
            b.temp_n += 1
        if snap.radiators_power is not None:
            b.radiators_sum += snap.radiators_power
            b.radiators_n += 1
        if snap.outdoor_temperature is not None:
            b.outdoor_sum += snap.outdoor_temperature
            b.outdoor_n += 1
        b.grid(snap.grid_power)
        b.target = _sent_target(plan)
        b.budget = plan.heating_budget
        b.reason = plan.budget_reason.value
        self._diff(snap, plan, temp)
        self._follow_morning(snap, plan, settings, temp)
        self._last_seen = now

    # ------------------------------------------------------------ internals

    def _roll(self, now: datetime) -> None:
        start = bucket_start(now)
        if self._bucket is not None and self._bucket.start == start:
            return
        if self._bucket is not None:
            self.samples.append(self._bucket.as_sample())
            self.dirty = True
        self._bucket = _Bucket(start)
        limit = now - timedelta(hours=KEEP_SAMPLES_HOURS)
        self.samples = [s for s in self.samples if _parse(s["t"]) >= limit]

    def _decide(self, now: datetime, decision: dict[str, Any]) -> None:
        self.decisions.append({"t": now.isoformat(), **decision})
        limit = now - timedelta(hours=KEEP_DECISIONS_HOURS)
        self.decisions = [d for d in self.decisions if _parse(d["t"]) >= limit][-KEEP_DECISIONS:]
        self.dirty = True

    def _diff(self, snap: Any, plan: Any, temp: float | None) -> None:
        now = snap.now
        targets = {z.zone_id: z.target for z in plan.zones if not z.held}
        state = {
            "reason": plan.budget_reason.value,
            "budget": plan.heating_budget,
            "mode": snap.mode.value,
            "warnings": sorted(plan.warnings),
            "targets": targets,
        }
        prev, self._prev = self._prev, state
        if prev is None:
            return  # first run after a start: nothing to compare with
        if state["mode"] != prev["mode"]:
            self._decide(now, {"kind": "mode", "mode": state["mode"]})
        if state["reason"] != prev["reason"]:
            gaps = [z.gap for z in plan.zones if z.gap is not None and not z.held]
            self._decide(now, {
                "kind": "budget",
                "reason": state["reason"],
                "budget": _round(plan.heating_budget),
                "temp": temp,
                "gap": round(max(gaps), 2) if gaps else None,
                "until": _iso(plan.overload_cut_until) if plan.overload_cut else None,
                "grid": _round(snap.grid_power),
            })
        changed = []
        for z in plan.zones:
            before = prev["targets"].get(z.zone_id)
            if z.held or before is None or abs(before - z.target) < TARGET_CHANGE:
                continue
            changed.append({
                "zone": z.name,
                "from": before,
                "to": z.target,
                "components": {k: v for k, v in z.components.items() if k != "base"},
            })
        if changed:
            self._decide(now, {"kind": "targets", "zones": changed})
        added = [w for w in state["warnings"] if w not in prev["warnings"]]
        cleared = [w for w in prev["warnings"] if w not in state["warnings"]]
        if added or cleared:
            self._decide(now, {"kind": "warnings", "added": added, "cleared": cleared})

    def _follow_morning(self, snap: Any, plan: Any, s: Any, temp: float | None) -> None:
        now = snap.now
        day = now.date().isoformat()
        h = now.hour + now.minute / 60
        m = self._morning
        if m is not None and (m.day != day or h >= MORNING_CLOSE_HOUR):
            self._close_morning()
            m = None
        if h >= MORNING_CLOSE_HOUR:
            return
        if m is None:
            m = self._morning = _Morning(day)
        if m.target is None or h < s.peak_start:
            m.target = _day_target(plan)
        # The warm-up starts when the first room leaves the night (the room
        # with a head start, if any).
        driven = [z for z in plan.zones if not z.held]
        night_now = bool(driven) and all("night" in z.components for z in driven)
        if m.start is None and h < s.peak_start and not night_now and self._prev_night:
            m.start = now
            m.start_temp = temp
            m.outdoor = snap.outdoor_temperature
            self.dirty = True
        self._prev_night = night_now
        if m.temp_at_peak is None and h >= s.peak_start and temp is not None:
            m.temp_at_peak = round(temp, 2)
            self.dirty = True
        if (
            m.reached is None and m.start is not None and temp is not None
            and m.target is not None and temp >= m.target - REACHED_TOLERANCE
        ):
            m.reached = now
            self.dirty = True
        if (
            h >= s.peak_start and plan.budget_reason.value == "catch_up"
            and self._last_seen is not None
        ):
            m.peak_catch_up += min(now - self._last_seen, MAX_STEP)

    def _close_morning(self) -> None:
        m, self._morning = self._morning, None
        if m is None or m.start is None:
            return  # no setback ended that morning (away, comfort all night…)
        self.mornings = (self.mornings + [m.as_dict()])[-KEEP_MORNINGS:]
        self.dirty = True

    # --------------------------------------------------------------- report

    def payload(self, now: datetime) -> dict[str, Any]:
        """Last 24 h of samples, decisions and the mornings, oldest first."""
        since = now - timedelta(hours=24)
        samples = [s for s in self.samples if _parse(s["t"]) >= since]
        if self._bucket is not None:
            samples.append(self._bucket.as_sample())
        peak = max(
            (s for s in samples if s.get("grid_max") is not None),
            key=lambda s: s["grid_max"],
            default=None,
        )
        cuts = [
            d for d in self.decisions
            if d["kind"] == "budget" and d.get("reason") == "overload_cut"
            and _parse(d["t"]) >= since
        ]
        mornings = list(self.mornings)
        if self._morning is not None and self._morning.start is not None:
            mornings.append({**self._morning.as_dict(), "open": True})
        return {
            "samples": samples,
            "decisions": self.decisions,
            "mornings": mornings[-7:],
            "grid_peak": {"w": peak["grid_max"], "t": peak["t"]} if peak else None,
            "overload_cuts": len(cuts),
        }
