/*
 * Radiator Orchestrator — panneau « Chauffage ».
 *
 * Plain JavaScript, no build step, served by the integration (card.py).
 * Everything comes from one websocket subscription,
 * `radiator_orchestrator/subscribe`, which sends Controller.insights() after
 * each run: last 24 h of samples, decisions, mornings, current status.
 *
 * Two ways to show it, same content, nothing to click to read it:
 *   - the "Chauffage" sidebar panel;
 *   - a dashboard card:  type: custom:radiator-orchestrator-overview-card
 */

const DOMAIN = "radiator_orchestrator";

// ------------------------------------------------------------------ helpers

const esc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c],
  );

const isNum = (v) => typeof v === "number" && Number.isFinite(v);

/** 18.25 -> "18,3" ; digits after the comma, trailing ",0" dropped if asked. */
function fr(v, digits = 1, trim = false) {
  if (!isNum(v)) return "—";
  let s = v.toFixed(digits).replace(".", ",");
  if (trim) s = s.replace(/,0+$/, "");
  return s;
}
const deg = (v) => (isNum(v) ? `${fr(v)}°` : "—");
const signed = (v) => `${v > 0 ? "+" : "−"}${fr(Math.abs(v), 1, true)}°`;
const watts = (w) => (isNum(w) ? `${Math.round(w).toLocaleString("fr-FR")} W` : "—");
const kw = (w) => `${fr(w / 1000, 1, true)} kW`;
const hhmm = (d) =>
  d ? d.toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" }) : "—";
const dateOf = (iso) => (iso ? new Date(iso) : null);
const pct = (x) => `${Math.max(0, Math.min(100, x)).toFixed(2)}%`;

function duration(hours) {
  const total = Math.round(hours * 60);
  const h = Math.floor(total / 60);
  const m = total % 60;
  return h ? `${h} h ${String(m).padStart(2, "0")}` : `${m} min`;
}

/** Why a target differs from the comfort target, in French. */
function explain(components) {
  const c = components || {};
  const parts = [];
  if (c.tempo < 0) parts.push(`jour rouge ${signed(c.tempo)}`);
  if (c.tempo > 0) parts.push(`préchauffage ${signed(c.tempo)}`);
  if (c.night) parts.push(`nuit ${signed(c.night)}`);
  if (c.primary_heat) parts.push(`PAC prioritaire ${signed(c.primary_heat)}`);
  if (c.solar) parts.push(`solaire ${signed(c.solar)}`);
  if (c.morning) parts.push(`relance ${signed(c.morning)}`);
  if (c.frost_floor) parts.push("hors-gel");
  return parts.join(", ");
}

const HEADLINE = {
  off_peak: "Heures creuses, budget complet",
  smooth: "Heures pleines, budget lissé",
  catch_up: "Rattrapage en cours",
  solar: "Surplus solaire",
  grid_unknown: "Réseau inconnu, budget lissé",
  overload_cut: "Surcharge : radiateurs coupés",
};

const BUDGET_NOTE = {
  off_peak: "Budget complet en heures creuses",
  smooth: "Budget lissé des heures pleines",
  catch_up: "Rattrapage : budget complet",
  solar: "Budget du surplus solaire",
  grid_unknown: "Réseau inconnu : budget lissé",
  overload_cut: "Coupés : surcharge du réseau",
};

const TEMPO = {
  blue: { label: "Tempo bleu", dot: "#2f6fd6" },
  white: { label: "Tempo blanc", dot: "#ffffff" },
  red: { label: "Tempo rouge", dot: "#d63a2f" },
};

const STATUS = {
  heating: { label: "Chauffe", tone: "heat" },
  idle: { label: "À température", tone: "ok" },
  waiting: { label: "En attente · budget", tone: "wait" },
  off: { label: "Thermostat éteint", tone: "muted" },
  unavailable: { label: "Indisponible", tone: "muted" },
};

// ------------------------------------------------------------------ charts

/** Off-peak periods (peak_end -> next peak_start) crossing [t0, t1]. */
function offPeakBands(t0, t1, s) {
  const bands = [];
  const day = new Date(t0);
  day.setHours(0, 0, 0, 0);
  day.setDate(day.getDate() - 1);
  for (; day < t1; day.setDate(day.getDate() + 1)) {
    const a = new Date(day);
    a.setHours(s.peak_end, 0, 0, 0);
    const b = new Date(day);
    b.setDate(b.getDate() + 1);
    b.setHours(s.peak_start, 0, 0, 0);
    if (b > t0 && a < t1) bands.push([Math.max(a, t0), Math.min(b, t1)]);
  }
  return bands;
}

/** Step path of one sample field ("H" between samples), broken on gaps. */
function stepPath(samples, field, x, y) {
  let d = "";
  let open = false;
  samples.forEach((s, i) => {
    const v = s[field];
    if (!isNum(v)) {
      open = false;
      return;
    }
    const xa = x(s.t);
    const next = samples[i + 1];
    const xb = next ? x(next.t) : x(s.t + 5 * 60000);
    d += open ? `V${y(v).toFixed(1)}H${xb.toFixed(1)}` : `M${xa.toFixed(1)} ${y(v).toFixed(1)}H${xb.toFixed(1)}`;
    open = !!next && next.t - s.t <= 15 * 60000;
  });
  return d;
}

/** Filled step area from the baseline, for the radiators' power. */
function stepArea(samples, field, x, y, base) {
  let d = "";
  let open = false;
  samples.forEach((s, i) => {
    const v = s[field];
    const next = samples[i + 1];
    if (!isNum(v)) {
      if (open) d += `V${base}Z`;
      open = false;
      return;
    }
    const xb = next ? x(next.t) : x(s.t + 5 * 60000);
    d += open ? `V${y(v).toFixed(1)}H${xb.toFixed(1)}` : `M${x(s.t).toFixed(1)} ${base}V${y(v).toFixed(1)}H${xb.toFixed(1)}`;
    open = !!next && next.t - s.t <= 15 * 60000;
    if (!open) d += `V${base}Z`;
  });
  if (open) d += `V${base}Z`;
  return d;
}

/** Labels for the time axis, every 2 hours. */
function timeTicks(t0, t1) {
  const ticks = [];
  const t = new Date(t0);
  t.setMinutes(0, 0, 0);
  t.setHours(t.getHours() + 1);
  if (t.getHours() % 2) t.setHours(t.getHours() + 1);
  for (; t <= t1; t.setHours(t.getHours() + 2)) ticks.push(new Date(t));
  return ticks;
}

