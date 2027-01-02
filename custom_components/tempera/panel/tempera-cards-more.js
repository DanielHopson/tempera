/* Tempera dashboard cards for single rooms and single jobs. Plain ES module, no build step.
 * - tempera-room-card     : one room, for a display in that room
 * - tempera-tile-card     : a small tile per room, for phones
 * - tempera-graph-card    : one room's day, past and predicted
 * - tempera-schedule-card : one room's week, with draggable times
 * - tempera-boiler-card   : the boiler today and, for Tempera admins, day by day
 * What may be changed is enforced by the backend; this file only draws.
 */
import {
  TemperaHouseCard, STYLE, HOUSE_STYLE, activeType, advanceLabel, cap, clock, deg, define, esc, headings, hhmm,
  nextChange, openRoom } from "./tempera-cards.js?v=0.19.0";
import { GROUP_BY, addRange, dayGraph, moveRange, niceDay, toList, toRows, typeColour } from "./tempera-lib.js?v=0.19.0";

const WEEKDAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"];
const DAY_NAME = { mon: "Monday", tue: "Tuesday", wed: "Wednesday", thu: "Thursday", fri: "Friday", sat: "Saturday", sun: "Sunday", bank_holiday: "Bank holiday" };
const HOLDS = [["next", "Until the next change"], ["60", "1 hour"], ["180", "3 hours"], ["480", "8 hours"]];
const SIZES = [["normal", "Normal"], ["large", "Large, for reading across a room"]];
const observe = (state) => (state.hub.mode === "active" ? "" : `<div class="muted">Watching only: changes here do not alter the heating yet.</div>`);
const weekdayKey = (iso) => WEEKDAYS[(new Date(`${iso}T12:00:00Z`).getUTCDay() + 6) % 7];
const isNumber = (v) => String(v).trim() !== "" && !isNaN(Number(v));

const MORE_STYLE = `
  :host { --tp-plan:#d9480f; --tp-room:var(--primary-color,#0b57d0); --tp-out:#8a9099; --tp-keep:#ab47bc; }
  input[type=time] { width:132px; }
  .center { text-align:center; } .center .line { justify-content:center; }
  .dial { display:block; width:100%; max-width:240px; margin:0 auto; }
  .dial path { fill:none; stroke-width:10; stroke-linecap:round; }
  .dial text { text-anchor:middle; fill:var(--primary-text-color); }
  .dial .small { font-size:13px; fill:var(--secondary-text-color); }
  .stepper { display:flex; justify-content:center; align-items:center; gap:18px; margin:6px 0; }
  button.round { width:56px; height:56px; border-radius:28px; font-size:28px; border:1px solid var(--divider-color); background:var(--card-background-color,#fff); color:var(--primary-text-color); cursor:pointer; }
  button.round.small { width:40px; height:40px; border-radius:20px; font-size:20px; }
  button.round:disabled { opacity:.4; cursor:default; }
  .huge { font-size:52px; font-weight:300; }
  .tiles { display:grid; grid-template-columns:repeat(var(--cols,1),minmax(0,1fr)); gap:8px; }
  .tiles .floor, .tiles .group { grid-column:1 / -1; }
  .tile { border:1px solid var(--divider-color); border-radius:10px; padding:8px 10px; min-width:0; }
  .tile.heating { border-color:#e64a19; }
  .tile .title { display:flex; justify-content:space-between; gap:6px; align-items:baseline; }
  button.open { background:none; border:0; padding:0; font:inherit; font-weight:500; color:inherit; cursor:pointer; text-align:left; }
  .tile .line { margin:6px 0 0; }
  svg.graph { display:block; }
  svg.graph text { font-size:11px; fill:var(--secondary-text-color); }
  svg.graph .grid { stroke:var(--divider-color); fill:none; }
  svg.graph .heat { fill:var(--tp-plan); opacity:.22; }
  svg.graph .keepwarm { fill:var(--tp-keep); opacity:.38; }
  svg.graph .now { stroke:var(--primary-text-color); }
  .nav { display:flex; justify-content:space-between; align-items:center; gap:8px; }
  .legend { display:flex; flex-wrap:wrap; gap:4px 14px; font-size:12px; color:var(--secondary-text-color); }
  .legend i { display:inline-block; width:14px; height:3px; vertical-align:middle; margin-right:4px; }
  .week { display:grid; grid-template-columns:92px 1fr; gap:4px 8px; align-items:center; }
  button.day { font:inherit; font-size:13px; text-align:left; background:none; border:1px solid transparent; border-radius:6px; padding:5px 6px; color:inherit; cursor:pointer; }
  button.day.on { border-color:var(--primary-color); color:var(--primary-color); font-weight:600; }
  .plot { position:relative; height:52px; margin-top:8px; border-radius:8px; background:var(--divider-color); touch-action:none; user-select:none; }
  .block { position:absolute; top:4px; bottom:4px; border-radius:6px; color:#fff; font-size:12px; overflow:hidden; white-space:nowrap; cursor:grab; touch-action:none; display:flex; align-items:center; justify-content:center; }
  .block.sel { outline:2px solid var(--primary-text-color); }
  .block u { position:absolute; top:0; bottom:0; width:14px; background:rgba(255,255,255,.45); cursor:ew-resize; }
  .block u.a { left:0; } .block u.z { right:0; }
  .hours { display:flex; justify-content:space-between; font-size:11px; color:var(--secondary-text-color); margin:2px 0 8px; }
  .stats { display:grid; grid-template-columns:repeat(auto-fit,minmax(110px,1fr)); gap:8px; margin:8px 0; }
  .stat { border:1px solid var(--divider-color); border-radius:10px; padding:8px; }
  .stat b { display:block; font-size:24px; font-weight:300; }
  table { width:100%; border-collapse:collapse; font-size:13px; }
  th,td { text-align:right; padding:4px; border-bottom:1px solid var(--divider-color); }
  th:first-child,td:first-child { text-align:left; }
  th { color:var(--secondary-text-color); font-weight:500; }
  .scroll { overflow-x:auto; }
`;

