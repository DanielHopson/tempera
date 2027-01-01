/* Tempera panels: plain ES module web components, no build step.
 * - <tempera-home-panel>  : the rooms, for everyone, as Control (the rooms card) or Detail
 * - <tempera-admin-panel> : schedule, modes, insights and setup for admins and named users (tempera-admin.js)
 * All access control is enforced by the backend websocket API; this file only draws the UI.
 */
import { TemperaAdminPanel } from "./tempera-admin.js?v=0.18.0";
import "./tempera-cards-home.js?v=0.18.0";
import { Base } from "./tempera-base.js?v=0.18.0";
import { activeType, advanceLabel, headed, HOUSE_ACTIONS, helpPanel, houseControl, houseMessage, keepState, lowText, ROOM_TABS, subTabs,
  STYLE, addDays, cap, dayGraph, duration, esc, fmtSet, fmtTemp, fmtTime, hhmm, niceDay, toMin, valueAt,
} from "./tempera-lib.js?v=0.18.0";

const STEP = 0.5;
const SEND_AFTER_MS = 700;
const VIEWS = [["control", "Control"], ["detail", "Detail"]];
const VIEW_KEY = "tempera-rooms-view";
/** Which Rooms view this screen used last. */
function keptView() {
  try { return localStorage.getItem(VIEW_KEY) === "detail" ? "detail" : "control"; } catch (_e) { return "control"; }
}

const sameDay = (a, b) => a.toDateString() === b.toDateString();
/** "21:30", or "07:00 tomorrow". */
export function untilText(iso, now) {
  if (!iso) return "";
  const at = new Date(iso);
  return `${fmtTime(iso)}${sameDay(at, now) ? "" : " tomorrow"}`;
}

/** What a room is doing, in a few words. */

function roomStatus(r, now) {
  const heating = r.demand ? "Heating · " : "";
  if (r.boost_until) return `${heating}Boost until ${untilText(r.boost_until, now)}`;
  if (r.override_until) return `${heating}${r.advanced ? "Advanced" : "Your setting"} until ${untilText(r.override_until, now)}`;
  const names = { house_mode: "House mode", off: "Off", paused: "Heating off", return: "Warming for your return", window_open: "Window open", unoccupied: "Nobody home", holiday: "Holiday", trickle: "Keeping warm", cutout: "Warm enough outside", preheat: "Warming up", coast: "Easing off" };
  const label = (r.reason === "house_mode" && r.house_mode_name) || names[r.reason] || cap(r.type || "Set temperature");
  return `${heating}${label}${r.next_change && !["holiday", "off", "paused", "return", "house_mode"].includes(r.reason) ? ` until ${untilText(r.next_change, now)}` : ""}`;
}

export function warnings(r) {
  const out = [];
  if (r.safety) out.push(r.safety);
  if (r.reason === "window_open") out.push("Window open · heating paused");
  return out;
}

export function step(r, value, delta) {
  const lo = r.min_temp ?? 4, hi = r.max_temp ?? 30;
  return Math.max(lo, Math.min(hi, Math.round((value + delta) * 10) / 10));
}

class TemperaHomePanel extends Base {
  constructor() {
    super();
    this.view = "rooms";
    this.roomsAs = keptView();
    this.card = null;
    this.roomId = null;
    this.offset = 0;
    this.cursor = null;
    this.helpOpen = false;
    this.hold = "next";
    this.holdAt = "23:00";
    this.days = {};
    this.pending = {};
    this.timers = {};
  }
  set hass(h) {
    const first = !this._hass;
    this._hass = h;
    if (first) this._start();
    else this._menu();
    if (this.card) this.card.hass = h;
  }
  set route(r) {
    const [, view, id] = (r?.path || "").split("/");
    const next = view === "room" && id ? "room" : "rooms";
    if (next === this.view && (next === "rooms" || id === this.roomId)) return;
    this.view = next;
    if (id) this.roomId = id;
    this.offset = 0;
    this.cursor = null;
    if (this._hass) this._refresh(true);
  }
  disconnectedCallback() {
    clearInterval(this._t);
    this._t = null;
    this._hass = null;
    this.card = null;
  }
  async _start() {
    if (!this._bound) {
      this._bound = true;
      this.shadowRoot.addEventListener("click", (e) => this._click(e));
      this.shadowRoot.addEventListener("change", (e) => this._change(e));
      this.shadowRoot.addEventListener("input", (e) => this._slide(e));
    }
    await this._refresh(true);
    let ticks = 0;
    this._t = setInterval(() => this._refresh(++ticks % 6 === 0), 10000);
  }