/** Decisions worth a flag on the temperature chart. */
function chartFlags(decisions) {
  const flags = [];
  for (const d of decisions) {
    if (d.kind === "targets") {
      const zones = d.zones || [];
      if (zones.length && zones.every((z) => z.components?.night)) {
        flags.push({ t: d.t, text: `nuit ${signed(zones[0].components.night)}`, tone: "" });
      } else if (zones.some((z) => z.to > z.from && !z.components?.night && z.from < z.to - 0.4)) {
        flags.push({ t: d.t, text: "relance", tone: "heat" });
      }
    } else if (d.kind === "budget" && d.reason === "catch_up") {
      flags.push({ t: d.t, text: "rattrapage", tone: "wait" });
    } else if (d.kind === "budget" && d.reason === "overload_cut") {
      flags.push({ t: d.t, text: "coupure surcharge", tone: "red" });
    } else if (d.kind === "mode") {
      flags.push({ t: d.t, text: d.mode === "away" ? "absence" : "retour", tone: "cold" });
    }
  }
  return flags;
}

function temperatureChart(m) {
  const { samples, t0, t1, s } = m;
  const vals = samples.flatMap((p) => [p.temp, p.target]).filter(isNum);
  if (!vals.length) return `<p class="empty">Pas encore de mesure.</p>`;
  let lo = Math.floor((Math.min(...vals) - 0.3) * 2) / 2;
  let hi = Math.ceil((Math.max(...vals) + 0.3) * 2) / 2;
  if (hi - lo < 2) {
    const mid = (hi + lo) / 2;
    lo = Math.floor((mid - 1) * 2) / 2;
    hi = lo + 2;
  }
  const H = 260;
  const top = 64; // room for the flags
  const bottom = 236;
  const x = (t) => ((t - t0) / (t1 - t0)) * 1000;
  const y = (v) => bottom - ((v - lo) / (hi - lo)) * (bottom - top);
  const step = hi - lo > 3 ? 1 : 0.5;
  const grid = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) grid.push(v);

  const bands = offPeakBands(t0, t1, s)
    .map(([a, b]) => `<rect x="${x(a).toFixed(1)}" y="0" width="${(x(b) - x(a)).toFixed(1)}" height="${H}" class="band"/>`)
    .join("");

  // Measured temperature: one polyline per run of consecutive samples.
  const runs = [];
  let run = [];
  samples.forEach((p, i) => {
    if (isNum(p.temp)) run.push(`${x(p.t + 150000).toFixed(1)},${y(p.temp).toFixed(1)}`);
    const next = samples[i + 1];
    if (!isNum(p.temp) || !next || next.t - p.t > 15 * 60000) {
      if (run.length > 1) runs.push(run.join(" "));
      run = [];
    }
  });

  // Flags: rows are chosen once laid out (_placeFlags), so none overlaps.
  const flags = chartFlags(m.decisions)
    .map((f) => ({ ...f, at: dateOf(f.t) }))
    .filter((f) => f.at >= t0 && f.at <= t1)
    .map((f) => {
      const px = (x(f.at) / 1000) * 100;
      const right = px > 82;
      return `<span class="flag ${f.tone}" data-bottom="${bottom}" style="left:${pct(px)};top:4px;${right ? "transform:translateX(-100%)" : ""}"><span class="wordy">${esc(hhmm(f.at))} · </span>${esc(f.text)}</span>`;
    })
    .join("");

  return `
    <div class="plot" style="height:${H}px">
      <svg viewBox="0 0 1000 ${H}" preserveAspectRatio="none" aria-hidden="true">
        ${bands}
        ${grid.map((v) => `<path d="M0 ${y(v).toFixed(1)}H1000" class="grid"/>`).join("")}
        <path d="${stepPath(samples, "target", x, y)}" class="target"/>
        ${runs.map((r) => `<polyline points="${r}" class="temp"/>`).join("")}
      </svg>
      ${grid.map((v) => `<span class="ylab" style="top:${(y(v) - 8).toFixed(0)}px">${fr(v, step < 1 ? 1 : 0, true)}°</span>`).join("")}
      ${flags}
    </div>`;
}

/** Stack the chart flags on up to three rows, by their real width. */
function placeFlags(root) {
  root.querySelectorAll(".flag-line").forEach((l) => l.remove());
  const flags = [...root.querySelectorAll(".flag")];
  for (const f of flags) {
    f.style.display = "";
    f.style.top = "4px";
  }
  const rows = [-Infinity, -Infinity, -Infinity];
  for (const f of flags) {
    const box = f.getBoundingClientRect();
    const row = rows.findIndex((right) => box.left > right + 6);
    if (row < 0) {
      f.style.display = "none";
      continue;
    }
    rows[row] = box.right;
    const top = 4 + row * 22;
    f.style.top = `${top}px`;
    // The flag hangs from its time: left edge, or right edge near "now".
    const line = document.createElement("span");
    line.className = "flag-line";
    line.style.left = f.style.left;
    line.style.top = `${top + 20}px`;
    line.style.height = `${Number(f.dataset.bottom) - top - 20}px`;
    f.parentElement.insertBefore(line, f);
  }
}

function powerChart(m) {
  const { samples, t0, t1, s, peak } = m;
  const H = 170;
  const base = 160;
  const maxW = s.subscription_power * 1.12;
  const x = (t) => ((t - t0) / (t1 - t0)) * 1000;
  const y = (w) => base - (w / maxW) * (base - 8);
  const bands = offPeakBands(t0, t1, s)
    .map(([a, b]) => `<rect x="${x(a).toFixed(1)}" y="${y(s.subscription_power).toFixed(1)}" width="${(x(b) - x(a)).toFixed(1)}" height="${(base - y(s.subscription_power)).toFixed(1)}" class="band"/>`)
    .join("");
  const ticks = [];
  for (let w = 1000; w < s.subscription_power; w += 1000) ticks.push(w);
  let peakMark = "";
  if (peak) {
    const at = dateOf(peak.t);
    const px = (x(at.getTime() + 150000) / 1000) * 100;
    const margin = s.subscription_power - peak.w;
    const tone = peak.w > s.subscription_power ? "red" : peak.w > s.overload_limit ? "wait" : "";
    peakMark = `
      <span class="peak-dot ${tone}" style="left:${pct(px)};top:${(y(peak.w) - 6).toFixed(0)}px"></span>
      <span class="peak-label ${tone}" style="left:${pct(Math.min(Math.max(px - 18, 34), 62))}">Pic ${watts(peak.w)} à ${hhmm(at)}<span class="wordy"> · ${margin >= 0 ? `${watts(margin)} de marge` : `${watts(-margin)} au-dessus`}</span></span>`;
  }
  return `
    <div class="plot" style="height:${H}px">
      <svg viewBox="0 0 1000 ${H}" preserveAspectRatio="none" aria-hidden="true">
        <rect x="0" y="0" width="1000" height="${y(s.subscription_power).toFixed(1)}" class="over"/>
        ${bands}
        ${ticks.map((w) => `<path d="M0 ${y(w).toFixed(1)}H1000" class="grid"/>`).join("")}
        <path d="${stepArea(samples, "radiators", x, y, base)}" class="radiators"/>
        <path d="M0 ${base}H1000" class="axis"/>
        <path d="${stepPath(samples, "grid_max", x, y)}" class="gridline"/>
        <path d="${stepPath(samples, "budget", x, y)}" class="budget"/>
        <path d="M0 ${y(s.overload_limit).toFixed(1)}H1000" class="limit"/>
        <path d="M0 ${y(s.subscription_power).toFixed(1)}H1000" class="subscription"/>
      </svg>
      ${ticks.map((w) => `<span class="ylab" style="top:${(y(w) - 8).toFixed(0)}px">${kw(w)}</span>`).join("")}
      <span class="over-label">Au-delà de ${watts(s.subscription_power)}<span class="wordy">, le compteur disjoncte</span></span>
      ${peakMark}
    </div>`;
}

