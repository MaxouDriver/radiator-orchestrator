/*
 * Radiator Orchestrator — carte de tableau de bord.
 *
 * Plain JavaScript, no build step: this file is served as is by the
 * integration (see card.py). It finds the orchestrator's entities by
 * platform and translation key, so the card needs no configuration:
 *
 *   type: custom:radiator-orchestrator-card
 *
 * The card only talks to the orchestrator's entities (mode, comfort targets,
 * managed switches), never to the thermostats: the orchestrator sends the
 * targets, and a change made directly on a VTherm would be taken as a
 * manual override.
 */

const DOMAIN = "radiator_orchestrator";
const CARD = "radiator-orchestrator-card";
const STEP = 0.5;
const SEND_DELAY_MS = 700;

// ------------------------------------------------------------------ helpers

const num = (v) => {
  const n = parseFloat(v);
  return Number.isFinite(n) ? n : null;
};

const deg = (v) => (v === null ? "—" : `${v.toFixed(1).replace(".", ",")}°`);

const signed = (v) =>
  `${v > 0 ? "+" : "−"}${Math.abs(v).toFixed(1).replace(".", ",").replace(",0", "")}°`;

const esc = (s) =>
  String(s).replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c],
  );

const watts = (w) => `${Math.round(w).toLocaleString("fr-FR")} W`;

/** "demain à 18:00", "dimanche à 18:00", "le 24/12 à 18:00". */
function whenLabel(date, now = new Date()) {
  const time = date.toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" });
  const day = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const days = Math.round((day(date) - day(now)) / 86400000);
  if (days === 0) return `aujourd’hui à ${time}`;
  if (days === 1) return `demain à ${time}`;
  if (days > 1 && days < 7) {
    return `${date.toLocaleDateString("fr-FR", { weekday: "long" })} à ${time}`;
  }
  return `le ${date.toLocaleDateString("fr-FR", { day: "2-digit", month: "2-digit" })} à ${time}`;
}

/** Local "YYYY-MM-DD HH:MM:SS", the format datetime.set_value expects. */
function localStamp(d) {
  const p = (n) => String(n).padStart(2, "0");
  return (
    `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ` +
    `${p(d.getHours())}:${p(d.getMinutes())}:00`
  );
}

/** Quick return times offered when leaving. */
function awayChoices(now = new Date()) {
  const at = (addDays, hour) => {
    const d = new Date(now.getFullYear(), now.getMonth(), now.getDate() + addDays, hour, 0, 0);
    return d;
  };
  const choices = [];
  const tonight = at(0, 18);
  if (tonight - now > 60 * 60 * 1000) choices.push({ id: "tonight", label: "Ce soir 18 h", date: tonight });
  choices.push({ id: "tomorrow", label: "Demain 18 h", date: at(1, 18) });
  choices.push({ id: "3d", label: "Dans 3 jours", date: at(3, 18) });
  choices.push({ id: "7d", label: "Dans 7 jours", date: at(7, 18) });
  choices.push({ id: "none", label: "Sans date", date: null });
  return choices;
}

// --------------------------------------------------------------- discovery

/**
 * Find the hub and its zones from the entity and device registries.
 * Returns null when the integration is not set up.
 */
export function discover(hass, wantedHub) {
  const byDevice = new Map();
  for (const ent of Object.values(hass.entities || {})) {
    if (ent.platform !== DOMAIN || !ent.device_id || !ent.translation_key) continue;
    if (!byDevice.has(ent.device_id)) byDevice.set(ent.device_id, {});
    byDevice.get(ent.device_id)[ent.translation_key] = ent.entity_id;
  }
  const hubs = [...byDevice.entries()].filter(([, keys]) => keys.mode);
  if (!hubs.length) return null;
  const [hubId, hub] =
    hubs.find(([id]) => id === wantedHub) ||
    hubs.find(([id]) => hass.devices?.[id]?.name === wantedHub) ||
    hubs[0];
  const zones = [...byDevice.entries()]
    .filter(([id, keys]) => keys.comfort_target && hass.devices?.[id]?.via_device_id === hubId)
    .map(([id, keys]) => ({
      id,
      name: hass.devices[id].name_by_user || hass.devices[id].name || "Pièce",
      keys,
    }))
    .sort((a, b) => a.name.localeCompare(b.name, "fr"));
  return { hubId, hub, zones };
}