  async _ws(msg) { return this._hass.callWS(msg); }

  async _refresh(graphs) {
    if (!this._hass) return;
    try {
      this._state = await this._ws({ type: "tempera/state" });
      if (graphs) await this._loadDays();
      this._error = null;
    } catch (e) {
      this._error = e.message || String(e);
    }
    this._render(false);
  }

  async _loadDays() {
    const msg = this.view === "room" ? { type: "tempera/day", room_id: this.roomId, offset: this.offset } : { type: "tempera/day" };
    const res = await this._ws(msg);
    if (this.view === "room") this.day = res[this.roomId];
    else this.days = res;
  }

  _room(id) { return this._state?.rooms.find((r) => r.id === id); }
  get _now() { return this._state?.hub.time ? new Date(this._state.hub.time) : new Date(); }
  _shown(r) { return this.pending[r.id] ?? r.override_temp ?? r.setpoint; }

  async _do(msg) {
    try {
      this._state = await this._ws(msg);
      await this._loadDays();
      this._error = null;
    } catch (e) {
      this._error = e.message || String(e);
    }
    this._render(true);
  }

  _holdMessage(roomId, temperature) {
    const msg = { type: "tempera/set_temperature", room_id: roomId, temperature };
    if (this.hold === "next") return { ...msg, until_next: true };
    if (this.hold === "1h") return { ...msg, minutes: 60 };
    if (this.hold === "3h") return { ...msg, minutes: 180 };
    const now = this._now;
    let minutes = toMin(this.holdAt) - (now.getHours() * 60 + now.getMinutes());
    if (minutes <= 0) minutes += 1440;
    return { ...msg, minutes: Math.max(5, minutes) };
  }

  /** Taps add up straight away and are sent once the tapping stops. */
  _nudge(r, delta) {
    this.pending[r.id] = step(r, this._shown(r) ?? r.comfort, delta);
    clearTimeout(this.timers[r.id]);
    this.timers[r.id] = setTimeout(async () => {
      const value = this.pending[r.id];
      await this._do(this._holdMessage(r.id, value));
      if (this.pending[r.id] === value) delete this.pending[r.id];
      this._render(true);
    }, SEND_AFTER_MS);
    this._render(true);
  }

  async _click(e) {
    const b = e.target.closest("[data-action]");
    if (!b || b.disabled) return;
    const { action, room, tab, by } = b.dataset;
    const r = this._room(room);
    if (HOUSE_ACTIONS.includes(action)) {
      const msg = houseMessage(b, this.shadowRoot);
      return msg ? this._do(msg) : undefined;
    }
    switch (action) {
      case "view": {
        this.roomsAs = b.dataset.sub;
        try { localStorage.setItem(VIEW_KEY, this.roomsAs); } catch (_e) { /* not kept */ }
        this.helpOpen = false;
        return this._refresh(true);
      }
      case "nav": return tab === "home" ? this._open("/tempera", "rooms") : this._go(`/tempera-admin/${tab}`);
      case "help": this.helpOpen = !this.helpOpen; return this._render(true);
      case "home": return this._open("/tempera", "rooms");
      case "roomtab": return b.dataset.sub === "now" ? undefined : this._go(`/tempera-admin/room/${this.roomId}/${b.dataset.sub}`);
      case "modes": return this._go("/tempera-admin/modes");
      case "open": return this._open(`/tempera/room/${room}`, "room", room);
      case "nudge": return this._nudge(r, Number(by));
      case "resume": delete this.pending[room]; return this._do({ type: "tempera/set_temperature", room_id: room, temperature: null });
      case "type": {
        clearTimeout(this.timers[room]);
        delete this.pending[room];
        return this._do({ ...this._holdMessage(room, null), mode: b.dataset.mode });
      }
      case "advance":
        clearTimeout(this.timers[room]);
        delete this.pending[room];
        return this._do({ type: "tempera/advance", room_id: room });
      case "boost": return this._do({ type: "tempera/boost", room_id: room, cancel: false });
      case "cancel": return this._do({ type: "tempera/boost", room_id: room, cancel: true });
      case "skip": {
        const date = addDays(this._localDate(), 1);
        const skip = !(r.skip_dates || []).includes(date);
        if (skip) this.offset = 1;
        return this._do({ type: "tempera/skip", room_id: room, date, skip });
      }
      case "day":
        this.offset = Math.max(-13, Math.min(7, this.offset + Number(by)));
        this.cursor = null;
        return this._refresh(true);
      default: return undefined;
    }
  }