function timeAxis(m) {
  const { samples, t0, t1 } = m;
  const x = (t) => ((t - t0) / (t1 - t0)) * 100;
  const ticks = timeTicks(t0, t1).filter((t) => x(t) > 3 && x(t) < 92);
  const outdoorAt = (t) => {
    let best = null;
    for (const p of samples) {
      if (isNum(p.outdoor) && Math.abs(p.t - t) < 20 * 60000) best = p.outdoor;
    }
    return best;
  };
  return `
    <div class="axis-row">
      ${ticks.map((t) => `<span class="${t.getHours() % 4 ? "odd" : ""}${x(t) > 78 ? " late" : ""}" style="left:${pct(x(t))}">${hhmm(t)}</span>`).join("")}
      <span style="right:0">maintenant</span>
    </div>
    <div class="axis-row outdoor">
      <span style="left:0">Dehors</span>
      ${ticks
        .filter((t) => t.getHours() % 4 === 0)
        .map((t) => {
          const v = outdoorAt(t.getTime());
          return isNum(v) ? `<span class="${t.getHours() % 8 ? "odd" : ""}" style="left:${pct(x(t))}">${deg(v)}</span>` : "";
        })
        .join("")}
    </div>`;
}

// -------------------------------------------------------------- sections

function header(m) {
  const d = m.data;
  const st = d.status;
  let title = "Démarrage de l’orchestrateur…";
  let line = "Premier calcul dans moins d’une minute.";
  if (st) {
    const heating = (d.zones || []).filter((z) => z.status === "heating" && !z.held).length;
    const total = (d.zones || []).length;
    title = d.mode === "away" ? "Absence" : HEADLINE[st.reason] || st.reason;
    const parts = [`${heating} radiateur${heating > 1 ? "s" : ""} en chauffe sur ${total}`];
    if (!d.applying) parts.push("mode observation : rien n’est envoyé aux thermostats");
    const warnings = (st.warnings || []).filter((w) => !w.startsWith("Tempo"));
    parts.push(warnings.length ? `⚠ ${warnings.join(" · ")}` : "tout est dans les règles");
    line = parts.join(" · ");
  }
  const chip = (label, colour) =>
    colour ? `<span class="chip"><span class="dot" style="background:${colour.dot}"></span>${esc(label)} : ${esc(colour.label)}</span>` : "";
  return `
    <section class="head">
      <div>
        <h1>${esc(title)}</h1>
        <p class="muted">${esc(line)}</p>
      </div>
      <div class="chips">
        ${chip("Aujourd’hui", TEMPO[st?.tempo_today])}
        ${chip("Demain", TEMPO[st?.tempo_tomorrow])}
      </div>
    </section>`;
}

function tiles(m) {
  const d = m.data;
  const st = d.status || {};
  const s = d.settings;
  const temps = (d.zones || []).map((z) => z.temperature).filter(isNum);
  const lo = temps.length ? Math.min(...temps) : null;
  const hi = temps.length ? Math.max(...temps) : null;
  const shown = lo === null ? "—" : hi - lo < 0.15 ? deg(lo) : `${fr(lo)}–${deg(hi)}`;
  const targets = (d.zones || []).filter((z) => !z.held).map((z) => z.target);
  const target = targets.length ? Math.max(...targets) : null;
  const load = isNum(st.radiators) && st.budget ? st.radiators / st.budget : null;
  const grid = isNum(st.grid) ? st.grid / s.subscription_power : null;
  const morning = d.morning || {};
  const start = dateOf(morning.start);
  const salon = (d.zones || []).filter((z) => z.morning_start && z.night_lead > 0);
  const others = (d.zones || []).filter((z) => z.morning_start && !z.night_lead);
  let startNote = `pour ${deg(morning.day_target)} à ${String(s.peak_start).padStart(2, "0")}:00`;
  if (salon.length && others.length) {
    startNote = `${salon.map((z) => z.name).join(", ")} d’abord · les autres à ${hhmm(dateOf(others[0].morning_start))}`;
  }
  return `
    <section class="tiles">
      <div class="tile">
        <span class="tile-name">Maison</span>
        <span class="big">${esc(shown)}</span>
        <span class="muted small">Consigne ${deg(target)} · dehors ${deg(st.outdoor)}</span>
      </div>
      <div class="tile">
        <span class="tile-name">Radiateurs</span>
        <span class="big">${watts(st.radiators)} <span class="of">/ ${watts(st.budget)}</span></span>
        <div class="bar" role="img" aria-label="Radiateurs ${watts(st.radiators)} sur un budget de ${watts(st.budget)}"><div class="fill heat" style="width:${pct((load ?? 0) * 100)}"></div></div>
        <span class="muted small">${esc(BUDGET_NOTE[st.reason] || "")}</span>
      </div>
      <div class="tile">
        <span class="tile-name">Abonnement</span>
        <span class="big">${watts(st.grid)} <span class="of">/ ${watts(s.subscription_power)}</span></span>
        <div class="bar marked" role="img" aria-label="Réseau ${watts(st.grid)} sur un abonnement de ${watts(s.subscription_power)}, coupure des radiateurs à ${watts(s.overload_limit)}">
          <div class="fill cold" style="width:${pct((grid ?? 0) * 100)}"></div>
          <span class="mark" style="left:${pct((s.overload_limit / s.subscription_power) * 100)}"></span>
        </div>
        <span class="muted small">Coupure des radiateurs à ${watts(s.overload_limit)}</span>
      </div>
      <div class="tile">
        <span class="tile-name">${morning.forecast ? "Relance prévue" : "Relance du matin"}</span>
        <span class="big">${start ? hhmm(start) : "—"}</span>
        <span class="muted small">${esc(start ? startNote : "Pas de relance calculée (sonde extérieure ?)")}</span>
      </div>
    </section>`;
}