/** A card setting form built from a list of fields. */
class TemperaFieldEditor extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this.config = {};
    this.fields = [];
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
    const f = this.fields.find((x) => x.key === key);
    const config = { ...this.config };
    if (f.type === "check") config[key] = e.target.checked;
    else if (f.type === "rooms") {
      const all = (this.rooms || []).map((r) => r.id);
      const set = new Set(config[key]?.length ? config[key] : all);
      e.target.checked ? set.add(value) : set.delete(value);
      config[key] = all.filter((x) => set.has(x));
      if (config[key].length === all.length) delete config[key];
    } else config[key] = f.type === "number" ? Number(e.target.value) : e.target.value;
    this.config = config;
    this.dispatchEvent(new CustomEvent("config-changed", { detail: { config }, bubbles: true, composed: true }));
    this._render();
  }
  _field(f) {
    const value = this.config[f.key] ?? f.value;
    const options = f.type === "room" ? (this.rooms || []).map((r) => [r.id, r.name]) : f.options;
    if (f.type === "check") return `<label><input type="checkbox" data-key="${f.key}" ${value ? "checked" : ""}> ${esc(f.label)}</label>`;
    if (f.type === "rooms") {
      return `<h4>${esc(f.label)}</h4>${(this.rooms || []).map((r) => `<label><input type="checkbox" data-key="${f.key}" data-value="${esc(r.id)}" ${!this.config.rooms?.length || this.config.rooms.includes(r.id) ? "checked" : ""}> ${esc(r.name)}</label>`).join("")}`;
    }
    if (f.type === "text" || f.type === "number") return `<label>${esc(f.label)}<input type="${f.type}" data-key="${f.key}" value="${esc(value ?? "")}"></label>`;
    return `<label>${esc(f.label)}<select data-key="${f.key}">${(options || []).map(([k, t]) => `<option value="${esc(k)}" ${String(value) === String(k) ? "selected" : ""}>${esc(t)}</option>`).join("")}</select></label>`;
  }
  _render() {
    this.shadowRoot.innerHTML = `<style>label{display:block;margin:6px 0} h4{margin:12px 0 4px} input[type=text],input[type=number],select{display:block;width:100%;padding:6px}</style>
      ${this.fields.map((f) => this._field(f)).join("")}`;
  }
}

const editorFor = (fields) => () => {
  const el = document.createElement("tempera-field-editor");
  el.fields = fields;
  return el;
};