  _localDate() {
    const n = this._now;
    return `${n.getFullYear()}-${String(n.getMonth() + 1).padStart(2, "0")}-${String(n.getDate()).padStart(2, "0")}`;
  }

  async _open(path, view, id) {
    this.view = view;
    this.helpOpen = false;
    if (id) this.roomId = id;
    this.offset = 0;
    this.cursor = null;
    this._go(path);
    await this._refresh(true);
  }

  async _change(e) {
    const el = e.target;
    if (el.id === "room") return this._open(`/tempera/room/${el.value}`, "room", el.value);
    if (el.id === "hold" || el.id === "holdat") {
      if (el.id === "hold") this.hold = el.value;
      else this.holdAt = el.value || "23:00";
      const r = this._room(this.roomId);
      el.blur?.();
      // change how long an existing setting lasts
      if (r?.override_until && !r.advanced) {
        const msg = this._holdMessage(r.id, r.override_temp);
        return this._do(r.override_mode ? { ...msg, mode: r.override_mode } : msg);
      }
      return this._render(true);
    }
    return undefined;
  }

  _slide(e) {
    if (e.target.id !== "cursor") return;
    this.cursor = Number(e.target.value);
    const root = this.shadowRoot;
    root.getElementById("graph").innerHTML = this._bigGraph();
    root.getElementById("readout").innerHTML = this._readout();
  }

  // ---- drawing

  _render(force) {
    if (!this._hass) return;
    const busy = this.shadowRoot.activeElement;
    if (!force && busy && ["INPUT", "SELECT"].includes(busy.tagName)) return;
    const s = this._state;
    let body = "";
    if (this._error) body += `<div class="banner err">${esc(this._error)}</div>`;
    if (!s) body += `<p class="muted">Loading…</p>`;
    else if (this.view === "room" && this._room(this.roomId)) body += this._roomView(this._room(this.roomId));
    else body += subTabs(VIEWS, this.roomsAs, "view") + (this.roomsAs === "control" ? `<div id="control"></div>` : this._roomsView());
    const form = this.view === "room" ? "form" : "";
    const nav = s?.admin ? this._nav("home") : "";
    const help = helpPanel(this.view === "room" ? "room" : "home", this.helpOpen);
    const html = `<style>${STYLE}</style>${this._header("Tempera", this.helpOpen)}${nav}<main class="${form}">${help}${body}</main>`;
    if (html !== this._html) {
      this._html = html;
      keepState(this.shadowRoot, () => { this.shadowRoot.innerHTML = html; });
    }
    this._placeCard();
    this._menu();
  }

  /** The Control view is the rooms card itself, kept between redraws so it does not reload. */
  _placeCard() {
    const slot = this.shadowRoot.getElementById("control");
    if (!slot) { this.card = null; return; }
    if (!this.card) {
      this.card = document.createElement("tempera-rooms-card");
      this.card.inPanel = true; // in Tempera itself a room name goes to the room's own page
      this.card.setConfig({});
      this.card.hass = this._hass;
    }
    if (this.card.parentNode !== slot) slot.append(this.card);
  }