function nightSection(m) {
  return `
    <section class="card">
      <div class="card-head">
        <h2>Les dernières 24 h</h2>
        <div class="legend">
          <span><i class="key-line heat"></i>Température (pièce la plus froide)</span>
          <span><i class="key-dash"></i>Consigne envoyée</span>
          <span><i class="key-box band"></i>Heures creuses</span>
        </div>
      </div>
      ${temperatureChart(m)}
      <div class="card-head sub">
        <h3>Puissance</h3>
        <div class="legend">
          <span><i class="key-box radiators"></i>Radiateurs</span>
          <span><i class="key-line muted"></i>Budget</span>
          <span><i class="key-line cold thin"></i>Réseau (pic sur 5 min)</span>
          <span><i class="key-dash wait"></i>Coupure ${watts(m.s.overload_limit)}</span>
          <span><i class="key-line red"></i>Abonnement ${watts(m.s.subscription_power)}</span>
        </div>
      </div>
      ${powerChart(m)}
      ${timeAxis(m)}
    </section>`;
}

function morningSection(m) {
  const d = m.data;
  const s = d.settings;
  const mo = d.morning || {};
  const zones = (d.zones || []).filter((z) => z.morning_start);
  const peakH = s.peak_start;
  const earliestH = peakH - s.morning_max_lead;
  const latestH = Math.min(s.night_end, peakH);
  const fromH = Math.floor(earliestH) - 1;
  const toH = peakH + 1;
  const pos = (h) => ((h - fromH) / (toH - fromH)) * 100;
  const hourOf = (iso) => {
    const t = dateOf(iso);
    return t.getHours() + t.getMinutes() / 60;
  };
  const hh = (h) => `${String(Math.floor(h)).padStart(2, "0")}:${String(Math.round((h % 1) * 60)).padStart(2, "0")}`;

  // Zones grouped by start time, earliest first.
  const groups = new Map();
  for (const z of zones) {
    const key = hhmm(dateOf(z.morning_start));
    if (!groups.has(key)) groups.set(key, { h: hourOf(z.morning_start), names: [] });
    groups.get(key).names.push(z.name);
  }
  const marks = [...groups.entries()].sort((a, b) => a[1].h - b[1].h);
  const first = marks.length ? marks[0][1].h : null;
  const main = marks.length ? marks[marks.length - 1][1].h : null;

  let ruler = `<p class="muted">Relance à ${hh(latestH)} : la sonde extérieure manque ou la relance calée sur l’extérieur est désactivée.</p>`;
  if (marks.length) {
    ruler = `
      <div class="ruler">
        <div class="window" style="left:${pct(pos(earliestH))};width:${pct(pos(latestH) - pos(earliestH))}"></div>
        <div class="warm lead" style="left:${pct(pos(first))};width:${pct(pos(main) - pos(first))}"></div>
        <div class="warm" style="left:${pct(pos(main))};width:${pct(pos(peakH) - pos(main))}"></div>
        <div class="peak-line" style="left:${pct(pos(peakH))}"></div>
        <span class="rl top" style="left:${pct(pos(earliestH))}"><span class="wordy">au plus tôt </span>${hh(earliestH)}</span>
        <span class="rl top end" style="left:${pct(pos(latestH))}"><span class="wordy">au plus tard </span>${hh(latestH)}</span>
        <span class="rl edge" style="left:0">${hh(fromH)}</span>
        <span class="rl edge" style="right:0">${hh(toH)}</span>
        ${marks
          .map(([time, g], i) => {
            const names = g.names.length > 2 ? (i ? "Autres" : g.names.join(", ")) : g.names.join(", ");
            return `<span class="rl zone" style="left:${pct(pos(g.h))};top:${58 + (i % 2) * 18}px;${pos(g.h) > 55 ? "transform:translateX(-100%)" : ""}">${esc(names)} ${esc(time)}</span>`;
          })
          .join("")}
        <span class="rl peak" style="left:${pct(pos(peakH))}">${hh(peakH)}<span class="wordy"> heures pleines</span></span>
      </div>`;
  }

  const gap = isNum(mo.day_target) && isNum(mo.night_temperature) ? Math.max(0, mo.day_target - mo.night_temperature) : null;
  const hours = gap !== null && mo.rate ? gap / mo.rate + s.morning_margin_minutes / 60 : null;
  const learned = mo.gain !== null && mo.gain !== undefined;
  const note = learned
    ? `<p class="note">Vitesse apprise sur ${mo.learned_mornings} matin${mo.learned_mornings > 1 ? "s" : ""}. ${mo.forecast ? "Estimation avec la température extérieure actuelle, recalculée pendant la nuit." : ""}</p>`
    : `<p class="note warn">Vitesse par défaut : aucun matin mesuré pour l’instant. Chaque matin sans perturbation affine l’estimation.${mo.forecast ? " Estimation avec la température extérieure actuelle, recalculée pendant la nuit." : ""}</p>`;

  const day = (iso) => {
    const t = new Date(`${iso}T12:00:00`);
    const wd = t.toLocaleDateString("fr-FR", { weekday: "short" });
    return `${wd.charAt(0).toUpperCase()}${wd.slice(1)} ${t.getDate()}`;
  };
  const rows = [...(d.mornings || [])].reverse().map((r) => {
    const reachedOk = r.reached && hourOf(r.reached) <= peakH;
    const atPeakOk = isNum(r.temp_at_peak) && isNum(r.target) && r.temp_at_peak >= r.target - 0.1;
    return `<tr>
      <th scope="row">${esc(day(r.day))}${r.open ? ' <span class="muted">(en cours)</span>' : ""}</th>
      <td class="opt">${deg(r.outdoor)}</td>
      <td>${hhmm(dateOf(r.start))}</td>
      <td class="${r.temp_at_peak === null ? "muted" : atPeakOk ? "good" : "warn"}">${r.temp_at_peak === null ? "à venir" : deg(r.temp_at_peak)}</td>
      <td class="${r.reached ? (reachedOk ? "good" : "warn") : "muted"}">${r.reached ? hhmm(dateOf(r.reached)) : r.open ? "à venir" : "non"}</td>
      <td class="${r.peak_catch_up_minutes ? "warn" : ""}">${r.peak_catch_up_minutes ? `${r.peak_catch_up_minutes} min` : r.temp_at_peak === null ? "—" : "aucun"}</td>
    </tr>`;
  });
  const table = rows.length
    ? `<div class="scroll"><table class="t">
        <thead><tr><th scope="col" style="width:20%">Matin</th><th scope="col" class="opt" style="width:13%">Dehors</th><th scope="col" style="width:14%">Départ</th><th scope="col" style="width:15%">À ${String(peakH).padStart(2, "0")}:00</th><th scope="col" style="width:18%">Consigne atteinte</th><th scope="col" style="width:20%">Rattrapage en heures pleines</th></tr></thead>
        <tbody>${rows.join("")}</tbody></table></div>`
    : `<p class="muted small">Le bilan de chaque matin s’affichera ici à partir de la prochaine relance.</p>`;

  return `
    <section class="card half">
      <div class="card-head col">
        <h2>Relance du matin</h2>
        <p class="muted">Être à ${deg(mo.day_target)} à ${hh(peakH)}, avant les heures pleines. Plus il fait froid dehors, plus elle démarre tôt.</p>
      </div>
      ${ruler}
      <div class="stats">
        <div><span class="muted small">À remonter</span><strong>${gap === null ? "—" : `${fr(gap)}°`}</strong><span class="muted small">${deg(mo.night_temperature)} → ${deg(mo.day_target)}</span></div>
        <div><span class="muted small">Vitesse estimée</span><strong>${mo.rate ? `${fr(mo.rate, 2)} °C/h` : "—"}</strong><span class="muted small">avec ${deg(mo.outdoor)} dehors</span></div>
        <div><span class="muted small">Durée prévue</span><strong>${hours === null ? "—" : duration(hours)}</strong><span class="muted small">dont ${Math.round(s.morning_margin_minutes)} min de marge</span></div>
      </div>
      ${note}
      ${table}
    </section>`;
}