// ------------------------------------------------------------- view model

const TEMPO = {
  blue: { label: "Tempo bleu", tone: "blue" },
  white: { label: "Tempo blanc", tone: "white" },
  red: { label: "Tempo rouge", tone: "red" },
};

const BUDGET = {
  off_peak: "Heures creuses · budget complet",
  smooth: "Heures pleines · budget lissé",
  catch_up: "Rattrapage · budget complet",
  solar: "Surplus solaire",
  grid_unknown: "Réseau inconnu · budget lissé",
  overload_cut: "Surcharge · radiateurs coupés",
};

/** Why the effective target differs from the comfort target, in French. */
export function explain(components) {
  const c = components || {};
  const parts = [];
  if (c.tempo < 0) parts.push(`jour rouge ${signed(c.tempo)}`);
  if (c.tempo > 0) parts.push(`préchauffage ${signed(c.tempo)}`);
  if (c.night) parts.push(`nuit ${signed(c.night)}`);
  if (c.primary_heat) parts.push(`PAC prioritaire ${signed(c.primary_heat)}`);
  if (c.solar) parts.push(`solaire ${signed(c.solar)}`);
  if (c.morning) parts.push(`relance du matin ${signed(c.morning)}`);
  if (c.frost_floor) parts.push("plancher hors-gel");
  if (c.overload_cut) parts.push("coupure surcharge");
  return parts.join(", ");
}

/** What the radiator is doing right now, from its Versatile Thermostat. */
export function radiatorStatus(climate) {
  if (!climate || climate.state === "unavailable" || climate.state === "unknown") {
    return { label: "Thermostat indisponible", tone: "muted" };
  }
  if (climate.state === "off") return { label: "Radiateur éteint", tone: "muted" };
  const a = climate.attributes || {};
  if (a.power_manager?.overpowering_state === "on" || a.overpowering_state === "on") {
    return { label: "En attente · budget plein", tone: "wait" };
  }
  if (a.hvac_action === "heating") return { label: "Chauffe", tone: "heat" };
  return { label: "À température", tone: "ok" };
}