  _roomsView() {
    const s = this._state, h = s.hub, now = this._now;
    const observe = h.mode !== "active";
    const actual = h.actual_boiler_on == null ? "" : `<span class="muted">Actually ${h.actual_boiler_on ? "on" : "off"}</span>`;
    return `
      <span class="tag" title="${observe ? "Tempera is watching only, not controlling your heating." : "Tempera is controlling the rooms marked Live."}">${observe ? "Observe: watching only, not controlling" : "Active: controlling rooms marked Live"}</span>
      <div class="card between" style="flex-direction:row"><span>Boiler ${observe ? "would be" : "is"} <b>${h.boiler_would_fire ? "on" : "off"}</b></span>${observe ? actual : ""}</div>
      <div class="card">${houseControl(h, { booking: !s.admin })}${s.admin && h.house_mode ? `<button class="link" data-action="modes">Book a mode ahead ›</button>` : ""}</div>
      ${h.suggestion ? `<div class="banner warn">${esc(h.suggestion)}</div>` : ""}
      <div class="between"><h2 style="margin:0;font-size:20px">${esc(now.toLocaleString([], { weekday: "long", hour: "2-digit", minute: "2-digit" }))}</h2>
        <span class="muted">${h.outdoor == null ? "" : `Outside ${fmtSet(h.outdoor)}`}${h.context !== "home" ? ` · House ${esc(h.context)}` : ""}</span></div>
      ${s.rooms.length ? this._roomGrids(s) : `<p class="muted">No rooms set up yet.${s.admin ? " Open Setup to add rooms." : ""}</p>`}`;
  }

  _legend() {
    const item = (colour, text) => `<span><i style="background:${colour}"></i>${text}</span>`;
    return `<div class="legend">${item("var(--tp-plan)", "Target")}${item("var(--tp-room)", "Room (dashed: predicted)")}${item("var(--tp-out)", "Outside")}${item("var(--tp-plan)", "Shading: heating")}${item("var(--tp-keep)", "Shading: keep warm")}</div>`;
  }

  _nudgers(r, size = "") {
    if (!(r.can || []).includes("temporary")) return `<span class="hot"><b>${fmtSet(this._shown(r))}</b></span>`;
    const value = this._shown(r);
    const hi = r.max_temp ?? 30, lo = r.min_temp ?? 4;
    const button = (by, label, sign, off) => `<button class="round ${size}" data-action="nudge" data-room="${esc(r.id)}" data-by="${by}" aria-label="${label}" ${off ? "disabled" : ""}>${sign}</button>`;
    return `${button(-STEP, "Cooler", "−", value <= lo)}<span class="hot ${size ? "huge" : ""}" style="text-align:center;min-width:44px"><b style="${size ? "font-weight:300" : ""}">${fmtSet(value)}</b></span>${button(STEP, "Warmer", "+", value >= hi)}`;
  }

  _held(r) {
    if (r.off) return `<div class="hold between"><span>Turned off: frost protection only</span>${(r.can || []).includes("temporary") ? `<button class="link" data-action="resume" data-room="${esc(r.id)}">Turn on</button>` : ""}</div>`;
    if (r.boost_until) {
      return `<div class="hold between"><span>Boost until ${untilText(r.boost_until, this._now)}</span>${(r.can || []).includes("boost") ? `<button class="link" data-action="cancel" data-room="${esc(r.id)}">Cancel boost</button>` : ""}</div>`;
    }
    if (!r.override_until) return "";
    const limit = r.override_temp >= (r.max_temp ?? 99) ? " · room maximum" : r.override_temp <= (r.min_temp ?? -99) ? " · room minimum" : "";
    return `<div class="hold between"><span>Holding ${fmtSet(r.override_temp)} until ${untilText(r.override_until, this._now)}${limit}</span>${(r.can || []).includes("temporary") ? `<button class="link" data-action="resume" data-room="${esc(r.id)}">Back to schedule</button>` : ""}</div>`;
  }