/** Shared by the cards here: style, and which single room a card is for. */
class TemperaCard extends TemperaHouseCard {
  _style() { return STYLE + HOUSE_STYLE + MORE_STYLE; }
  _one() {
    const rooms = this.state?.rooms || [];
    return this.config.room ? rooms.find((r) => r.id === this.config.room) : rooms[0];
  }
  _frame(draw) {
    let body;
    if (this._loadError) body = `<div class="err">${esc(this._loadError)}</div>`;
    else if (!this.state) body = `<div class="muted">Loading…</div>`;
    else body = draw();
    this._paint(`<ha-card>${body}</ha-card>`);
  }
  _missing() { return `<div class="muted">That room is not set up. Edit the card and pick a room.</div>`; }
  _on(key, fallback = true) { return this.config[key] ?? fallback; }

  async _click(e) {
    const b = e.target.closest("[data-action]");
    if (!b || b.disabled) return undefined;
    const { action, room } = b.dataset;
    if (action === "boost" || action === "unboost") return this._send({ type: "tempera/boost", room_id: room, cancel: action === "unboost" });
    if (action === "open") return openRoom(this._hass, room);
    return super._click(e);
  }

  _stepper(r, size = "") {
    const value = this._value(r);
    const button = (by, label, sign, off) => `<button class="round ${size}" data-action="nudge" data-by="${by}" data-room="${esc(r.id)}" aria-label="${label}" ${off ? "disabled" : ""}>${sign}</button>`;
    return `<div class="stepper">${button(-0.5, "Cooler", "−", value <= (r.min_temp ?? 4))}<b class="${size ? "set" : "huge"}">${deg(value)}</b>${button(0.5, "Warmer", "+", value >= (r.max_temp ?? 30))}</div>`;
  }

  _status(r) {
    if (r.boost_until) return `Boost until ${clock(r.boost_until)}`;
    if (r.override_until) return `${r.advanced ? "Advanced" : "Set"} to ${deg(r.override_temp)} until ${clock(r.override_until)}`;
    return `Next: ${nextChange(r.next_step)}`;
  }
}

// ------------------------------------------------------------------ one room

const ROOM_FIELDS = [
  { key: "room", label: "Room", type: "room" },
  { key: "size", label: "Size", type: "select", options: SIZES, value: "normal" },
  { key: "dial", label: "Show a dial", type: "check", value: true },
  { key: "buttons", label: "Show − and +", type: "check", value: true },
  { key: "types", label: "Show temperature types", type: "check", value: true },
  { key: "advance", label: "Show Advance", type: "check", value: true },
  { key: "boost", label: "Show Boost", type: "check", value: true },
  { key: "graph", label: "Show today's graph", type: "check", value: false },
  { key: "hold", label: "A change lasts", type: "select", options: HOLDS, value: "next" },
];

/** An arc from 5 to 30 degrees: how warm the room is, with a mark at the target. */
function dial(current, target, heating) {
  const at = (t, radius = 80) => {
    const a = (135 + (270 * (Math.max(5, Math.min(30, t)) - 5)) / 25) * (Math.PI / 180);
    return [100 + radius * Math.cos(a), 95 + radius * Math.sin(a)].map((v) => v.toFixed(1));
  };
  const arc = (to) => `M${at(5)} A80 80 0 ${(270 * (Math.max(5, Math.min(30, to)) - 5)) / 25 > 180 ? 1 : 0} 1 ${at(to)}`;
  return `<svg class="dial" viewBox="0 0 200 170" role="img" aria-label="Room ${deg(current)}, target ${deg(target)}">
    <path d="${arc(30)}" stroke="var(--divider-color)"/>
    ${current == null ? "" : `<path d="${arc(current)}" stroke="${heating ? "var(--tp-plan)" : "var(--tp-room)"}"/>`}
    ${target == null ? "" : `<path d="M${at(target, 70)} L${at(target, 90)}" stroke="var(--primary-text-color)" style="stroke-width:3"/>`}
    <text x="100" y="102" style="font-size:40px;font-weight:300">${deg(current)}</text>
    <text x="100" y="126" class="small">target ${deg(target)}</text></svg>`;
}

class TemperaRoomCard extends TemperaCard {
  static getConfigElement() { return editorFor(ROOM_FIELDS)(); }
  getCardSize() { return 6; }

  async _load() {
    await super._load();
    if (this.config.graph && this._one() && !(this._dayAt > Date.now() - 60000)) {
      this._dayAt = Date.now();
      try {
        this.day = (await this._hass.callWS({ type: "tempera/day", room_id: this._one().id }))[this._one().id];
        this._render();
      } catch (_e) { this.day = null; }
    }
  }