function zonesSection(m) {
  const zones = m.data.zones || [];
  const rows = zones.map((z) => {
    let status = STATUS[z.status] || STATUS.unavailable;
    if (!z.managed) status = { label: "Non piloté", tone: "muted" };
    else if (z.held) status = { label: "Réglage manuel respecté", tone: "cold" };
    const why = explain(z.components) || "confort";
    const start = z.morning_start ? hhmm(dateOf(z.morning_start)) : "—";
    return `<tr>
      <th scope="row">${esc(z.name)}</th>
      <td><span class="status"><span class="dot ${status.tone}"></span>${esc(status.label)}</span></td>
      <td>${deg(z.temperature)}</td>
      <td class="strong">${deg(z.target)}</td>
      <td class="muted opt">${esc(why)}</td>
      <td>${esc(start)}${z.night_lead ? ` <span class="muted">(+${z.night_lead} min)</span>` : ""}</td>
    </tr>`;
  });
  return `
    <section class="card half">
      <div class="card-head col">
        <h2>Pièces</h2>
        <p class="muted">Ce que l’orchestrateur envoie à chaque thermostat, et pourquoi.</p>
      </div>
      <div class="scroll"><table class="t">
        <thead><tr><th scope="col" style="width:22%">Pièce</th><th scope="col" style="width:24%">État</th><th scope="col" style="width:11%">Mesuré</th><th scope="col" style="width:11%">Envoyé</th><th scope="col" class="opt" style="width:16%">Pourquoi</th><th scope="col" style="width:16%">Relance</th></tr></thead>
        <tbody>${rows.join("")}</tbody>
      </table></div>
    </section>`;
}

/** One decision as a title, a detail and a colour. */
function describe(d, s) {
  const h = dateOf(d.t);
  const inPeak = h.getHours() >= s.peak_start && h.getHours() < s.peak_end;
  switch (d.kind) {
    case "start":
      return { title: "Démarrage de l’orchestrateur", detail: "Limite prudente le temps du premier calcul.", tone: "muted" };
    case "mode":
      return d.mode === "away"
        ? { title: "Absence", detail: "Toutes les pièces à la température d’absence.", tone: "cold" }
        : { title: "Retour à la maison", detail: "Consignes de confort.", tone: "heat" };
    case "warnings":
      if (d.added?.length) return { title: `⚠ ${d.added.join(" · ")}`, detail: "Fonctionnement dégradé, voir les réparations.", tone: "red" };
      return { title: `Résolu : ${d.cleared.join(" · ")}`, detail: "", tone: "ok" };
    case "targets": {
      const zones = d.zones || [];
      const same = zones.every((z) => z.to === zones[0].to);
      const why = explain(zones[0]?.components);
      const who = zones.length === 1 ? zones[0].zone : "consignes";
      const list = same ? `${who} ${deg(zones[0].to)}` : zones.map((z) => `${z.zone} ${deg(z.to)}`).join(", ");
      let title = list.charAt(0).toUpperCase() + list.slice(1);
      if (zones.every((z) => z.components?.night)) title = `Nuit : ${list}`;
      else if (zones.some((z) => z.to > z.from + 0.4)) title = `Relance : ${list}`;
      return { title, detail: why ? `Écart appliqué : ${why}.` : "Consigne de confort.", tone: zones.some((z) => z.to > z.from) ? "heat" : "dark" };
    }
    case "budget": {
      const b = watts(d.budget);
      switch (d.reason) {
        case "off_peak":
          return { title: `Heures creuses : budget complet ${b}`, detail: "", tone: "cold" };
        case "smooth":
          return {
            title: `Budget lissé ${b}`,
            detail: !isNum(d.gap) ? "" : d.gap <= 0.05 ? "Toutes les pièces à leur consigne." : `Pièce la plus froide à ${fr(d.gap)}° de sa consigne : pas de rattrapage.`,
            tone: "muted",
          };
        case "catch_up":
          return { title: `Rattrapage ${b}${inPeak ? " en heures pleines" : ""}`, detail: isNum(d.gap) ? `Pièce la plus froide à ${fr(d.gap)}° de sa consigne.` : "", tone: "wait" };
        case "overload_cut":
          return { title: `Coupure surcharge jusqu’à ${hhmm(dateOf(d.until))}`, detail: `Réseau à ${watts(d.grid)} depuis 30 s : radiateurs en hors-gel.`, tone: "red" };
        case "solar":
          return { title: `Surplus solaire : ${b}`, detail: "", tone: "ok" };
        case "grid_unknown":
          return { title: "Réseau inconnu : budget lissé", detail: "La mesure du réseau ne répond plus.", tone: "red" };
        default:
          return { title: `Budget ${b}`, detail: "", tone: "muted" };
      }
    }
    default:
      return { title: d.kind, detail: "", tone: "muted" };
  }
}

function decisionsSection(m) {
  const since = m.t1 - 24 * 3600000;
  const items = [...(m.data.decisions || [])]
    .filter((d) => dateOf(d.t) >= since)
    .reverse()
    .map((d) => {
      const x = describe(d, m.s);
      return `<li>
        <span class="time">${hhmm(dateOf(d.t))}</span>
        <span class="dot ${x.tone}"></span>
        <span class="what"><strong>${esc(x.title)}</strong>${x.detail ? `<span class="muted">${esc(x.detail)}</span>` : ""}</span>
      </li>`;
    });
  return `
    <section class="card wide">
      <h2>Décisions des dernières 24 h</h2>
      ${items.length ? `<ol class="log">${items.join("")}</ol>` : `<p class="muted">Aucune décision depuis le démarrage.</p>`}
    </section>`;
}