  /** A grid of rooms under each floor, so wide screens use the width. */
  _roomGrids(s) {
    const floors = [];
    for (const h of headed(s.rooms, s.groups)) {
      if (h.floor || !floors.length) floors.push({ name: h.floor, html: "" });
      const group = h.group ? `<h3 style="margin:2px 0 0;font-size:14px;color:var(--primary-color)">${esc(h.group)}</h3>` : "";
      floors.at(-1).html += group + this._roomCard(h.room);
    }
    return floors.map((f) => `${f.name ? `<h2 style="margin:8px 0 0">${esc(f.name)}</h2>` : ""}<div class="roomgrid">${f.html}</div>`).join("");
  }

  _roomCard(r) {
    const live = r.room_mode === "active" && this._state.hub.mode === "active";
    return `<div class="card">
      <div class="between">
        <div style="min-width:0;flex:1"><button class="name" data-action="open" data-room="${esc(r.id)}">${esc(r.name)} ›</button>
          <div class="muted ${r.demand ? "hot" : ""}">${esc(roomStatus(r, this._now))}${this._state.hub.mode === "active" && !live ? " · watching only" : ""}</div>${r.ready ? `<div class="muted">${esc(r.ready)}</div>` : ""}${r.low ? `<div class="muted">${esc(lowText(r.low, this._now))}</div>` : ""}</div>
        <span class="big">${fmtTemp(r.current)}</span>${r.source ? `<span class="muted">${esc(r.source)}</span>` : ""}
        <div class="wrap" style="flex-wrap:nowrap;gap:4px">${this._nudgers(r)}</div>
      </div>
      ${warnings(r).map((w) => `<div class="alert" role="status">${esc(w)}</div>`).join("")}
      ${dayGraph(this.days[r.id], { width: 342, height: 70, label: `${r.name} today` })}
      ${this._held(r)}
    </div>`;
  }

  _bigGraph() {
    return dayGraph(this.day, { width: 346, height: 220, axes: true, cursor: this._cursorMinute(), label: "Target, room and outside temperatures over the day" });
  }
  _cursorMinute() {
    return this.cursor ?? this.day?.now_min ?? 720;
  }

  _readout() {
    const d = this.day, m = this._cursorMinute();
    if (!d) return "";
    const past = d.offset < 0 || (d.offset === 0 && m <= d.now_min);
    const room = past ? valueAt(d.actual, m, 20) : valueAt(d.predicted, m, 20);
    const out = past ? valueAt(d.outdoor, m, 20) : valueAt(d.predicted_outdoor, m, 120);
    const target = past && d.target.length ? valueAt(d.target, m, 20) : valueAt(d.plan, m);
    const cell = (label, value, style = "") => `<div><div class="muted" style="${style}">${label}</div><b>${value}</b></div>`;
    return `${cell("Time", hhmm(Math.min(m, 1439)))}${cell("Target", fmtSet(target), "color:var(--tp-plan)")}${cell(past ? "Room" : "Predicted", fmtTemp(room), "color:var(--tp-room)")}${cell("Outside", fmtTemp(out))}`;
  }