export function buildModel(hass, found, pending, now = new Date()) {
  const st = (id) => (id ? hass.states[id] : undefined);
  const { hub, zones } = found;
  const away = st(hub.mode)?.state === "away";
  const awayTemp = num(st(hub.away_temperature)?.state);
  const untilRaw = st(hub.away_until)?.state;
  const until = untilRaw && !["unknown", "unavailable"].includes(untilRaw) ? new Date(untilRaw) : null;

  const budget = st(hub.heating_budget);
  const budgetW = num(budget?.state);
  const ba = budget?.attributes || {};
  const radiatorsW = num(ba.radiators_power_w);
  const summary = st(hub.summary)?.attributes || {};

  const rows = zones.map((z) => {
    const comfortState = st(z.keys.comfort_target);
    const effective = st(z.keys.effective_target);
    const ea = effective?.attributes || {};
    const climate = st(ea.thermostat);
    const managed = st(z.keys.managed)?.state !== "off";
    const comfort = pending[z.id] ?? num(comfortState?.state);
    const target = num(effective?.state);
    const status = radiatorStatus(climate);
    const current = num(climate?.attributes?.current_temperature);

    let detail;
    if (!managed) detail = "Non piloté : la consigne se règle dans le thermostat";
    else if (ea.held) detail = "Réglage manuel respecté pour l’instant";
    else if (away) detail = `Envoyé ${deg(target)} · confort ${deg(comfort)} au retour`;
    else {
      const why = explain(ea.components);
      detail = why ? `Envoyé ${deg(target)} (${why})` : `Envoyé ${deg(target)}`;
    }
    return {
      id: z.id,
      name: z.name,
      managed,
      locked: away || !managed || comfort === null,
      shown: !managed ? "—" : away ? deg(awayTemp ?? target) : deg(comfort),
      comfort,
      min: num(comfortState?.attributes?.min) ?? 7,
      max: num(comfortState?.attributes?.max) ?? 25,
      status: away && managed ? { label: "Absence", tone: "away" } : status,
      detail,
      current,
    };
  });

  const temps = rows.map((r) => r.current).filter((t) => t !== null);
  const lo = temps.length ? Math.min(...temps) : null;
  const hi = temps.length ? Math.max(...temps) : null;
  const sameTemp = lo !== null && hi - lo < 0.15;
  const heating = rows.filter((r) => r.managed && r.status.tone === "heat").length;

  let headline;
  if (away) headline = `Absence · ${deg(awayTemp)} partout`;
  else if (heating === 0) headline = "Aucun radiateur en chauffe";
  else headline = `${heating} radiateur${heating > 1 ? "s" : ""} en chauffe`;

  const chips = [];
  const tempo = TEMPO[ba.tempo_today];
  if (tempo) chips.push(tempo);
  if (ba.red_day_peak) chips.push({ label: "Pointe rouge", tone: "red" });
  if (ba.preheat) chips.push({ label: "Préchauffage", tone: "heat" });

  return {
    away,
    awayLabel: until ? `Retour automatique ${whenLabel(until, now)}` : "Pas de retour automatique",
    awayTemp,
    headline,
    temperature: lo === null ? "—" : sameTemp ? deg(lo) : `${deg(lo)}–${deg(hi).replace("°", "")}°`,
    temperatureNote: lo === null ? "" : sameTemp ? "Intérieur" : "Selon la pièce",
    showRowTemps: !sameTemp,
    chips,
    budgetLabel: BUDGET[ba.reason] || "",
    budgetW,
    radiatorsW,
    load: budgetW && radiatorsW !== null ? Math.min(radiatorsW / budgetW, 1) : null,
    over: budgetW !== null && radiatorsW !== null && radiatorsW > budgetW + 50,
    observing: summary.applying === false,
    warnings: Array.isArray(summary.warnings) ? summary.warnings : [],
    lastRun: summary.last_run ? new Date(summary.last_run) : null,
    rows,
    canShiftAll: !away && rows.some((r) => r.managed && r.comfort !== null),
  };
}

// --------------------------------------------------------------------- view

const ICON_HOME =
  '<path d="M3 10.5 12 3l9 7.5V20a1 1 0 0 1-1 1h-5v-6h-6v6H4a1 1 0 0 1-1-1z"/>';
const ICON_AWAY =
  '<path d="M17 8h1a4 4 0 0 1 0 8h-1"/><path d="M3 8h14v9a4 4 0 0 1-4 4H7a4 4 0 0 1-4-4z"/><path d="M7 2v3M11 2v3M15 2v3"/>';
const svg = (paths) =>
  `<svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${paths}</svg>`;