function protectionSection(m) {
  const { s, peak } = m;
  const cuts = m.data.overload_cuts || 0;
  const cutAt = (s.overload_limit / s.subscription_power) * 100;
  const tone = !peak ? "" : peak.w > s.subscription_power ? "red" : peak.w > s.overload_limit ? "wait" : "ok";
  return `
    <section class="card narrow">
      <h2>Protection de l’abonnement</h2>
      <div class="stats two">
        <div><span class="muted small">Pic des 24 h</span><strong class="${tone}">${peak ? watts(peak.w) : "—"}</strong><span class="muted small">${peak ? `à ${hhmm(dateOf(peak.t))} · ${watts(Math.abs(s.subscription_power - peak.w))} ${peak.w <= s.subscription_power ? "sous" : "au-dessus de"} l’abonnement` : "pas encore mesuré"}</span></div>
        <div><span class="muted small">Coupures de surcharge</span><strong>${cuts}</strong><span class="muted small">sur les 24 h</span></div>
      </div>
      <div class="gauge-wrap">
        <div class="gauge-top"><span style="right:${pct(100 - cutAt)}">coupure des radiateurs ${watts(s.overload_limit)}</span></div>
        <div class="gauge" role="img" aria-label="Pic ${peak ? watts(peak.w) : "inconnu"}, coupure à ${watts(s.overload_limit)}, abonnement ${watts(s.subscription_power)}" style="background:linear-gradient(to right, var(--ro-band) 0 ${pct(cutAt)}, var(--ro-wait-soft) ${pct(cutAt)} 100%)">
          <span class="gmark wait" style="left:${pct(cutAt)}"></span>
          <span class="gmark red" style="right:0"></span>
          ${peak ? `<span class="gdot ${tone}" style="left:${pct(Math.min((peak.w / s.subscription_power) * 100, 100))}"></span>` : ""}
        </div>
        <div class="gauge-bottom"><span style="left:0">0 W</span><span class="red" style="right:0">abonnement ${watts(s.subscription_power)}</span></div>
      </div>
      <p class="muted small text">Le compteur coupe la maison au-delà de ${watts(s.subscription_power)}. L’orchestrateur garde ${watts(s.subscription_power - s.overload_limit)} de marge : après ${30} s au-dessus de ${watts(s.overload_limit)} avec les radiateurs allumés, il les passe en hors-gel ${5} minutes.</p>
    </section>`;
}

export function renderOverview(data, now = new Date()) {
  const s = data.settings;
  const t1 = now.getTime();
  const t0 = t1 - 24 * 3600000;
  const samples = (data.samples || [])
    .map((p) => ({ ...p, t: new Date(p.t).getTime() }))
    .filter((p) => p.t >= t0 - 5 * 60000)
    .sort((a, b) => a.t - b.t);
  const m = { data, s, samples, t0, t1, peak: data.grid_peak, decisions: data.decisions || [] };
  return `
    <div class="wrap">
      ${header(m)}
      ${data.ready ? tiles(m) : ""}
      ${nightSection(m)}
      ${data.ready ? `<div class="row">${morningSection(m)}${zonesSection(m)}</div>` : ""}
      <div class="row">${decisionsSection(m)}${protectionSection(m)}</div>
    </div>`;
}