  _roomView(r) {
    const s = this._state, can = r.can || [], now = this._now, d = this.day;
    const tomorrow = addDays(this._localDate(), 1);
    const skipped = (r.skip_dates || []).includes(tomorrow);
    const date = d?.date || this._localDate();
    const name = { "-1": "Yesterday", 0: "Today", 1: "Tomorrow" }[this.offset];
    const kind = this.offset < 0 ? "What happened" : this.offset === 0 ? "So far, then predicted"
      : d?.forecast ? "Predicted from the forecast" : "Predicted, if it stays this cold outside";
    const holds = [["next", "Next change"], ["1h", "1 hour"], ["3h", "3 hours"], ["time", "A time"]];
    return `
      <button class="link" data-action="home">‹ Rooms</button>
      <label class="f"><span>Room</span><select id="room">${[...new Set(s.rooms.map((x) => x.floor))].map((f) => { const opts = s.rooms.filter((x) => x.floor === f).map((x) => `<option value="${esc(x.id)}" ${x.id === r.id ? "selected" : ""}>${esc(x.name)}</option>`).join(""); return s.rooms.some((x) => x.floor) ? `<optgroup label="${esc(f || "Other")}">${opts}</optgroup>` : opts; }).join("")}</select></label>
      ${s.admin ? subTabs(ROOM_TABS, "now", "roomtab") : ""}
      ${warnings(r).map((w) => `<div class="alert" role="status">${esc(w)}</div>`).join("")}
      <div class="card" style="align-items:center">
        <span class="muted">Room now <b>${fmtTemp(r.current)}</b></span>
        <div class="wrap" style="gap:18px;flex-wrap:nowrap">${this._nudgers(r, "xl")}</div>
        <span style="font-size:14px;text-align:center">${esc(roomStatus(r, now))}</span>
        ${r.low ? `<span class="muted">${esc(lowText(r.low, now))}</span>` : ""}
        ${can.includes("temporary") ? `<div class="wrap" style="justify-content:center">
          ${(r.types || []).map((t) => `<button class="chip ${activeType(r) === t.name ? "on" : ""}" data-action="type" data-room="${esc(r.id)}" data-mode="${esc(t.name)}" aria-pressed="${activeType(r) === t.name}">${esc(cap(t.name))} ${fmtSet(t.temp)}</button>`).join("")}</div>
          ${advanceLabel(r) ? `<button class="btn secondary" data-action="advance" data-room="${esc(r.id)}">${esc(advanceLabel(r))}</button>` : ""}
          <div class="wrap" style="justify-content:center">
          <label class="f check"><span>Hold until</span><select id="hold" style="width:auto">${holds.map(([v, t]) => `<option value="${v}" ${v === this.hold ? "selected" : ""}>${t}</option>`).join("")}</select></label>
          ${this.hold === "time" ? `<input type="time" id="holdat" aria-label="Hold until time" value="${esc(this.holdAt)}" style="width:auto">` : ""}</div>` : ""}
        ${r.min_temp != null || r.max_temp != null ? `<span class="muted">This room allows ${fmtSet(r.min_temp ?? 4)} to ${fmtSet(r.max_temp ?? 30)}</span>` : ""}
        ${r.override_until && can.includes("temporary") ? `<button class="link" data-action="resume" data-room="${esc(r.id)}">Back to schedule</button>` : ""}
      </div>
      <div class="card">
        <div class="between">
          <button class="round" data-action="day" data-by="-1" aria-label="Previous day" ${this.offset <= -13 ? "disabled" : ""}>‹</button>
          <div style="text-align:center"><b>${name ? `${name} · ` : ""}${esc(niceDay(date))}</b><div class="muted">${kind}</div></div>
          <button class="round" data-action="day" data-by="1" aria-label="Next day" ${this.offset >= 7 ? "disabled" : ""}>›</button>
        </div>
        <div id="graph">${this._bigGraph()}</div>
        <label class="f"><span>Slide to read any time</span><input type="range" id="cursor" min="0" max="1440" step="15" value="${this._cursorMinute()}"></label>
        <div id="readout" style="display:grid;grid-template-columns:repeat(4,minmax(0,1fr));text-align:center">${this._readout()}</div>
        ${this._legend()}
      </div>
      <div class="two">
        ${!can.includes("boost") ? "" : r.boost_until
          ? `<button class="btn secondary" data-action="cancel" data-room="${esc(r.id)}">Cancel boost</button>`
          : `<button class="btn" data-action="boost" data-room="${esc(r.id)}">Boost ${duration(this._state.hub.boost_minutes)}</button>`}
        ${can.includes("times") ? `<button class="btn secondary" data-action="skip" data-room="${esc(r.id)}">${skipped ? "Undo skip tomorrow" : "Skip tomorrow"}</button>` : ""}
      </div>`;
  }
}

if (!customElements.get("tempera-home-panel")) customElements.define("tempera-home-panel", TemperaHomePanel);
if (!customElements.get("tempera-admin-panel")) customElements.define("tempera-admin-panel", TemperaAdminPanel);