  _render() {
    this._frame(() => {
      const r = this._one();
      if (!r) return this._missing();
      const can = r.can || [], id = `data-room="${esc(r.id)}"`;
      const temporary = can.includes("temporary");
      const buttons = [];
      if (temporary && this._on("advance") && advanceLabel(r)) buttons.push(`<button class="btn secondary" data-action="advance" ${id}>${esc(advanceLabel(r))}</button>`);
      if (can.includes("boost") && this._on("boost")) buttons.push(r.boost_until
        ? `<button class="btn secondary" data-action="unboost" ${id}>Cancel boost</button>`
        : `<button class="btn secondary" data-action="boost" ${id}>Boost</button>`);
      if (temporary && (r.override_until || r.boost_until)) buttons.push(`<button class="btn secondary" data-action="resume" ${id}>Return to schedule</button>`);
      return `<div class="center">
        <h2>${esc(this.config.title ?? r.name)}</h2>
        ${this._on("dial") ? dial(r.current, this._value(r), r.demand) : `<div class="huge">${deg(r.current)}</div>`}
        <div class="muted">${r.demand ? `<span class="flame">Heating</span> · ` : ""}${esc(this._status(r))}</div>
        ${r.safety ? `<div class="sub err">⚠ ${esc(r.safety)}</div>` : ""}
        ${this.note?.room === r.id ? `<div class="err">${esc(this.note.text)}</div>` : ""}
        ${temporary && this._on("buttons") ? this._stepper(r) : ""}
        ${temporary && this._on("types") ? `<div class="line">${(r.types || []).map((t) => `<button class="btn ${activeType(r) === t.name ? "" : "secondary"}" data-action="type" data-mode="${esc(t.name)}" ${id} aria-pressed="${activeType(r) === t.name}">${esc(cap(t.name))} ${deg(t.temp)}</button>`).join("")}</div>` : ""}
        ${buttons.length ? `<div class="line">${buttons.join("")}</div>` : ""}
        ${this.config.graph ? dayGraph(this.day, { width: 340, height: 130, axes: true, label: `${r.name} today` }) : ""}
        ${observe(this.state)}
      </div>`;
    });
  }
}

// ------------------------------------------------------------------ tiles

const TILE_FIELDS = [
  { key: "title", label: "Title", type: "text", value: "" },
  { key: "columns", label: "Columns", type: "select", options: [[1, "1"], [2, "2"], [3, "3"], [4, "4"]], value: 2 },
  { key: "size", label: "Size", type: "select", options: SIZES, value: "normal" },
  { key: "group_by", label: "Headings", type: "select", options: GROUP_BY, value: "none" },
  { key: "buttons", label: "Show − and +", type: "check", value: false },
  { key: "tap_opens", label: "Tapping a name opens the room", type: "check", value: true },
  { key: "hold", label: "A change lasts", type: "select", options: HOLDS, value: "next" },
  { key: "rooms", label: "Rooms", type: "rooms" },
];

class TemperaTileCard extends TemperaCard {
  static getConfigElement() { return editorFor(TILE_FIELDS)(); }
  getCardSize() { return 1 + Math.ceil((this.state?.rooms.length || 4) / (this.config.columns || 2)); }

  _tile(r) {
    const name = this._on("tap_opens")
      ? `<button class="open" data-action="open" data-room="${esc(r.id)}">${esc(r.name)}</button>`
      : `<span class="name">${esc(r.name)}</span>`;
    return `<div class="tile ${r.demand ? "heating" : ""}">
      <div class="title">${name}<span class="now">${deg(r.current)}</span></div>
      <div class="muted">${r.demand ? `<span class="flame">Heating</span> to ` : "Target "}${deg(this._value(r))}</div>
      ${r.safety ? `<div class="sub err">⚠ ${esc(r.safety)}</div>` : ""}
      ${this.note?.room === r.id ? `<div class="err">${esc(this.note.text)}</div>` : ""}
      ${this.config.buttons && (r.can || []).includes("temporary") ? this._stepper(r, "small") : ""}
    </div>`;
  }

  _render() {
    this._frame(() => {
      const rooms = this._rooms();
      const list = headedRooms(this, rooms).map((h) => headings(h) + this._tile(h.room)).join("");
      return `${this.config.title ? `<h2>${esc(this.config.title)}</h2>` : ""}
        <div class="tiles" style="--cols:${Number(this.config.columns) || 2}">${list}</div>${observe(this.state)}`;
    });
  }
}
const headedRooms = (card, rooms) => (card.config.group_by ? card._headed(rooms) : rooms.map((room) => ({ room })));

// ------------------------------------------------------------------ graph