const STYLE = `
  :host {
    --ro-text: var(--primary-text-color, #1b1d22);
    --ro-muted: var(--secondary-text-color, #5b616e);
    --ro-line: var(--divider-color, #e4e6ea);
    --ro-card: var(--ha-card-background, var(--card-background-color, #fff));
    --ro-soft: rgba(127, 127, 127, 0.08);
    --ro-heat: #e8692a;
    --ro-cold: #2f6fd6;
    --ro-ok: #2f9e6a;
    --ro-wait: #c98a00;
    --ro-red: #d63a2f;
    --ro-band: color-mix(in srgb, #2f6fd6 12%, transparent);
    --ro-wait-soft: color-mix(in srgb, #c98a00 18%, transparent);
    --ro-wait-text: color-mix(in srgb, #c98a00 70%, var(--ro-text));
    --ro-red-text: color-mix(in srgb, #d63a2f 78%, var(--ro-text));
    --ro-ok-text: color-mix(in srgb, #2f9e6a 75%, var(--ro-text));
    display: block;
    color: var(--ro-text);
  }
  .wrap { max-width: 1240px; margin: 0 auto; padding: 20px 16px 40px; box-sizing: border-box; display: flex; flex-direction: column; gap: 16px; }
  h1 { margin: 0; font-size: 26px; font-weight: 700; letter-spacing: -0.01em; }
  h2 { margin: 0; font-size: 18px; font-weight: 500; }
  h3 { margin: 0; font-size: 14px; font-weight: 500; }
  p { margin: 0; }
  .muted { color: var(--ro-muted); }
  .small { font-size: 12px; }
  .good { color: var(--ro-ok-text); }
  .warn, strong.wait { color: var(--ro-wait-text); }
  strong.red, .red { color: var(--ro-red-text); }
  strong.ok { color: var(--ro-ok-text); }
  .head { display: flex; flex-wrap: wrap; align-items: flex-end; justify-content: space-between; gap: 12px; }
  .head p { margin-top: 6px; font-size: 14px; }
  .chips { display: flex; gap: 8px; flex-wrap: wrap; }
  .chip { display: inline-flex; align-items: center; gap: 6px; padding: 6px 12px; border-radius: 999px; background: var(--ro-card); border: 1px solid var(--ro-line); font-size: 13px; font-weight: 500; }
  .chip .dot { box-shadow: 0 0 0 1px #9aa0aa; }
  .dot { width: 9px; height: 9px; border-radius: 50%; flex: none; display: inline-block; background: var(--ro-muted); }
  .dot.heat { background: var(--ro-heat); } .dot.ok { background: var(--ro-ok); } .dot.wait { background: var(--ro-wait); }
  .dot.cold { background: var(--ro-cold); } .dot.red { background: var(--ro-red); } .dot.dark { background: var(--ro-text); }
  .dot.muted { background: #9aa0aa; }
  .tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(230px, 1fr)); gap: 16px; }
  .tile, .card { background: var(--ro-card); border: 1px solid var(--ro-line); border-radius: 14px; box-sizing: border-box; }
  .tile { padding: 16px 18px; display: flex; flex-direction: column; gap: 8px; }
  .tile-name { font-size: 13px; font-weight: 500; color: var(--ro-muted); }
  .big { font-size: 34px; font-weight: 500; letter-spacing: -0.02em; line-height: 1.05; }
  .of { font-size: 15px; font-weight: 400; color: var(--ro-muted); }
  .bar { position: relative; height: 8px; border-radius: 999px; background: var(--ro-soft); }
  .fill { height: 100%; border-radius: 999px; }
  .fill.heat { background: var(--ro-heat); } .fill.cold { background: var(--ro-cold); }
  .mark { position: absolute; top: -3px; width: 2px; height: 14px; background: var(--ro-wait); }
  .card { padding: 18px 20px; display: flex; flex-direction: column; gap: 14px; min-width: 0; }
  .card-head { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: baseline; gap: 8px; }
  .card-head.col { flex-direction: column; align-items: stretch; gap: 4px; }
  .card-head.col p { font-size: 14px; }
  .card-head.sub { margin-top: 4px; }
  .legend { display: flex; flex-wrap: wrap; gap: 6px 16px; font-size: 12px; color: var(--ro-muted); }
  .legend span { display: inline-flex; align-items: center; gap: 6px; }
  .legend i { display: inline-block; }
  .key-line { width: 16px; height: 3px; border-radius: 2px; background: var(--ro-muted); }
  .key-line.heat { background: var(--ro-heat); } .key-line.cold { background: var(--ro-cold); } .key-line.red { background: var(--ro-red); }
  .key-line.thin { height: 2px; }
  .key-dash { width: 16px; height: 0; border-top: 2px dashed var(--ro-text); }
  .key-dash.wait { border-top-color: var(--ro-wait); }
  .key-box { width: 14px; height: 10px; }
  .key-box.band { background: var(--ro-band); } .key-box.radiators { background: color-mix(in srgb, #e8692a 45%, transparent); }
  .plot { position: relative; }
  .plot svg { position: absolute; inset: 0; width: 100%; height: 100%; overflow: visible; }
  .band { fill: var(--ro-band); }
  .over { fill: color-mix(in srgb, #d63a2f 9%, transparent); }
  .grid { stroke: var(--ro-line); stroke-width: 1; vector-effect: non-scaling-stroke; }
  .axis { stroke: var(--ro-line); stroke-width: 1.5; vector-effect: non-scaling-stroke; }
  .temp { fill: none; stroke: var(--ro-heat); stroke-width: 3; stroke-linejoin: round; vector-effect: non-scaling-stroke; }
  .target { fill: none; stroke: var(--ro-text); stroke-width: 2; stroke-dasharray: 6 5; vector-effect: non-scaling-stroke; }
  .radiators { fill: color-mix(in srgb, #e8692a 45%, transparent); }
  .gridline { fill: none; stroke: var(--ro-cold); stroke-width: 1.2; stroke-opacity: 0.8; vector-effect: non-scaling-stroke; }
  .budget { fill: none; stroke: var(--ro-muted); stroke-width: 2; vector-effect: non-scaling-stroke; }
  .limit { stroke: var(--ro-wait); stroke-width: 1.5; stroke-dasharray: 6 5; vector-effect: non-scaling-stroke; }
  .subscription { stroke: var(--ro-red); stroke-width: 2; vector-effect: non-scaling-stroke; }
  .ylab { position: absolute; right: 2px; font-size: 11px; color: var(--ro-muted); background: var(--ro-card); padding: 0 3px; border-radius: 4px; }
  .flag { position: absolute; font-size: 12px; font-weight: 500; white-space: nowrap; background: var(--ro-card); border: 1px solid var(--ro-line); border-radius: 6px; padding: 1px 6px; }
  .flag.heat { color: color-mix(in srgb, #e8692a 75%, var(--ro-text)); }
  .flag.wait { color: var(--ro-wait-text); border-color: var(--ro-wait-soft); }
  .flag.red { color: var(--ro-red-text); }
  .flag.cold { color: color-mix(in srgb, #2f6fd6 80%, var(--ro-text)); }
  .flag-line { position: absolute; width: 1px; background: var(--ro-line); }
  .over-label { position: absolute; left: 4px; top: 2px; font-size: 11px; font-weight: 500; color: var(--ro-red-text); }
  .peak-dot { position: absolute; width: 12px; height: 12px; margin-left: -6px; border-radius: 50%; background: var(--ro-cold); box-shadow: 0 0 0 3px var(--ro-card); }
  .peak-dot.wait { background: var(--ro-wait); } .peak-dot.red { background: var(--ro-red); }
  .peak-label { position: absolute; top: 3px; font-size: 12px; font-weight: 500; background: var(--ro-card); border: 1px solid var(--ro-line); border-radius: 6px; padding: 1px 6px; white-space: nowrap; }
  .peak-label.wait { color: var(--ro-wait-text); } .peak-label.red { color: var(--ro-red-text); }
  .axis-row { position: relative; height: 16px; font-size: 12px; color: var(--ro-muted); }
  .axis-row span { position: absolute; transform: translateX(-50%); white-space: nowrap; }
  .axis-row span[style^="right"], .axis-row span[style^="left:0"] { transform: none; }
  .axis-row.outdoor { margin-top: 2px; }
  .row { display: flex; flex-wrap: wrap; gap: 16px; align-items: flex-start; }
  .half { flex: 1 1 520px; }
  .wide { flex: 2 1 540px; }
  .narrow { flex: 1 1 340px; }
  .ruler { position: relative; height: 112px; }
  .window { position: absolute; top: 22px; height: 30px; background: var(--ro-soft); border-radius: 6px; }
  .warm { position: absolute; top: 22px; height: 30px; background: color-mix(in srgb, #e8692a 45%, transparent); }
  .warm.lead { top: 30px; height: 14px; background: color-mix(in srgb, #e8692a 22%, transparent); }
  .peak-line { position: absolute; top: 12px; width: 2px; height: 98px; background: var(--ro-red); }
  .rl { position: absolute; font-size: 12px; white-space: nowrap; }
  .rl.top { top: 0; font-size: 11px; color: var(--ro-muted); }
  .rl.top.end { transform: translateX(-100%); }
  .rl.edge { top: 30px; font-size: 11px; color: var(--ro-muted); }
  .rl.zone { font-weight: 500; }
  .rl.peak { top: 94px; font-weight: 500; color: var(--ro-red-text); transform: translateX(-100%); }
  .stats { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; }
  .stats.two { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .stats > div { background: var(--ro-soft); border-radius: 10px; padding: 12px; display: flex; flex-direction: column; gap: 4px; }
  .stats strong { font-size: 20px; font-weight: 500; }
  .note { font-size: 13px; padding: 10px 12px; border-radius: 10px; background: var(--ro-soft); color: var(--ro-muted); }
  .note.warn { background: var(--ro-wait-soft); color: var(--ro-wait-text); }
  .scroll { overflow-x: auto; }
  .t { width: 100%; border-collapse: separate; border-spacing: 0; font-size: 14px; }
  .t th, .t td { padding: 9px 8px; border-bottom: 1px solid var(--ro-line); text-align: left; }
  .t thead th { font-size: 12px; font-weight: 500; color: var(--ro-muted); background: var(--ro-soft); white-space: normal; }
  .t tbody th { font-weight: 500; }
  .t tbody tr:last-child th, .t tbody tr:last-child td { border-bottom: none; }
  .t td.strong { font-weight: 500; }
  .t td.muted { white-space: normal; }
  .status { display: inline-flex; align-items: center; gap: 6px; }
  .log { list-style: none; margin: 0; padding: 0; max-height: 560px; overflow-y: auto; }
  .log li { display: flex; gap: 12px; padding: 9px 0; border-bottom: 1px solid var(--ro-line); }
  .log li:last-child { border-bottom: none; }
  .log .time { width: 46px; flex: none; font-size: 14px; font-weight: 500; }
  .log .dot { margin-top: 5px; }
  .log .what { display: flex; flex-direction: column; gap: 2px; font-size: 14px; }
  .log .what strong { font-weight: 500; }
  .log .what .muted { font-size: 13px; }
  .gauge-wrap { display: flex; flex-direction: column; gap: 6px; }
  .gauge-top, .gauge-bottom { position: relative; height: 16px; font-size: 12px; }
  .gauge-top span, .gauge-bottom span { position: absolute; white-space: nowrap; }
  .gauge-top span { color: var(--ro-wait-text); }
  .gauge-bottom span { color: var(--ro-muted); }
  .gauge-bottom span.red { color: var(--ro-red-text); font-weight: 500; }
  .gauge { position: relative; height: 14px; border-radius: 999px; }
  .gmark { position: absolute; top: -4px; width: 2px; height: 22px; }
  .gmark.wait { background: var(--ro-wait); } .gmark.red { width: 3px; background: var(--ro-red); border-radius: 2px; }
  .gdot { position: absolute; top: 2px; width: 10px; height: 10px; margin-left: -5px; border-radius: 50%; background: var(--ro-cold); box-shadow: 0 0 0 2px var(--ro-card); }
  .gdot.wait { background: var(--ro-wait); } .gdot.red { background: var(--ro-red); } .gdot.ok { background: var(--ro-ok); }
  .text { line-height: 1.5; font-size: 13px; }
  .empty { padding: 40px 0; text-align: center; color: var(--ro-muted); }
  .error { padding: 24px; text-align: center; color: var(--ro-muted); }
  @media (max-width: 600px) {
    .wrap { padding: 12px 8px 32px; }
    h1 { font-size: 22px; }
    .big { font-size: 28px; }
    .stats { grid-template-columns: 1fr; }
    .legend { gap: 4px 12px; }
    .wordy, .opt, .axis-row .odd, .axis-row .late { display: none; }
    .t { font-size: 13px; }
  }
`;

