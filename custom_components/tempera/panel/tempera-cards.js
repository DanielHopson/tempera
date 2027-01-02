/* Tempera dashboard cards: plain ES module, no build step.
 * - tempera-overview-card : every room at a glance, view only
 * - tempera-control-card  : the same, and a room opens to change what you are allowed to change
 * What may be changed, and within which limits, is enforced by the backend; this file only draws.
 */

import { GROUP_BY, headed, HOUSE_ACTIONS, houseControl, houseMessage, keepState, typeColour, typeLabel } from "./tempera-lib.js?v=0.19.0";

export const esc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const typeName = (n) => n.charAt(0).toUpperCase() + n.slice(1);
const DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"];
const DAY_LABEL = { mon: "Monday", tue: "Tuesday", wed: "Wednesday", thu: "Thursday", fri: "Friday", sat: "Saturday", sun: "Sunday", bank_holiday: "Bank holiday" };
const PARTS = [["boost", "Boost"], ["temporary", "Temperature for a while"], ["levels", "Type temperatures"], ["times", "Times"]];
export const cap = (s) => (s ? s[0].toUpperCase() + s.slice(1) : "");
export const advanceLabel = (r) => (r.advanced ? "Cancel advance"
  : r.advance_to ? `Advance to ${r.advance_to.name ? cap(r.advance_to.name) : `${Math.round(r.advance_to.temp * 10) / 10}°`}` : null);