const GRAPH_FIELDS = [
  { key: "room", label: "Room", type: "room" },
  { key: "size", label: "Size", type: "select", options: SIZES, value: "normal" },
  { key: "height", label: "Graph height", type: "select", options: [[140, "Short"], [220, "Medium"], [320, "Tall"]], value: 220 },
  { key: "days", label: "Show the day arrows", type: "check", value: true },
  { key: "legend", label: "Show the key", type: "check", value: true },
];

class TemperaGraphCard extends TemperaCard {
  constructor() { super(); this.offset = 0; }
  static getConfigElement() { return editorFor(GRAPH_FIELDS)(); }
  getCardSize() { return 5; }

  async _load() {
    await super._load();
    const r = this._one();
    if (!r) return;
    const key = `${r.id}:${this.offset}`;
    if (key === this._key && this._dayAt > Date.now() - 60000) return;
    this._key = key;
    this._dayAt = Date.now();
    try {
      this.day = (await this._hass.callWS({ type: "tempera/day", room_id: r.id, offset: this.offset }))[r.id];
    } catch (e) {
      this.day = null;
      this.note = { room: r.id, text: e.message || String(e) };
    }
    this._render();
  }

  _click(e) {
    const b = e.target.closest("[data-action]");
    if (!b || b.disabled || b.dataset.action !== "day") return;
    this.offset = Math.max(-13, Math.min(7, this.offset + Number(b.dataset.by)));
    this.day = null;
    this._render();
    this._load();
  }

  _render() {
    this._frame(() => {
      const r = this._one();
      if (!r) return this._missing();
      const name = { "-1": "Yesterday", 0: "Today", 1: "Tomorrow" }[this.offset] || (this.day ? niceDay(this.day.date) : "…");
      const height = Number(this.config.height) || 220;
      const item = (colour, text) => `<span><i style="background:${colour}"></i>${text}</span>`;
      return `<div class="nav"><h2>${esc(this.config.title ?? r.name)}</h2><span class="now">${deg(r.current)}</span></div>
        ${this._on("days") ? `<div class="nav">
          <button class="btn secondary" data-action="day" data-by="-1" aria-label="Previous day" ${this.offset <= -13 ? "disabled" : ""}>‹</button><b>${esc(name)}</b>
          <button class="btn secondary" data-action="day" data-by="1" aria-label="Next day" ${this.offset >= 7 ? "disabled" : ""}>›</button></div>` : ""}
        ${this.note?.room === r.id ? `<div class="err">${esc(this.note.text)}</div>` : ""}
        ${dayGraph(this.day, { width: 346, height, axes: true, label: `${r.name}, ${name}` })}
        ${this._on("legend") ? `<div class="legend">${item("var(--tp-plan)", "Target")}${item("var(--tp-room)", "Room (dashed: predicted)")}${item("var(--tp-out)", "Outside")}${item("var(--tp-plan)", "Shading: heating")}${item("var(--tp-keep)", "Shading: keep warm")}</div>` : ""}`;
    });
  }
}

// ------------------------------------------------------------------ schedule

const SCHEDULE_FIELDS = [
  { key: "room", label: "Room", type: "room" },
  { key: "editing", label: "Allow editing here", type: "check", value: true },
];

class TemperaScheduleCard extends TemperaCard {
  constructor() {
    super();
    this.week = [];
    this.editDay = null;
    this.draft = null;
    this.sel = 0;
    this.shadowRoot.addEventListener("pointerdown", (e) => this._drag(e));
  }
  static getConfigElement() { return editorFor(SCHEDULE_FIELDS)(); }
  getCardSize() { return 7; }

  async _load() {
    if (this.dragging) return;
    await super._load();
    const r = this._one();
    if (!r || (this._key === r.id && this._weekAt > Date.now() - 300000)) return;
    this._key = r.id;
    this._weekAt = Date.now();
    try {
      const week = [];
      for (let offset = 0; offset < 7; offset += 1) week.push((await this._hass.callWS({ type: "tempera/day", room_id: r.id, offset }))[r.id]);
      this.week = week;
    } catch (e) {
      this.note = { room: r.id, text: e.message || String(e) };
    }
    this._render();
  }

  _can(r) { return this._on("editing") && (r.can || []).includes("times"); }
  _list(r) { return this.draft ?? toList(r.ranges?.[this.editDay] || []); }