export function renderHtml(m, ui, title) {
  const chips = m.chips
    .map((c) => `<span class="chip ${c.tone}"><span class="dot"></span>${esc(c.label)}</span>`)
    .join("");

  const awayPanel = !m.away
    ? ""
    : `<div class="away">
        <div class="away-text">
          <strong>Toutes les pièces à ${esc(deg(m.awayTemp))}</strong>
          <span>${esc(m.awayLabel)}</span>
        </div>
        <button type="button" class="ghost" data-action="toggle-choices" aria-expanded="${ui.choices}">Changer</button>
      </div>`;

  const choices = !ui.choices
    ? ""
    : `<div class="choices" role="group" aria-label="Retour prévu">
        ${awayChoices()
          .map((c) => `<button type="button" class="pill" data-action="away-until" data-choice="${c.id}">${esc(c.label)}</button>`)
          .join("")}
      </div>`;

  const budget =
    m.budgetW === null
      ? ""
      : `<div class="budget">
          <div class="budget-line">
            <span class="chips">${chips}<span class="muted">${esc(m.budgetLabel)}</span></span>
            <span>${m.radiatorsW === null ? "" : `<strong>${watts(m.radiatorsW)}</strong> / `}${watts(m.budgetW)}</span>
          </div>
          ${
            m.load === null
              ? ""
              : `<div class="bar" role="img" aria-label="Radiateurs : ${watts(m.radiatorsW)} sur un budget de ${watts(m.budgetW)}"><div class="fill${m.over ? " over" : ""}" style="width:${Math.round(m.load * 100)}%"></div></div>`
          }
        </div>`;

  const rows = m.rows
    .map(
      (r) => `<div class="zone${r.managed ? "" : " off"}">
        <div class="zone-main">
          <div class="zone-text">
            <span class="zone-name">${esc(r.name)}${m.showRowTemps && r.current !== null ? ` <span class="muted">· ${esc(deg(r.current))}</span>` : ""}</span>
            <span class="status"><span class="dot ${r.status.tone}"></span>${esc(r.status.label)}</span>
          </div>
          <div class="stepper">
            <button type="button" class="step" data-action="down" data-zone="${r.id}" aria-label="Baisser ${esc(r.name)}" ${r.locked || r.comfort <= r.min ? "disabled" : ""}>−</button>
            <span class="value${r.managed ? "" : " muted"}${m.away && r.managed ? " cold" : ""}" aria-live="polite">${esc(r.shown)}</span>
            <button type="button" class="step" data-action="up" data-zone="${r.id}" aria-label="Monter ${esc(r.name)}" ${r.locked || r.comfort >= r.max ? "disabled" : ""}>+</button>
          </div>
        </div>
        <div class="zone-foot">
          <span class="muted">${esc(r.detail)}</span>
          <button type="button" class="toggle" data-action="managed" data-zone="${r.id}" role="switch" aria-checked="${r.managed}" aria-label="Piloter ${esc(r.name)}">
            Piloté <span class="track"><span class="knob"></span></span>
          </button>
        </div>
      </div>`,
    )
    .join("");

  const footer = [];
  if (m.observing) footer.push("Mode observation : rien n’est envoyé aux thermostats");
  for (const w of m.warnings) footer.push(`⚠ ${w}`);
  if (!footer.length && m.lastRun) {
    footer.push(
      `Dernier calcul à ${m.lastRun.toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" })}`,
    );
  }

  return `
    <ha-card>
      <div class="card">
        <div class="head">
          <div>
            <h2>${esc(title)}</h2>
            <p class="muted">${esc(m.headline)}</p>
          </div>
          <div class="temp">
            <span class="big">${esc(m.temperature)}</span>
            <span class="muted small">${esc(m.temperatureNote)}</span>
          </div>
        </div>

        <div class="segment" role="group" aria-label="Mode de la maison">
          <button type="button" data-action="mode" data-mode="normal" aria-pressed="${!m.away}" class="${m.away ? "" : "on home"}">${svg(ICON_HOME)}À la maison</button>
          <button type="button" data-action="mode" data-mode="away" aria-pressed="${m.away}" class="${m.away ? "on away-on" : ""}">${svg(ICON_AWAY)}Absent</button>
        </div>
        ${awayPanel}
        ${choices}
        ${budget}

        <div class="rule"></div>

        <div class="all">
          <div class="zone-text">
            <span class="zone-name">Toute la maison</span>
            <span class="muted small">Décale chaque pièce pilotée de 0,5 °C</span>
          </div>
          <div class="stepper">
            <button type="button" class="step outline" data-action="all-down" aria-label="Baisser toute la maison" ${m.canShiftAll ? "" : "disabled"}>−</button>
            <button type="button" class="step outline" data-action="all-up" aria-label="Monter toute la maison" ${m.canShiftAll ? "" : "disabled"}>+</button>
          </div>
        </div>

        <div class="zones">${rows}</div>
        ${footer.length ? `<p class="foot">${footer.map(esc).join("<br>")}</p>` : ""}
      </div>
    </ha-card>`;
}