export const activeType = (r) => (r.override_until ? r.override_mode : r.boost_until ? null : r.type);
export const headings = (h) => `${h.floor ? `<h3 class="floor">${esc(h.floor)}</h3>` : ""}${h.group ? `<h4 class="group">${esc(h.group)}</h4>` : ""}`;
export const deg = (v) => (v == null ? "–" : `${Number(v).toFixed(1)}°`);
export const hhmm = (m) => `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
export const clock = (iso) => (iso ? new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : "");

const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
/** The next change of temperature in the times, naming the day when it is not today. */
export function nextChange(step) {
  if (!step) return "no change in the next week";
  const day = step.days === 0 ? "" : step.days === 1 ? "tomorrow " : `${WEEKDAYS[step.weekday]} `;
  return `${day}${deg(step.temp)} at ${hhmm(step.minute)}`;
}

function bar(plan, nowMin) {
  if (!plan?.length) return "";
  const temps = plan.map((p) => p[1]);
  const lo = Math.min(...temps), hi = Math.max(...temps);
  const parts = plan.map(([start, t], i) => {
    const end = i + 1 < plan.length ? plan[i + 1][0] : 1440;
    const level = hi === lo ? 0 : (t - lo) / (hi - lo);
    return `<i style="left:${start / 14.4}%;width:${(end - start) / 14.4}%;height:${25 + 75 * level}%;opacity:${0.3 + 0.7 * level}" title="${hhmm(start)} ${deg(t)}"></i>`;
  }).join("");
  return `<div class="bar">${parts}<b style="left:${nowMin / 14.4}%"></b></div>`;
}

export const STYLE = `
  ha-card { padding:14px; }
  * { box-sizing:border-box; }
  h2 { margin:0 0 6px; font-size:20px; font-weight:400; }
  .house { display:flex; flex-wrap:wrap; gap:4px 16px; font-size:13px; color:var(--secondary-text-color); margin-bottom:8px; }
  .house b { color:var(--primary-text-color); font-weight:500; }
  .room { border-top:1px solid var(--divider-color); padding:10px 0; }
  .head { display:grid; grid-template-columns:1fr auto; gap:2px 10px; align-items:center; width:100%; background:none; border:0; padding:0; color:inherit; font:inherit; text-align:left; }
  button.head { cursor:pointer; }
  .name { font-weight:500; }
  .temp { font-size:22px; font-weight:300; text-align:right; }
  .temp small { font-size:13px; color:var(--secondary-text-color); margin-left:6px; }
  .sub { grid-column:1 / -1; font-size:12px; color:var(--secondary-text-color); }
  .flame { color:#e64a19; font-weight:600; }
  .chip { display:inline-block; margin-left:6px; padding:1px 8px; border-radius:10px; font-size:11px; color:#fff; background:#757575; text-transform:capitalize; }
  .bar { position:relative; height:18px; margin-top:6px; background:var(--divider-color); border-radius:4px; overflow:hidden; }
  .bar i { position:absolute; bottom:0; background:#e64a19; }
  .bar b { position:absolute; top:0; bottom:0; width:2px; background:var(--primary-text-color); }
  .body { padding-top:10px; }
  .part { margin-bottom:12px; }
  .part > div:first-child { font-size:12px; color:var(--secondary-text-color); margin-bottom:4px; }
  .line { display:flex; flex-wrap:wrap; gap:6px; align-items:center; margin-bottom:6px; }
  input, select { font:inherit; padding:6px; border-radius:6px; border:1px solid var(--divider-color); background:var(--card-background-color,#fff); color:var(--primary-text-color); }
  input[type=number] { width:80px; } input[type=time] { width:104px; } input.target { width:84px; }
  button.btn { font:inherit; border:0; border-radius:8px; padding:7px 12px; cursor:pointer; background:var(--primary-color); color:var(--text-primary-color,#fff); }
  button.btn.secondary { background:transparent; color:var(--primary-color); border:1px solid var(--primary-color); }
  .step { font-size:20px; min-width:40px; }
  .err { color:var(--error-color,#b71c1c); font-size:13px; margin-bottom:8px; } .sub.err { font-size:12px; margin:0; }
  .ok { color:var(--success-color,#2e7d32); font-size:13px; margin-bottom:8px; }
  .muted { color:var(--secondary-text-color); font-size:12px; }
  .floor { grid-column:1 / -1; margin:14px 0 4px; font-size:13px; font-weight:600; letter-spacing:.06em; text-transform:uppercase; color:var(--secondary-text-color); }
  .group { margin:8px 0 2px; font-size:13px; font-weight:500; color:var(--primary-color); }
`;

export class TemperaOverviewCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this.config = {};
    this.open = new Set();
    this.drafts = {};
    this.editable = false;
    this.shadowRoot.addEventListener("click", (e) => this._click(e));
    this.shadowRoot.addEventListener("input", (e) => this._input(e));
    this.shadowRoot.addEventListener("change", (e) => this._input(e));
  }

  static getStubConfig() { return {}; }
  static getConfigElement() { return document.createElement("tempera-card-editor"); }
  setConfig(config) {
    if (config.rooms && !Array.isArray(config.rooms)) throw new Error("'rooms' must be a list of room ids");
    this.config = config;
    this._render();
  }
  getCardSize() { return 2 + (this.state?.rooms.length || 4); }
  getGridOptions() { return { columns: 12, min_columns: 6 }; }

  set hass(h) {
    const first = !this._hass;
    this._hass = h;
    if (first) this._load();
  }
  connectedCallback() {
    clearInterval(this._timer);
    this._timer = setInterval(() => this._load(), 10000);
    this._load();
  }
  disconnectedCallback() { clearInterval(this._timer); }

  async _load() {
    if (!this._hass) return;
    let changed;
    try {
      const state = await this._hass.callWS({ type: "tempera/state" });
      changed = this._loadError || JSON.stringify(state) !== JSON.stringify(this.state);
      this.state = state;
      this._loadError = null;
    } catch (e) {
      changed = true;
      this._loadError = e.message || String(e);
    }
    // Never redraw under someone's fingers.
    const typing = ["INPUT", "SELECT"].includes(this.shadowRoot.activeElement?.tagName);
    if (changed && !typing) this._render();
  }

  _now() { const d = new Date(); return d.getHours() * 60 + d.getMinutes(); }

  /** Write the card. "Large" is for displays read from across a room. */
  _paint(html) {
    keepState(this.shadowRoot, () => {
      this.shadowRoot.innerHTML = `<style>${this._style()}${this.config.size === "large" ? "ha-card{zoom:1.35}" : ""}</style>${html}`;
    });
  }
  _style() { return STYLE; }

  _rooms() {
    const all = this.state?.rooms || [];
    if (!this.config.rooms?.length) return all;
    return all.filter((r) => this.config.rooms.includes(r.id)); // always in Tempera's order
  }

  _headed(rooms) { return headed(rooms, this.state.groups, this.config.group_by || "both"); }

  _parts(r) {
    if (!this.editable) return [];
    const chosen = this.config.controls || PARTS.map((p) => p[0]);
    return (r.can || []).filter((c) => chosen.includes(c));
  }

  _draft(r) {
    const day = DAYS[(new Date().getDay() + 6) % 7];
    return (this.drafts[r.id] ||= { temp: r.override_temp ?? r.setpoint ?? r.comfort, minutes: 60, day, levels: {}, rows: null });
  }

  _rows(r) {
    const d = this._draft(r);
    return d.rows ?? (r.ranges?.[d.day] || []);
  }

  _input(e) {
    const el = e.target;
    const { field, room, idx, col } = el.dataset;
    if (!field) return;
    const r = this.state.rooms.find((x) => x.id === room);
    const d = this._draft(r);
    if (field === "row") {
      d.rows ||= JSON.parse(JSON.stringify(this._rows(r)));
      d.rows[Number(idx)][Number(col)] = el.value;
      if (el.value === "__temp") d.rows[Number(idx)][Number(col)] = 18;
      if (e.type === "change" && el.tagName === "SELECT") this._render();
    } else if (field === "day") {
      d.day = el.value;
      d.rows = null;
      if (e.type === "change") this._render();
    } else if (field === "level") d.levels[el.dataset.type] = el.value;
    else d[field] = Number(el.value);
  }

  async _send(room, msg, done) {
    try {
      this.state = await this._hass.callWS({ ...msg, room_id: room });
      this.note = { room, ok: true, text: done };
      return true;
    } catch (e) {
      this.note = { room, ok: false, text: e.message || String(e) };
      return false;
    }
  }

  async _click(e) {
    const b = e.target.closest("[data-action]");
    if (!b) return;
    const { action, room, idx, to } = b.dataset;
    const r = this.state?.rooms.find((x) => x.id === room);
    if (!r) return;
    const d = this._draft(r);
    switch (action) {
      case "toggle":
        if (this.open.has(room)) this.open.delete(room);
        else { this.open.add(room); d.temp = r.override_temp ?? r.setpoint ?? r.comfort; }
        this.note = null;
        break;
      case "down": case "up": {
        const next = Number(d.temp) + (action === "up" ? 0.5 : -0.5);
        d.temp = Math.min(r.max_temp ?? 30, Math.max(r.min_temp ?? 4, next));
        break;
      }
      case "set": await this._send(room, { type: "tempera/set_temperature", temperature: Number(d.temp), minutes: d.minutes }, "Set."); break;
      case "resume": await this._send(room, { type: "tempera/set_temperature", temperature: null }, "Back to the schedule."); break;
      case "type": await this._send(room, { type: "tempera/set_temperature", temperature: null, mode: b.dataset.mode, minutes: d.minutes }, "Set."); break;
      case "advance": await this._send(room, { type: "tempera/advance" }, r.advanced ? "Back to the schedule." : "Advanced."); break;
      case "boost": case "unboost": await this._send(room, { type: "tempera/boost", cancel: action === "unboost" }, action === "boost" ? "Boosting." : "Boost cancelled."); break;
      case "savelevels": {
        const levels = {};
        for (const [k, v] of Object.entries(d.levels)) if (v !== "") levels[k] = Number(v);
        if (!Object.keys(levels).length) return;
        if (await this._send(room, { type: "tempera/edit_room", levels }, "Temperatures saved.")) d.levels = {};
        break;
      }
      case "addrow": d.rows = [...JSON.parse(JSON.stringify(this._rows(r))), ["07:00", "08:00", "comfort"]]; break;
      case "delrow": d.rows = this._rows(r).filter((_x, i) => i !== Number(idx)); break;
      case "savetimes": {
        const rows = this._rows(r).map(([a, z, t]) => [a, z, String(t).trim() === "" ? "comfort" : isNaN(Number(t)) ? String(t).trim() : Number(t)]);
        const days = { one: [d.day], week: DAYS.slice(0, 5), weekend: ["sat", "sun"], all: DAYS }[to];
        const ranges = Object.fromEntries(days.map((day) => [day, rows]));
        if (await this._send(room, { type: "tempera/edit_room", ranges }, "Times saved.")) d.rows = null;
        break;
      }
      default: return;
    }
    this._render();
  }

  _house() {
    const h = this.state.hub;
    const t = h.today;
    return `<div class="house">
      <span>House <b>${esc(h.context)}</b></span>
      <span>Boiler <b>${h.boiler_would_fire ? (h.mode === "active" ? "on" : "would fire") : h.mode === "active" ? "off" : "would be off"}</b>${h.mode === "active" || h.actual_boiler_on == null ? "" : ` (actually ${h.actual_boiler_on ? "on" : "off"})`}</span>
      ${t ? `<span>Today <b>${Math.round(t.boiler_run_minutes)} min</b></span>` : ""}
      ${h.mode === "active" ? "" : `<span><b>Observe only</b></span>`}
    </div>`;
  }

  _room(r) {
    const now = this._now();
    const parts = this._parts(r);
    const opens = this.editable && parts.length > 0;
    const open = opens && this.open.has(r.id);
    const until = r.override_until ? `Set to ${deg(r.override_temp)} until ${clock(r.override_until)}` : r.boost_until ? `Boost until ${clock(r.boost_until)}` : `Next: ${nextChange(r.next_step)}`;
    const tag = opens ? "button" : "div";
    return `<div class="room">
      <${tag} class="head" data-action="toggle" data-room="${esc(r.id)}" ${opens ? `aria-expanded="${open}"` : ""}>
        <span class="name">${esc(r.name)}<span class="chip" style="background:${typeColour(r.mode === "setpoint" ? r.level || "setpoint" : r.mode)}">${esc(r.mode === "setpoint" ? r.level || "set" : typeLabel(r.mode) || "–")}</span></span>
        <span class="temp">${deg(r.current)}<small>→ ${deg(r.setpoint)}</small></span>
        <span class="sub">${r.demand ? `<span class="flame">Heating</span> · ` : ""}${esc(until)}</span>
        ${r.source ? `<span class="sub">Temperature ${esc(r.source)}</span>` : ""}
        ${r.safety ? `<span class="sub err">⚠ ${esc(r.safety)}</span>` : ""}
      </${tag}>
      ${this.config.show_timeline === false ? "" : bar(r.plan, now)}
      ${open ? this._controls(r, parts) : ""}
    </div>`;
  }

  _controls(r, parts) {
    const d = this._draft(r);
    const id = `data-room="${esc(r.id)}"`;
    const lo = r.min_temp ?? 4, hi = r.max_temp ?? 30;
    let out = "";
    if (this.note?.room === r.id) out += `<div class="${this.note.ok ? "ok" : "err"}">${esc(this.note.text)}</div>`;
    if (r.min_temp != null || r.max_temp != null) out += `<div class="muted">Allowed here: ${lo}° to ${hi}°</div>`;
    if (parts.includes("temporary")) {
      out += `<div class="part"><div class="line">${(r.types || []).map((t) => `<button class="btn ${activeType(r) === t.name ? "" : "secondary"}" data-action="type" data-mode="${esc(t.name)}" ${id}>${esc(cap(t.name))} ${deg(t.temp)}</button>`).join("")}
        ${advanceLabel(r) ? `<button class="btn secondary" data-action="advance" ${id}>${esc(advanceLabel(r))}</button>` : ""}</div></div>`;
      out += `<div class="part"><div>Temperature for a while</div><div class="line">
        <button class="btn secondary step" data-action="down" ${id} aria-label="Cooler">−</button><b>${deg(d.temp)}</b>
        <button class="btn secondary step" data-action="up" ${id} aria-label="Warmer">+</button>
        <select data-field="minutes" ${id}>${[30, 60, 120, 240, 480].map((m) => `<option value="${m}" ${m === d.minutes ? "selected" : ""}>${m < 60 ? `${m} min` : `${m / 60} h`}</option>`).join("")}</select>
        <button class="btn" data-action="set" ${id}>Set</button>
        ${r.override_until ? `<button class="btn secondary" data-action="resume" ${id}>Back to schedule</button>` : ""}</div></div>`;
    }
    if (parts.includes("boost")) {
      out += `<div class="part"><div class="line">${r.boost_until
        ? `<button class="btn secondary" data-action="unboost" ${id}>Cancel boost</button>`
        : `<button class="btn" data-action="boost" ${id}>Boost</button>`}</div></div>`;
    }
    if (parts.includes("levels")) {
      out += `<div class="part"><div>Temperatures when someone is home</div><div class="line">
        ${(r.types || []).map((t) => `<label>${esc(typeName(t.name))} <input type="number" step="0.5" min="${lo}" max="${hi}" data-field="level" data-type="${esc(t.name)}" ${id} value="${esc(d.levels[t.name] ?? t.temp)}"></label>`).join("")}
        <button class="btn" data-action="savelevels" ${id}>Save</button></div></div>`;
    }
    if (parts.includes("times")) {
      const days = r.own_bank_holiday ? [...DAYS, "bank_holiday"] : DAYS;
      const rows = this._rows(r);
      out += `<div class="part"><div>Times</div><div class="line">
        <select data-field="day" ${id}>${days.map((k) => `<option value="${k}" ${k === d.day ? "selected" : ""}>${DAY_LABEL[k]}</option>`).join("")}</select></div>
        ${rows.map((w, i) => `<div class="line">
          <input type="time" data-field="row" data-col="0" data-idx="${i}" ${id} value="${esc(w[0])}">
          <input type="time" data-field="row" data-col="1" data-idx="${i}" ${id} value="${esc(w[1])}">
          ${this._target(w[2], i, id)}
          <button class="btn secondary" data-action="delrow" data-idx="${i}" ${id} aria-label="Remove">×</button></div>`).join("") || `<div class="muted">Base temperature all day</div>`}
        <div class="line"><button class="btn secondary" data-action="addrow" ${id}>Add time</button></div>
        <div class="line">${[["one", "Save this day"], ["week", "Save to Mon–Fri"], ["weekend", "Save to weekend"], ["all", "Save to every day"]]
          .filter(([k]) => d.day !== "bank_holiday" || k === "one")
          .map(([k, t]) => `<button class="btn ${k === "one" ? "" : "secondary"}" data-action="savetimes" data-to="${k}" ${id}>${t}</button>`).join("")}</div></div>`;
    }
    return `<div class="body">${out}</div>`;
  }

  /** A mode to pick, or "set temperature" with a number box. */
  _target(value, i, id) {
    const custom = value !== "" && !isNaN(Number(value));
    const data = `data-field="row" data-col="2" data-idx="${i}" ${id}`;
    const select = `<select ${data}>${(this.state.modes || []).map((m) => `<option value="${esc(m)}" ${m === value ? "selected" : ""}>${esc(m)}</option>`).join("")}
      <option value="__temp" ${custom ? "selected" : ""}>Set temperature</option></select>`;
    return select + (custom ? `<input type="number" step="0.5" class="target" ${data} value="${esc(value)}">` : "");
  }

  _render() {
    const title = this.config.title ?? "Heating";
    let body = title ? `<h2>${esc(title)}</h2>` : "";
    if (this._loadError) body += `<div class="err">${esc(this._loadError)}</div>`;
    if (!this.state) body += `<div class="muted">Loading…</div>`;
    else {
      if (this.config.show_house !== false) body += this._house();
      const rooms = this._rooms();
      body += this._headed(rooms).map((h) => headings(h) + this._room(h.room)).join("") || `<div class="muted">No rooms set up yet.</div>`;
      if (this.editable && rooms.length && !rooms.some((r) => this._parts(r).length)) body += `<div class="muted">View only for your account.</div>`;
    }
    this._paint(`<ha-card>${body}</ha-card>`);
  }
}

class TemperaControlCard extends TemperaOverviewCard {
  constructor() { super(); this.editable = true; }
  static getConfigElement() {
    const el = document.createElement("tempera-card-editor");
    el.controls = true;
    return el;
  }
}

/** The card settings form: title, which rooms, and which parts to show. */
class TemperaCardEditor extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this.controls = false;
    this.config = {};
    this.shadowRoot.addEventListener("change", (e) => this._change(e));
  }
  setConfig(config) { this.config = config; this._render(); }
  set hass(h) {
    const first = !this._hass;
    this._hass = h;
    if (first) h.callWS({ type: "tempera/state" }).then((s) => { this.rooms = s.rooms; this._render(); }, () => {});
  }
  _change(e) {
    const { key, value } = e.target.dataset;
    const config = { ...this.config };
    if (key === "title") config.title = e.target.value;
    else if (key === "group_by" || key === "size") config[key] = e.target.value;
    else if (key === "show_house" || key === "show_timeline") config[key] = e.target.checked;
    else {
      const all = key === "rooms" ? (this.rooms || []).map((r) => r.id) : PARTS.map((p) => p[0]);
      const set = new Set(config[key]?.length || key === "controls" && config[key] ? config[key] : all);
      e.target.checked ? set.add(value) : set.delete(value);
      config[key] = all.filter((x) => set.has(x));
      if (config[key].length === all.length) delete config[key];
    }
    this.config = config;
    this.dispatchEvent(new CustomEvent("config-changed", { detail: { config }, bubbles: true, composed: true }));
    this._render();
  }
  _render() {
    const c = this.config;
    const check = (key, on, text, value = "") => `<label><input type="checkbox" data-key="${key}" data-value="${esc(value)}" ${on ? "checked" : ""}> ${esc(text)}</label>`;
    this.shadowRoot.innerHTML = `<style>label{display:block;margin:6px 0} h4{margin:12px 0 4px} input[type=text],select{width:100%;padding:6px}</style>
      <label>Title<input type="text" data-key="title" value="${esc(c.title ?? "Heating")}"></label>
      <label>Headings<select data-key="group_by">${GROUP_BY.map(([k, t]) => `<option value="${k}" ${(c.group_by || "both") === k ? "selected" : ""}>${t}</option>`).join("")}</select></label>
      <label>Size<select data-key="size">${[["normal", "Normal"], ["large", "Large, for reading across a room"]].map(([k, t]) => `<option value="${k}" ${(c.size || "normal") === k ? "selected" : ""}>${t}</option>`).join("")}</select></label>
      ${check("show_house", c.show_house !== false, "Show the house line")}
      ${check("show_timeline", c.show_timeline !== false, "Show today's timeline")}
      <h4>Rooms</h4>${(this.rooms || []).map((r) => check("rooms", !c.rooms?.length || c.rooms.includes(r.id), r.name, r.id)).join("")}
      ${this.controls ? `<h4>Controls on this card</h4>${PARTS.map(([k, t]) => check("controls", !c.controls || c.controls.includes(k), t, k)).join("")}` : ""}`;
  }
}

export const HOUSE_STYLE = `
  .top { display:flex; justify-content:space-between; align-items:baseline; gap:8px; }
  .boiler { font-weight:600; } .boiler.on { color:#e64a19; }
  .runs { position:relative; height:16px; margin-top:6px; background:var(--divider-color); border-radius:4px; overflow:hidden; }
  .runs i { position:absolute; top:0; bottom:0; min-width:2px; background:#e64a19; }
  .runs b { position:absolute; top:0; bottom:0; width:2px; background:var(--primary-text-color); }
  .hours { display:flex; justify-content:space-between; font-size:11px; color:var(--secondary-text-color); margin:2px 0 8px; }
  .rooms { display:grid; grid-template-columns:repeat(auto-fit,minmax(300px,1fr)); column-gap:20px; }
  .room .title { display:flex; justify-content:space-between; align-items:baseline; gap:8px; }
  .room .line { margin:8px 0 0; }
  button.btn { min-height:40px; }
  button.btn:disabled { opacity:.4; cursor:default; }
  .now { font-size:22px; font-weight:300; }
  .set { min-width:48px; text-align:center; font-size:18px; }
`;
const SEND_AFTER = 900;

/** The whole house on one card, for a wall display or a pop-up: boiler, and every room with its buttons. */
export class TemperaHouseCard extends TemperaOverviewCard {
  constructor() {
    super();
    this.pending = {};
    this.sending = {};
  }
  static getConfigElement() { return document.createElement("tempera-card-editor"); }
  getCardSize() { return 4 + 2 * (this.state?.rooms.length || 4); }

  _style() { return STYLE + HOUSE_STYLE; }
  /** How long a tapped setting lasts: until the next change, or the card's "hold" in minutes. */
  _hold() {
    const minutes = Number(this.config.hold);
    return minutes > 0 ? { minutes } : { until_next: true };
  }

  _value(r) { return this.pending[r.id] ?? r.override_temp ?? r.setpoint ?? r.comfort; }

  async _send(msg) {
    try {
      this.state = await this._hass.callWS(msg);
      this.note = null;
    } catch (e) {
      this.note = { room: msg.room_id, text: e.message || String(e) };
    }
    this._render();
  }

  _click(e) {
    const b = e.target.closest("[data-action]");
    if (!b || b.disabled) return;
    const { action, room, by, mode } = b.dataset;
    if (HOUSE_ACTIONS.includes(action)) {
      const msg = houseMessage(b, this.shadowRoot);
      if (msg) this._send(msg);
      return;
    }
    const r = this.state?.rooms.find((x) => x.id === room);
    if (!r) return;
    clearTimeout(this.sending[room]);
    const base = { room_id: room };
    if (action === "nudge") {
      // taps add up and are sent once the tapping stops
      this.pending[room] = Math.min(r.max_temp ?? 30, Math.max(r.min_temp ?? 4, Number(this._value(r)) + Number(by)));
      this.sending[room] = setTimeout(async () => {
        const temperature = this.pending[room];
        await this._send({ ...base, type: "tempera/set_temperature", temperature, ...this._hold() });
        if (this.pending[room] === temperature) delete this.pending[room];
        this._render();
      }, SEND_AFTER);
      this._render();
      return;
    }
    delete this.pending[room];
    if (action === "type") this._send({ ...base, type: "tempera/set_temperature", temperature: null, mode, ...this._hold() });
    else if (action === "advance") this._send({ ...base, type: "tempera/advance" });
    else if (action === "resume") {
      if (r.boost_until) this._send({ ...base, type: "tempera/boost", cancel: true }).then(() => this._send({ ...base, type: "tempera/set_temperature", temperature: null }));
      else this._send({ ...base, type: "tempera/set_temperature", temperature: null });
    }
  }

  _boiler() {
    const h = this.state.hub;
    const runs = h.boiler_runs || [];
    const total = runs.reduce((sum, [a, z]) => sum + z - a, 0);
    const known = h.actual_boiler_on != null;
    const firing = known ? h.actual_boiler_on : h.boiler_would_fire;
    const label = known ? (firing ? "Boiler firing" : "Boiler off") : firing ? "Boiler would be firing" : "Boiler would be off";
    return `<div class="top"><span class="boiler ${firing ? "on" : ""}">${label}</span>${known ? `<span class="muted">${total} min on today</span>` : ""}</div>
      ${known ? `<div class="runs" role="img" aria-label="Boiler on for ${total} minutes today">${runs.map(([a, z]) => `<i style="left:${a / 14.4}%;width:${(z - a) / 14.4}%"></i>`).join("")}<b style="left:${this._now() / 14.4}%"></b></div>
      <div class="hours"><span>00</span><span>06</span><span>12</span><span>18</span><span>24</span></div>` : ""}`;
  }

  _houseRoom(r) {
    const id = `data-room="${esc(r.id)}"`;
    const can = (r.can || []).includes("temporary");
    const until = r.off ? "Turned off" : r.boost_until ? `Boost until ${clock(r.boost_until)}`
      : r.override_until ? `${r.advanced ? "Advanced" : "Set"} to ${deg(r.override_temp)} until ${clock(r.override_until)}`
      : `Next: ${nextChange(r.next_step)}`;
    const value = this._value(r);
    const buttons = !can ? "" : `<div class="line">
        <button class="btn secondary step" data-action="nudge" data-by="-0.5" ${id} aria-label="Cooler" ${value <= (r.min_temp ?? 4) ? "disabled" : ""}>−</button>
        <b class="set">${deg(value)}</b>
        <button class="btn secondary step" data-action="nudge" data-by="0.5" ${id} aria-label="Warmer" ${value >= (r.max_temp ?? 30) ? "disabled" : ""}>+</button>
        ${(r.types || []).map((t) => `<button class="btn ${activeType(r) === t.name ? "" : "secondary"}" data-action="type" data-mode="${esc(t.name)}" ${id} aria-pressed="${activeType(r) === t.name}">${esc(cap(t.name))}</button>`).join("")}
      </div><div class="line">
        ${advanceLabel(r) ? `<button class="btn secondary" data-action="advance" ${id}>${esc(advanceLabel(r))}</button>` : ""}
        <button class="btn secondary" data-action="resume" ${id} ${r.override_until || r.boost_until || r.off ? "" : "disabled"}>${r.off ? "Turn on" : "Return to schedule"}</button>
      </div>`;
    return `<div class="room">
      <div class="title"><span class="name">${esc(r.name)}</span><span class="now">${deg(r.current)}</span></div>
      <div class="muted">${r.demand ? `<span class="flame">Heating</span> · ` : ""}${esc(until)}</div>
      ${r.safety ? `<div class="sub err">⚠ ${esc(r.safety)}</div>` : ""}
      ${this.note?.room === r.id ? `<div class="err">${esc(this.note.text)}</div>` : ""}
      ${buttons}
    </div>`;
  }

  _render() {
    let body;
    if (this._loadError) body = `<div class="err">${esc(this._loadError)}</div>`;
    else if (!this.state) body = `<div class="muted">Loading…</div>`;
    else {
      const rooms = this._rooms();
      body = `${this.config.show_house === false ? "" : this._boiler() + houseControl(this.state.hub)}
        ${this.state.hub.mode === "active" ? "" : `<div class="muted">Watching only: these buttons do not change the heating yet.</div>`}
        ${rooms.some((r) => (r.can || []).includes("temporary")) || this.state.hub.card_lock ? "" : `<div class="muted">This login cannot change temperatures.</div>`}
        <div class="rooms">${this._headed(rooms).map((h) => headings(h) + this._houseRoom(h.room)).join("")}</div>`;
    }
    const title = this.config.title ?? "Heating";
    this._paint(`<ha-card>${title ? `<h2>${esc(title)}</h2>` : ""}${body}</ha-card>`);
  }
}

/** One room's detail in a window over the dashboard, so that a wall display never leaves its own page. */
export function openRoom(hass, roomId) {
  const dialog = document.createElement("dialog");
  dialog.setAttribute("aria-label", "Room detail");
  dialog.style.cssText = "box-sizing:border-box;width:min(440px,94vw);max-height:92vh;overflow:auto;padding:8px;border:0;border-radius:16px;"
    + "background:var(--card-background-color,#fff);color:var(--primary-text-color,#111);box-shadow:0 8px 32px rgba(0,0,0,.4)";
  const close = document.createElement("button");
  close.type = "button";
  close.textContent = "\u2715 Close";
  close.style.cssText = "display:block;margin-left:auto;min-height:44px;padding:0 16px;font:inherit;cursor:pointer;"
    + "border:1px solid var(--divider-color,#ccc);border-radius:10px;background:none;color:inherit";
  const room = document.createElement("tempera-room-card");
  room.setConfig({ room: roomId, graph: true, dial: false });
  room.hass = hass;
  const shut = () => dialog.close();
  close.addEventListener("click", shut);
  // a tap on the dimmed page around the window closes it
  dialog.addEventListener("click", (e) => { if (e.target === dialog) shut(); });
  // taps in here must not reach a pop-up underneath, which would take them as taps outside it
  for (const type of ["click", "pointerdown", "mousedown", "touchstart"]) dialog.addEventListener(type, (e) => e.stopPropagation());
  window.addEventListener("popstate", shut);
  dialog.addEventListener("close", () => { window.removeEventListener("popstate", shut); dialog.remove(); });
  dialog.append(close, room);
  document.body.append(dialog);
  dialog.showModal();
}

export const define = (name, cls) => customElements.get(name) || customElements.define(name, cls);
define("tempera-card-editor", TemperaCardEditor);
define("tempera-overview-card", TemperaOverviewCard);
define("tempera-control-card", TemperaControlCard);
define("tempera-house-card", TemperaHouseCard);
window.customCards = window.customCards || [];
for (const [type, name, description] of [
  ["tempera-overview-card", "Tempera overview", "Every room at a glance, view only"],
  ["tempera-control-card", "Tempera controls", "Change the temperatures and times you are allowed to"],
  ["tempera-house-card", "Tempera house", "Boiler and every room with its buttons, for a wall display or pop-up"],
]) if (!window.customCards.some((c) => c.type === type)) window.customCards.push({ type, name, description });