  _colour(t) { return isNumber(t) ? "#d9480f" : typeColour(t); }
  _label(r, t) {
    if (isNumber(t)) return `${Number(t)}°`;
    const type = (r.types || []).find((x) => x.name === t);
    return type ? `${cap(t)} ${deg(type.temp)}` : cap(t);
  }

  async _click(e) {
    const b = e.target.closest("[data-action]");
    const r = this._one();
    if (!b || b.disabled || !r) return;
    const { action, day, to } = b.dataset;
    if (action === "pick") {
      this.editDay = this.editDay === day ? null : day;
      this.draft = null;
      this.sel = 0;
      this.note = null;
    } else if (action === "block") this.sel = Number(b.dataset.idx);
    else if (action === "add") {
      const added = addRange(this._list(r));
      if (added.index >= 0) { this.draft = added.list; this.sel = added.index; }
    } else if (action === "remove") {
      this.draft = this._list(r).filter((_x, i) => i !== this.sel);
      this.sel = 0;
    } else if (action === "undo") this.draft = null;
    else if (action === "save") {
      const rows = toRows(this._list(r));
      const days = { one: [this.editDay], week: WEEKDAYS.slice(0, 5), weekend: ["sat", "sun"], all: WEEKDAYS }[to];
      try {
        this.state = await this._hass.callWS({ type: "tempera/edit_room", room_id: r.id, ranges: Object.fromEntries(days.map((d) => [d, rows])) });
        this.draft = null;
        this._weekAt = 0;
        this.note = { room: r.id, ok: true, text: "Times saved." };
        this._load();
      } catch (err) {
        this.note = { room: r.id, text: err.message || String(err) };
      }
    } else return;
    this._render();
  }

  _input(e) {
    const el = e.target;
    const field = el.dataset.field;
    const r = this._one();
    if (!field || !r || e.type !== "change") return;
    if (field === "day") { this.editDay = el.value; this.draft = null; this.sel = 0; }
    else {
      const list = this._list(r).map((x) => ({ ...x }));
      const cur = list[this.sel];
      if (!cur) return;
      if (field === "type") cur.t = el.value === "__temp" ? 18 : el.value;
      else if (field === "temp") cur.t = Number(el.value);
      else {
        const [h, m] = el.value.split(":").map(Number);
        if (Number.isNaN(h)) return;
        const minute = h * 60 + m;
        const start = field === "start" ? minute : cur.s;
        let end = field === "end" ? minute : cur.e % 1440;
        if (end <= start) end += 1440;
        list.splice(0, list.length, ...moveRange(list, this.sel, start, end));
      }
      this.draft = list;
    }
    el.blur?.();
    this._render();
  }

  /** Drag a block to move it, or one of its ends to make it longer or shorter. */
  _drag(e) {
    const block = e.target.closest?.(".block");
    const r = this._one();
    if (!block || !r || e.button > 0) return;
    e.preventDefault();
    const list = this._list(r), i = Number(block.dataset.idx), from = { ...list[i] };
    const part = e.target.dataset.part || "body";
    const width = this.shadowRoot.querySelector(".plot").getBoundingClientRect().width;
    this.sel = i;
    this.dragging = true;
    let moved = false;
    const move = (ev) => {
      if (Math.abs(ev.clientX - e.clientX) < 5 && !moved) return;
      moved = true;
      const by = ((ev.clientX - e.clientX) / width) * 1440;
      this.draft = moveRange(list, i, part === "end" ? from.s : from.s + by, part === "start" ? from.e : from.e + by);
      this._slide(this.draft[i], i);
    };
    const stop = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", stop);
      window.removeEventListener("pointercancel", stop);
      this.dragging = false;
      if (moved) this._render(); // a plain tap is left for the click that follows
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", stop);
    window.addEventListener("pointercancel", stop);
  }

  /** Move the block already on the page: replacing it would end a touch drag. */
  _slide(x, i) {
    this.shadowRoot.querySelectorAll(`.block[data-idx="${i}"]`).forEach((el, n) => {
      const [from, to] = n === 0 ? [x.s, Math.min(1440, x.e)] : [0, Math.max(0, x.e - 1440)];
      el.style.left = `${from / 14.4}%`;
      el.style.width = `${Math.max(1, to - from) / 14.4}%`;
    });
  }