const STYLE = `
  :host {
    --ro-heat: var(--state-climate-heat-color, #e8692a);
    --ro-cold: var(--state-climate-cool-color, #2f6fd6);
    --ro-ok: #2f9e6a;
    --ro-wait: #c98a00;
    --ro-text: var(--primary-text-color, #1b1d22);
    --ro-muted: var(--secondary-text-color, #5b616e);
    --ro-line: var(--divider-color, #ecedf0);
    --ro-soft: rgba(127, 127, 127, 0.1);
    --ro-surface: var(--ha-card-background, var(--card-background-color, #fff));
    display: block;
  }
  ha-card { overflow: hidden; }
  .card { padding: 20px; display: flex; flex-direction: column; gap: 16px; color: var(--ro-text); }
  .muted { color: var(--ro-muted); }
  .small { font-size: 12px; }
  h2 { margin: 0; font-size: 20px; font-weight: 700; letter-spacing: -0.01em; }
  p { margin: 2px 0 0; font-size: 13px; }
  .head { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; }
  .temp { display: flex; flex-direction: column; align-items: flex-end; gap: 4px; }
  .big { font-size: 32px; font-weight: 600; line-height: 1; letter-spacing: -0.02em; }
  button { font: inherit; color: inherit; cursor: pointer; }
  button:disabled { cursor: default; opacity: 0.4; }
  button:focus-visible { outline: 2px solid var(--primary-color, #1f5fbf); outline-offset: 2px; }
  .segment { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 4px; background: var(--ro-soft); border-radius: 12px; padding: 4px; }
  .segment button { display: flex; align-items: center; justify-content: center; gap: 8px; min-height: 44px; border: none; border-radius: 9px; background: transparent; color: var(--ro-muted); font-size: 14px; font-weight: 600; }
  .segment button.on { background: var(--ro-surface); box-shadow: 0 1px 3px rgba(0, 0, 0, 0.15); }
  .segment button.home { color: var(--ro-heat); }
  .segment button.away-on { color: var(--ro-cold); }
  .away { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 12px 14px; border-radius: 12px; background: color-mix(in srgb, var(--ro-cold) 12%, transparent); }
  .away-text { display: flex; flex-direction: column; gap: 2px; font-size: 13px; }
  .away-text strong { font-size: 14px; }
  .ghost { min-height: 44px; padding: 0 14px; border-radius: 10px; border: 1px solid color-mix(in srgb, var(--ro-cold) 35%, transparent); background: var(--ro-surface); font-size: 13px; font-weight: 600; }
  .choices { display: flex; flex-wrap: wrap; gap: 8px; }
  .pill { min-height: 36px; padding: 0 12px; border-radius: 999px; border: 1px solid var(--ro-line); background: var(--ro-surface); font-size: 13px; }
  .budget { display: flex; flex-direction: column; gap: 8px; font-size: 13px; }
  .budget-line { display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; }
  .budget strong { font-weight: 600; }
  .chips { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
  .chip { display: inline-flex; align-items: center; gap: 6px; padding: 3px 8px; border-radius: 999px; font-size: 12px; font-weight: 600; background: var(--ro-soft); }
  .chip.blue { background: color-mix(in srgb, #2f6fd6 14%, transparent); }
  .chip.red { background: color-mix(in srgb, #d63a2f 16%, transparent); }
  .chip.heat { background: color-mix(in srgb, var(--ro-heat) 16%, transparent); }
  .dot { width: 8px; height: 8px; border-radius: 50%; flex: none; background: var(--ro-muted); }
  .chip.blue .dot { background: #2f6fd6; }
  .chip.white .dot { background: #fff; box-shadow: 0 0 0 1px #9aa0aa; }
  .chip.red .dot { background: #d63a2f; }
  .chip.heat .dot, .dot.heat { background: var(--ro-heat); }
  .dot.ok { background: var(--ro-ok); }
  .dot.wait { background: var(--ro-wait); }
  .dot.away { background: var(--ro-cold); }
  .bar { height: 8px; border-radius: 999px; background: var(--ro-soft); overflow: hidden; }
  .fill { height: 100%; border-radius: 999px; background: var(--ro-heat); transition: width 0.4s; }
  .fill.over { background: #d63a2f; }
  .rule { height: 1px; background: var(--ro-line); }
  .all, .zone-main { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
  .zone-text { display: flex; flex-direction: column; gap: 3px; min-width: 0; }
  .zone-name { font-size: 15px; font-weight: 600; }
  .status { display: flex; align-items: center; gap: 6px; font-size: 13px; color: var(--ro-muted); }
  .stepper { display: flex; align-items: center; gap: 4px; flex: none; }
  .step { width: 44px; height: 44px; border-radius: 12px; border: none; background: var(--ro-soft); font-size: 20px; line-height: 1; }
  .step.outline { background: transparent; border: 1px solid var(--ro-line); }
  .value { width: 64px; text-align: center; font-size: 22px; font-weight: 600; letter-spacing: -0.02em; }
  .value.cold { color: var(--ro-cold); }
  .zones { display: flex; flex-direction: column; gap: 10px; }
  .zone { display: flex; flex-direction: column; gap: 6px; padding: 12px 12px 6px 14px; border-radius: 14px; border: 1px solid var(--ro-line); }
  .zone.off { background: var(--ro-soft); }
  .zone-foot { display: flex; align-items: center; justify-content: space-between; gap: 10px; font-size: 12px; }
  .toggle { display: inline-flex; align-items: center; gap: 8px; min-height: 36px; padding: 0 4px; border: none; background: transparent; font-size: 12px; font-weight: 500; flex: none; }
  .track { position: relative; width: 34px; height: 20px; border-radius: 999px; background: #c9cdd4; transition: background 0.2s; }
  .knob { position: absolute; top: 2px; left: 2px; width: 16px; height: 16px; border-radius: 50%; background: #fff; transition: left 0.2s; }
  .toggle[aria-checked="true"] .track { background: var(--ro-heat); }
  .toggle[aria-checked="true"] .knob { left: 16px; }
  .foot { margin: 0; font-size: 12px; text-align: center; color: var(--ro-muted); }
  .error { padding: 16px; }
`;