// ------------------------------------------------------- the shared view

class RadiatorOrchestratorOverview extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._data = null;
    this._error = null;
    this._html = "";
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (first && this.isConnected) this._subscribe();
  }

  connectedCallback() {
    if (this._hass && !this._unsub) this._subscribe();
    // Relative positions move with time even when nothing is sent.
    this._timer = setInterval(() => this._render(), 60000);
    // Chart flags are placed by their real width: again on every resize.
    this._resize = new ResizeObserver(() => placeFlags(this.shadowRoot));
    this._resize.observe(this);
    this._render();
  }

  disconnectedCallback() {
    clearInterval(this._timer);
    this._resize?.disconnect();
    this._unsubscribe();
  }

  async _subscribe() {
    if (this._unsub || this._subscribing) return;
    this._subscribing = true;
    try {
      this._unsub = await this._hass.connection.subscribeMessage(
        (data) => {
          this._data = data;
          this._received = Date.now();
          this._error = null;
          this._render();
        },
        { type: `${DOMAIN}/subscribe` },
      );
    } catch (err) {
      this._error = err?.message || String(err);
      this._render();
      // Integration loading or reloading: try again shortly.
      setTimeout(() => this.isConnected && this._subscribe(), 15000);
    } finally {
      this._subscribing = false;
    }
  }

  _unsubscribe() {
    if (this._unsub) {
      Promise.resolve(this._unsub()).catch(() => {});
      this._unsub = null;
    }
  }

  _render() {
    let html;
    if (this._data) {
      try {
        // The server's clock, moved on by the time since the message.
        const now = new Date(new Date(this._data.now).getTime() + (Date.now() - this._received));
        html = renderOverview(this._data, now);
      } catch (err) {
        console.error("radiator-orchestrator panel:", err);
        html = `<p class="error">Affichage impossible : ${esc(err?.message || err)}</p>`;
      }
    }
    else if (this._error) html = `<p class="error">Radiator Orchestrator ne répond pas (${esc(this._error)}). Nouvel essai dans quelques secondes.</p>`;
    else html = `<p class="error">Chargement…</p>`;
    if (html === this._html) return;
    this._html = html;
    const scroll = this.shadowRoot.querySelector(".log")?.scrollTop;
    this.shadowRoot.innerHTML = `<style>${STYLE}</style>${html}`;
    placeFlags(this.shadowRoot);
    const log = this.shadowRoot.querySelector(".log");
    if (log && scroll) log.scrollTop = scroll;
  }
}

// ----------------------------------------------------------------- panel

class RadiatorOrchestratorPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this.shadowRoot.innerHTML = `
      <style>
        :host { display: block; min-height: 100vh; background: var(--primary-background-color); font-family: var(--paper-font-body1_-_font-family, Roboto, system-ui, sans-serif); }
        .toolbar { position: sticky; top: 0; z-index: 2; height: var(--header-height, 56px); display: flex; align-items: center; gap: 8px; padding: 0 12px; box-sizing: border-box; background: var(--app-header-background-color, var(--primary-color)); color: var(--app-header-text-color, #fff); border-bottom: var(--app-header-border-bottom, none); }
        .title { font-size: 20px; font-weight: 400; flex: 1; }
        .updated { font-size: 13px; opacity: 0.85; }
      </style>
      <div class="toolbar"><span class="menu"></span><span class="title">Chauffage</span></div>
    `;
    this._menu = document.createElement("ha-menu-button");
    this.shadowRoot.querySelector(".menu").appendChild(this._menu);
    this._view = document.createElement("radiator-orchestrator-overview");
    this.shadowRoot.appendChild(this._view);
  }

  set hass(hass) {
    this._menu.hass = hass;
    this._view.hass = hass;
  }

  set narrow(narrow) {
    this._menu.narrow = narrow;
  }

  set panel(_panel) {}

  set route(_route) {}
}

// ------------------------------------------------------------------ card

class RadiatorOrchestratorOverviewCard extends HTMLElement {
  setConfig(config) {
    this._config = config || {};
    if (!this._view) {
      this._view = document.createElement("radiator-orchestrator-overview");
      this.appendChild(this._view);
    }
  }

  set hass(hass) {
    if (this._view) this._view.hass = hass;
  }

  getCardSize() {
    return 24;
  }

  getGridOptions() {
    return { columns: "full", rows: "auto" };
  }

  static getStubConfig() {
    return {};
  }
}

if (!customElements.get("radiator-orchestrator-overview")) {
  customElements.define("radiator-orchestrator-overview", RadiatorOrchestratorOverview);
}
if (!customElements.get("radiator-orchestrator-panel")) {
  customElements.define("radiator-orchestrator-panel", RadiatorOrchestratorPanel);
}
if (!customElements.get("radiator-orchestrator-overview-card")) {
  customElements.define("radiator-orchestrator-overview-card", RadiatorOrchestratorOverviewCard);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: "radiator-orchestrator-overview-card",
    name: "Radiator Orchestrator — vue d’ensemble",
    description: "Le panneau Chauffage en carte : 24 h, relance du matin, pièces, décisions, abonnement.",
    preview: false,
  });
}