  _dayBar(r, day) {
    const plan = day.plan || [];
    const low = Math.min(...plan.map((p) => p[1]));
    const parts = plan.map(([start, t], i) => {
      const end = i + 1 < plan.length ? plan[i + 1][0] : 1440;
      const warm = t > low;
      return `<i style="left:${start / 14.4}%;width:${(end - start) / 14.4}%;height:${warm ? 100 : 30}%;opacity:${warm ? 1 : 0.35}" title="${hhmm(start)} ${deg(t)}"></i>`;
    }).join("");
    return `<div class="bar" style="margin:0">${parts}${day.offset === 0 ? `<b style="left:${this._now() / 14.4}%"></b>` : ""}</div>`;
  }

  _editor(r) {
    const list = this._list(r);
    if (this.sel >= list.length) this.sel = 0;
    const cur = list[this.sel];
    const block = (s, e, x, i, handles) => `<div class="block ${i === this.sel ? "sel" : ""}" data-action="block" data-idx="${i}" style="left:${s / 14.4}%;width:${Math.max(1, e - s) / 14.4}%;background:${this._colour(x.t)}">
      ${handles ? `<u class="a" data-part="start"></u>` : ""}${esc(isNumber(x.t) ? `${x.t}°` : cap(x.t))}${handles ? `<u class="z" data-part="end"></u>` : ""}</div>`;
    const blocks = list.map((x, i) => block(x.s, Math.min(1440, x.e), x, i, true) + (x.e > 1440 ? block(0, x.e - 1440, x, i, false) : "")).join("");
    const modes = [...new Set([...(this.state.modes || []), ...(cur && !isNumber(cur.t) ? [cur.t] : [])])];
    const days = r.own_bank_holiday ? [...WEEKDAYS, "bank_holiday"] : WEEKDAYS;
    const saves = [["one", "Save this day"], ["week", "Save to Mon–Fri"], ["weekend", "Save to weekend"], ["all", "Save to every day"]]
      .filter(([k]) => this.editDay !== "bank_holiday" || k === "one");
    return `<div class="line"><select data-field="day" aria-label="Day">${days.map((d) => `<option value="${d}" ${d === this.editDay ? "selected" : ""}>${DAY_NAME[d]}</option>`).join("")}</select></div>
      <div class="plot">${blocks}</div><div class="hours"><span>00</span><span>06</span><span>12</span><span>18</span><span>24</span></div>
      ${cur ? `<div class="line">
        <input type="time" data-field="start" value="${hhmm(cur.s)}" aria-label="Start">
        <input type="time" data-field="end" value="${hhmm(cur.e % 1440)}" aria-label="End">
        <select data-field="type" aria-label="Temperature type">${modes.map((m) => `<option value="${esc(m)}" ${m === cur.t ? "selected" : ""}>${esc(this._label(r, m))}</option>`).join("")}
          <option value="__temp" ${isNumber(cur.t) ? "selected" : ""}>Set temperature</option></select>
        ${isNumber(cur.t) ? `<input type="number" step="0.5" class="target" data-field="temp" value="${esc(cur.t)}" aria-label="Temperature">` : ""}
        <button class="btn secondary" data-action="remove">Remove</button></div>` : `<div class="muted">No times: base temperature all day.</div>`}
      <div class="line"><button class="btn secondary" data-action="add">Add time</button>${this.draft ? `<button class="btn secondary" data-action="undo">Undo changes</button>` : ""}</div>
      <div class="line">${saves.map(([k, t]) => `<button class="btn ${k === "one" ? "" : "secondary"}" data-action="save" data-to="${k}">${t}</button>`).join("")}</div>`;
  }

  _render() {
    this._frame(() => {
      const r = this._one();
      if (!r) return this._missing();
      const can = this._can(r);
      const rows = this.week.map((day, i) => {
        const key = weekdayKey(day.date);
        const label = i === 0 ? "Today" : niceDay(day.date).split(" ").slice(0, 2).join(" ");
        const head = can ? `<button class="day ${this.editDay === key ? "on" : ""}" data-action="pick" data-day="${key}">${esc(label)}</button>` : `<span class="muted">${esc(label)}</span>`;
        return head + this._dayBar(r, day);
      }).join("");
      return `<div class="nav"><h2>${esc(this.config.title ?? `${r.name} times`)}</h2></div>
        <div class="week">${rows || `<span class="muted">Loading…</span>`}</div>
        <div class="hours" style="margin-left:100px"><span>00</span><span>06</span><span>12</span><span>18</span><span>24</span></div>
        ${this.note?.room === r.id ? `<div class="${this.note.ok ? "ok" : "err"}">${esc(this.note.text)}</div>` : ""}
        ${can && this.editDay ? this._editor(r) : can ? `<div class="muted">Tap a day to change its times.</div>` : ""}
        ${can ? observe(this.state) : ""}`;
    });
  }
}