// --------------------------------------------------------------- the card

class RadiatorOrchestratorCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._ui = { choices: false };
    this._pending = {}; // zone id -> comfort value shown before HA confirms it
    this._timers = {};
    this._html = "";
    this.shadowRoot.addEventListener("click", (ev) => this._onClick(ev));
  }

  setConfig(config) {
    this._config = { title: "Chauffage", ...(config || {}) };
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
    this._render();
  }

  getCardSize() {
    return 3 + 2 * (this._found?.zones.length || 4);
  }

  getGridOptions() {
    return { columns: 12, min_columns: 6 };
  }

  static getStubConfig() {
    return {};
  }

  _render() {
    if (!this._hass || !this._config) return;
    this._found = discover(this._hass, this._config.hub);
    let html;
    if (!this._found) {
      html = `<ha-card><div class="error">Radiator Orchestrator n’est pas configuré, ou ses entités ne sont pas encore chargées.</div></ha-card>`;
    } else {
      // Drop a pending value once Home Assistant reports it.
      for (const z of this._found.zones) {
        const v = num(this._hass.states[z.keys.comfort_target]?.state);
        if (z.id in this._pending && !(z.id in this._timers) && v === this._pending[z.id]) {
          delete this._pending[z.id];
        }
      }
      this._model = buildModel(this._hass, this._found, this._pending);
      html = renderHtml(this._model, this._ui, this._config.title);
    }
    if (html === this._html) return; // most state changes do not concern the card
    this._html = html;
    // Keep keyboard focus on the same control across a redraw.
    const focused = this.shadowRoot.activeElement;
    const key = focused?.dataset
      ? `${focused.dataset.action}|${focused.dataset.zone || ""}|${focused.dataset.mode || focused.dataset.choice || ""}`
      : null;
    this.shadowRoot.innerHTML = `<style>${STYLE}</style>${html}`;
    if (key) {
      for (const el of this.shadowRoot.querySelectorAll("[data-action]")) {
        const k = `${el.dataset.action}|${el.dataset.zone || ""}|${el.dataset.mode || el.dataset.choice || ""}`;
        if (k === key) {
          el.focus();
          break;
        }
      }
    }
  }

  _call(domain, service, data) {
    return this._hass.callService(domain, service, data).catch((err) => {
      // Surface the error the way Home Assistant does for its own controls.
      this.dispatchEvent(
        new CustomEvent("hass-notification", {
          detail: { message: `Échec : ${err.message || err}` },
          bubbles: true,
          composed: true,
        }),
      );
    });
  }

  _zone(id) {
    return this._found.zones.find((z) => z.id === id);
  }

  /** Show the new value now, send it once the clicks stop. */
  _setComfort(zoneId, value) {
    const row = this._model.rows.find((r) => r.id === zoneId);
    if (!row) return;
    const v = Math.min(row.max, Math.max(row.min, Math.round(value / STEP) * STEP));
    this._pending[zoneId] = v;
    clearTimeout(this._timers[zoneId]);
    this._timers[zoneId] = setTimeout(async () => {
      delete this._timers[zoneId];
      await this._call("number", "set_value", {
        entity_id: this._zone(zoneId).keys.comfort_target,
        value: v,
      });
      // Refused or not confirmed: stop showing a value Home Assistant does not have.
      setTimeout(() => {
        if (!(zoneId in this._timers) && this._pending[zoneId] === v) {
          delete this._pending[zoneId];
          this._render();
        }
      }, 3000);
    }, SEND_DELAY_MS);
    this._render();
  }

  async _setAway(choiceId) {
    const { hub } = this._found;
    const choice = awayChoices().find((c) => c.id === choiceId);
    if (!choice) return;
    this._ui.choices = false;
    if (choice.date) {
      await this._call("datetime", "set_value", {
        entity_id: hub.away_until,
        datetime: localStamp(choice.date),
      });
    } else if (this._model.away) {
      // A return date can only be cleared by leaving Away: go back and forth.
      await this._call("select", "select_option", { entity_id: hub.mode, option: "normal" });
    }
    await this._call("select", "select_option", { entity_id: hub.mode, option: "away" });
    this._render();
  }

  _onClick(ev) {
    const el = ev.composedPath().find((n) => n.dataset?.action);
    if (!el || el.disabled || !this._found) return;
    const { action, zone } = el.dataset;
    const row = zone && this._model.rows.find((r) => r.id === zone);
    switch (action) {
      case "mode": {
        const option = el.dataset.mode;
        // Leaving: switch now, then offer the return time right away.
        this._ui.choices = option === "away" && !this._model.away;
        if ((option === "away") !== this._model.away) {
          this._call("select", "select_option", { entity_id: this._found.hub.mode, option });
        }
        this._render();
        break;
      }
      case "toggle-choices":
        this._ui.choices = !this._ui.choices;
        this._render();
        break;
      case "away-until":
        this._setAway(el.dataset.choice);
        break;
      case "down":
      case "up":
        if (row && row.comfort !== null) {
          this._setComfort(zone, row.comfort + (action === "up" ? STEP : -STEP));
        }
        break;
      case "all-down":
      case "all-up":
        for (const r of this._model.rows) {
          if (r.managed && r.comfort !== null) {
            this._setComfort(r.id, r.comfort + (action === "all-up" ? STEP : -STEP));
          }
        }
        break;
      case "managed":
        this._call("switch", row?.managed ? "turn_off" : "turn_on", {
          entity_id: this._zone(zone).keys.managed,
        });
        break;
    }
  }
}

if (!customElements.get(CARD)) {
  customElements.define(CARD, RadiatorOrchestratorCard);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: CARD,
    name: "Radiator Orchestrator",
    description: "Le chauffage de la maison : mode, consignes par pièce, budget.",
    preview: false,
  });
}