// ------------------------------------------------------------------ boiler

const BOILER_FIELDS = [
  { key: "title", label: "Title", type: "text", value: "Boiler" },
  { key: "size", label: "Size", type: "select", options: SIZES, value: "normal" },
  { key: "bar", label: "Show today's on times", type: "check", value: true },
  { key: "today", label: "Show today's figures", type: "check", value: true },
  { key: "calling", label: "Show which rooms want heat", type: "check", value: true },
  { key: "history", label: "Past days (Tempera admins only)", type: "select", options: [[0, "None"], [7, "7 days"], [14, "14 days"], [30, "30 days"]], value: 0 },
];

class TemperaBoilerCard extends TemperaCard {
  static getConfigElement() { return editorFor(BOILER_FIELDS)(); }
  getCardSize() { return 5; }

  async _load() {
    await super._load();
    const days = Number(this.config.history) || 0;
    if (!days || !this.state?.admin || (this._histAt > Date.now() - 300000 && this._histDays === days)) return;
    this._histAt = Date.now();
    this._histDays = days;
    try {
      this.history = await this._hass.callWS({ type: "tempera/rollups", days });
      this._render();
    } catch (_e) { this.history = null; }
  }

  _render() {
    this._frame(() => {
      const h = this.state.hub, t = h.today, live = h.mode === "active";
      const calling = this.state.rooms.filter((r) => r.demand).map((r) => r.name);
      const stat = (label, value) => `<div class="stat"><span class="muted">${label}</span><b>${value}</b></div>`;
      const mins = (v) => `${Math.round(v || 0)} min`;
      const boiler = this._boiler();
      let figures = "";
      if (t && this._on("today")) {
        figures = `<div class="stats">
          ${stat("Starts today", t.actual_boiler_starts)}${stat("On today", mins(t.actual_boiler_run_minutes))}${stat("Short runs", t.actual_short_cycles)}
          ${live ? "" : `${stat("Tempera would start", t.boiler_starts)}${stat("Tempera would run", mins(t.boiler_run_minutes))}${stat("Would be short", t.short_cycles)}`}
        </div>`;
      }
      const past = this.history?.length ? `<div class="scroll"><table><tr><th>Day</th><th>Starts</th><th>Minutes</th><th>Short</th>${live ? "" : "<th>Tempera starts</th><th>Minutes</th>"}</tr>
        ${this.history.map((d) => `<tr><td>${esc(niceDay(d.date))}</td><td>${d.actual_boiler_starts}</td><td>${Math.round(d.actual_boiler_run_minutes)}</td><td>${d.actual_short_cycles}</td>${live ? "" : `<td>${d.boiler_starts}</td><td>${Math.round(d.boiler_run_minutes)}</td>`}</tr>`).join("")}</table></div>` : "";
      return `${(this.config.title ?? "Boiler") ? `<h2>${esc(this.config.title ?? "Boiler")}</h2>` : ""}
        ${this._on("bar") ? boiler : boiler.slice(0, boiler.indexOf("</div>") + 6)}
        ${this._on("calling") ? `<div class="muted">${calling.length ? `${live ? "Heating" : "Tempera would heat"}: ${esc(calling.join(", "))}` : "No room wants heat"}</div>` : ""}
        ${figures}${Number(this.config.history) && this.state.admin ? past : ""}`;
    });
  }
}

define("tempera-field-editor", TemperaFieldEditor);
define("tempera-room-card", TemperaRoomCard);
define("tempera-tile-card", TemperaTileCard);
define("tempera-graph-card", TemperaGraphCard);
define("tempera-schedule-card", TemperaScheduleCard);
define("tempera-boiler-card", TemperaBoilerCard);
window.customCards = window.customCards || [];
for (const [type, name, description] of [
  ["tempera-room-card", "Tempera room", "One room with a dial and buttons, for a display in that room"],
  ["tempera-tile-card", "Tempera tiles", "A small tile per room, for phones"],
  ["tempera-graph-card", "Tempera graph", "One room's temperature, target and heating"],
  ["tempera-schedule-card", "Tempera schedule", "One room's week, with times you can drag"],
  ["tempera-boiler-card", "Tempera boiler", "Boiler today, and day by day"],
]) if (!window.customCards.some((c) => c.type === type)) window.customCards.push({ type, name, description });
