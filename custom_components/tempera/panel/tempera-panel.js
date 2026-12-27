/* Tempera panels: plain ES module web components, no build step.
 * - <tempera-home-panel>  : simple room view for everyone
 * - <tempera-admin-panel> : configuration, log and stats for admins and named users
 * All access control is enforced by the backend websocket API; this file only draws the UI.
 */

// ------------------------------------------------------------------ helpers (exported for tests)

export const DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun", "bank_holiday"];
export const DAY_LABEL = {
  mon: "Monday", tue: "Tuesday", wed: "Wednesday", thu: "Thursday", fri: "Friday",
  sat: "Saturday", sun: "Sunday", bank_holiday: "Bank holiday",
};
export const MODES = ["comfort", "eco", "boost", "frost"];
const BUILT_IN = [...MODES, "trickle", "setpoint"];
/** Built-in modes first, then the ones people created. */
export const modeNames = (cfg) => [...new Set([...MODES, ...Object.keys(cfg?.params?.house_temps || {})])];
export function newModeError(name, existing) {
  if (!/^[A-Za-z][A-Za-z0-9 _-]{0,23}$/.test(name)) return "Start with a letter; use letters, numbers, spaces, - and _ (up to 24).";
  if ([...existing, ...BUILT_IN].some((m) => m.toLowerCase() === name.toLowerCase())) return "That name is already used.";
  return null;
}
export function roomsUsing(cfg, mode) {
  return (cfg.rooms || []).filter((r) => r.base === mode || Object.values(r.ranges || {}).some((rows) => rows.some((x) => x[2] === mode))).map((r) => r.name);
}
export const CONTEXTS = ["home", "away", "holiday"];
export const FOLLOW_OPTIONS = [...DAYS.slice(0, 7).map((d) => [d, `${DAY_LABEL[d]}'s times`]), ["own", "Their own times"]];

/** Entities whose id or name contains every word of the query, limited to the wanted domains. */
export function matchEntities(entities, query, domains, { deviceClass, exclude = [], limit = 30 } = {}) {
  const words = String(query || "").toLowerCase().split(/\s+/).filter(Boolean);
  const out = [];
  for (const e of entities) {
    const domain = e.id.split(".")[0];
    if (!domains.includes(domain) || exclude.includes(e.id)) continue;
    if (deviceClass && domain === "sensor" && e.device_class !== deviceClass) continue;
    const hay = `${e.id} ${e.name || ""}`.toLowerCase();
    if (words.every((w) => hay.includes(w))) out.push(e);
    if (out.length >= limit) break;
  }
  return out;
}

export const esc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

export function getPath(obj, path) {
  return path.split(".").reduce((o, k) => (o == null ? undefined : o[k]), obj);
}

export function setPath(obj, path, value) {
  const parts = path.split(".");
  let o = obj;
  for (let i = 0; i < parts.length - 1; i++) {
    const k = parts[i];
    if (o[k] == null || typeof o[k] !== "object") o[k] = /^\d+$/.test(parts[i + 1]) ? [] : {};
    o = o[k];
  }
  o[parts[parts.length - 1]] = value;
}

export function parseList(text) {
  return String(text || "").split(",").map((s) => s.trim()).filter(Boolean);
}

export function readValue(el) {
  const type = el.dataset.type;
  if (type === "bool") return el.checked;
  if (type === "number") {
    if (el.value === "") return null;
    const n = Number(el.value);
    return Number.isNaN(n) ? null : n;
  }
  if (type === "list") return parseList(el.value);
  return el.value;
}

/** Make a draft config safe to send: drop blanks the backend cannot parse. */
export function normalise(cfg) {
  const c = JSON.parse(JSON.stringify(cfg));
  for (const r of c.rooms || []) {
    for (const [m, v] of Object.entries(r.valve_limits || {})) {
      const lo = v?.[0], hi = v?.[1];
      if (lo == null && hi == null) delete r.valve_limits[m];
      else r.valve_limits[m] = [lo ?? 0, hi ?? 100];
    }
    for (const [m, cols] of Object.entries(r.temp_overrides || {})) {
      for (const [k, v] of Object.entries(cols || {})) if (v == null) delete cols[k];
      if (!Object.keys(cols || {}).length) delete r.temp_overrides[m];
    }
    for (const [d, rows] of Object.entries(r.ranges || {})) {
      r.ranges[d] = (rows || []).filter((x) => x[0] && x[1]).map(([a, b, v]) => {
        const t = String(v ?? "").trim();
        return [a, b, t === "" ? "comfort" : isNaN(Number(t)) ? t : Number(t)];
      });
    }
    // Blank boxes mean "use the default", so leave them out rather than sending null.
    for (const [k, v] of Object.entries(r)) {
      if (k !== "area_id" && (v === null || v === "")) delete r[k];
    }
    if (r.presence && !(r.presence.sources || []).length) delete r.presence;
    r.trvs = (r.trvs || []).filter((t) => t.climate).map((t) => ({
      climate: t.climate, opening_number: t.opening_number || null, closing_number: t.closing_number || null,
    }));
    for (const k of Object.keys(r)) if (r[k] === undefined) delete r[k];
  }
  const h = c.hub || {};
  for (const k of ["outdoor_entity", "workday_entity", "long_absence_entity", "anyone_home_entity", "holiday_entity"]) {
    if (h[k] === "") h[k] = null;
  }
  if (c.boiler && c.boiler.switch_entity === "") c.boiler.switch_entity = null;
  return c;
}

export function slugify(name) {
  return String(name).toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "") || "room";
}

const fmtTemp = (v) => (v == null ? "–" : `${Number(v).toFixed(1)}°`);
const fmtTime = (iso) => (iso ? new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : "");
const fmtDateTime = (iso) => (iso ? new Date(iso).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit" }) : "");

const STYLE = `
  :host { display:block; min-height:100vh; background:var(--primary-background-color); color:var(--primary-text-color);
          font-family:var(--paper-font-body1_-_font-family, Roboto, sans-serif); }
  * { box-sizing:border-box; }
  header { display:flex; align-items:center; gap:12px; padding:12px 16px; background:var(--app-header-background-color, var(--primary-color));
           color:var(--app-header-text-color, #fff); position:sticky; top:0; z-index:5; }
  header h1 { font-size:20px; font-weight:400; margin:0; flex:1; }
  header button { background:rgba(255,255,255,.18); color:inherit; border:0; border-radius:6px; padding:8px 12px; cursor:pointer; font:inherit; }
  header button:disabled { opacity:.5; cursor:default; }
  main { padding:16px; max-width:1200px; margin:0 auto; }
  .banner { padding:10px 14px; border-radius:8px; margin-bottom:14px; background:var(--info-color, #1976d2); color:#fff; }
  .banner.warn { background:var(--warning-color, #e65100); }
  .banner.err { background:var(--error-color, #b71c1c); }
  .banner.ok { background:var(--success-color, #2e7d32); }
  .summary { display:flex; flex-wrap:wrap; gap:8px 24px; margin-bottom:16px; color:var(--secondary-text-color); }
  .summary b { color:var(--primary-text-color); }
  .grid { display:grid; grid-template-columns:repeat(auto-fill, minmax(260px, 1fr)); gap:14px; }
  .card { background:var(--card-background-color, #fff); border-radius:12px; padding:16px; box-shadow:var(--ha-card-box-shadow, 0 1px 3px rgba(0,0,0,.2)); }
  .card h2 { margin:0 0 4px; font-size:18px; font-weight:500; display:flex; justify-content:space-between; align-items:center; gap:8px; }
  .temp { font-size:38px; font-weight:300; }
  .temp small { font-size:16px; color:var(--secondary-text-color); margin-left:6px; }
  .muted { color:var(--secondary-text-color); font-size:13px; }
  .chip { display:inline-block; padding:2px 10px; border-radius:12px; font-size:12px; color:#fff; background:#757575; text-transform:capitalize; }
  .chip.comfort { background:#e64a19; } .chip.boost { background:#c62828; } .chip.eco { background:#388e3c; }
  .chip.frost { background:#1976d2; } .chip.trickle { background:#f9a825; color:#222; }
  .chip.live { background:#2e7d32; } .chip.observe { background:#546e7a; }
  .status { margin:6px 0; }
  .flame { color:#e64a19; font-weight:600; }
  .row { display:flex; gap:8px; margin-top:10px; flex-wrap:wrap; }
  button.btn { background:var(--primary-color); color:var(--text-primary-color, #fff); border:0; border-radius:8px; padding:8px 14px; cursor:pointer; font:inherit; }
  button.btn.secondary { background:transparent; color:var(--primary-color); border:1px solid var(--primary-color); }
  button.btn.danger { background:var(--error-color, #b71c1c); }
  button.btn.small { padding:4px 10px; font-size:13px; }
  button.btn:disabled { opacity:.5; cursor:default; }
  .tabs { display:flex; gap:4px; flex-wrap:wrap; margin-bottom:14px; border-bottom:1px solid var(--divider-color); }
  .tabs button { background:none; border:0; border-bottom:3px solid transparent; padding:10px 14px; cursor:pointer; color:var(--secondary-text-color); font:inherit; }
  .tabs button.active { color:var(--primary-color); border-bottom-color:var(--primary-color); }
  .split { display:grid; grid-template-columns:240px 1fr; gap:16px; }
  @media (max-width:800px) { .split { grid-template-columns:1fr; } }
  .roomlist .item { padding:10px 12px; border-radius:8px; cursor:pointer; display:flex; justify-content:space-between; align-items:center; gap:8px; }
  .roomlist .item.sel { background:var(--primary-color); color:#fff; }
  details { background:var(--card-background-color,#fff); border-radius:10px; margin-bottom:10px; box-shadow:var(--ha-card-box-shadow, 0 1px 3px rgba(0,0,0,.2)); }
  details > summary { padding:12px 16px; cursor:pointer; font-weight:500; }
  details > .body { padding:4px 16px 16px; }
  .fields { display:grid; grid-template-columns:repeat(auto-fill, minmax(210px, 1fr)); gap:12px; }
  label.f { display:flex; flex-direction:column; gap:4px; font-size:13px; color:var(--secondary-text-color); }
  label.f.check { flex-direction:row; align-items:center; gap:8px; }
  label.f small { color:var(--secondary-text-color); font-size:11px; }
  input, select { font:inherit; padding:8px; border-radius:6px; border:1px solid var(--divider-color); background:var(--primary-background-color); color:var(--primary-text-color); width:100%; }
  input[type=checkbox] { width:auto; }
  table { width:100%; border-collapse:collapse; font-size:14px; }
  th, td { text-align:left; padding:6px 8px; border-bottom:1px solid var(--divider-color); vertical-align:top; }
  th { color:var(--secondary-text-color); font-weight:500; }
  td.num, th.num { text-align:right; }
  .win { display:flex; gap:6px; align-items:center; margin:4px 0; }
  .win input { width:120px; }
  .dayrow { display:grid; grid-template-columns:120px 1fr; gap:8px; padding:6px 0; border-bottom:1px solid var(--divider-color); }
  @media (max-width:600px) { .dayrow { grid-template-columns:1fr; } .win { flex-wrap:wrap; } }
  div.f { display:flex; flex-direction:column; gap:4px; font-size:13px; color:var(--secondary-text-color); }
  div.f small { font-size:11px; }
  .picked { display:flex; justify-content:space-between; align-items:center; gap:6px; padding:4px 8px; border:1px solid var(--divider-color); border-radius:6px; color:var(--primary-text-color); }
  .picked small, .results small { display:block; color:var(--secondary-text-color); word-break:break-all; }
  .picked button { background:none; border:0; cursor:pointer; color:inherit; font-size:18px; }
  .results { max-height:220px; overflow:auto; }
  .results button { display:block; width:100%; text-align:left; padding:6px 8px; border:0; border-bottom:1px solid var(--divider-color); background:var(--card-background-color,#fff); color:var(--primary-text-color); cursor:pointer; font:inherit; }
  .evmsg { word-break:break-word; }
  pre { margin:4px 0 0; padding:8px; background:var(--primary-background-color); border-radius:6px; overflow:auto; font-size:12px; }
  h3 { margin:18px 0 8px; font-weight:500; }
`;

// ------------------------------------------------------------------ base

class Base extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._narrow = false;
  }
  set narrow(v) { this._narrow = v; this._menu(); }
  set panel(_v) {}
  set route(_v) {}
  _menu() {
    const mb = this.shadowRoot.querySelector("ha-menu-button");
    if (mb) { mb.hass = this._hass; mb.narrow = this._narrow; }
  }
  _header(title, extra = "") {
    return `<header><ha-menu-button></ha-menu-button><h1>${esc(title)}</h1>${extra}</header>`;
  }
  _go(path) {
    history.pushState(null, "", path);
    window.dispatchEvent(new CustomEvent("location-changed"));
  }
}

// ------------------------------------------------------------------ home panel

class TemperaHomePanel extends Base {
  set hass(h) {
    const first = !this._hass;
    this._hass = h;
    if (first) this._start();
  }
  disconnectedCallback() { clearInterval(this._t); this._t = null; this._hass = null; }
  async _start() {
    await this._load();
    this._t = setInterval(() => this._load(), 10000);
    this.shadowRoot.addEventListener("click", (e) => this._click(e));
  }
  async _load() {
    if (!this._hass) return;
    try { this._state = await this._hass.callWS({ type: "tempera/state" }); this._error = null; }
    catch (e) { this._error = e.message || String(e); }
    this._render();
  }
  async _click(e) {
    const b = e.target.closest("[data-action]");
    if (!b) return;
    const a = b.dataset.action;
    if (a === "admin") return this._go("/tempera-admin");
    if (a === "boost" || a === "cancel") {
      b.disabled = true;
      try { this._state = await this._hass.callWS({ type: "tempera/boost", room_id: b.dataset.room, cancel: a === "cancel" }); }
      catch (err) { this._error = err.message || String(err); }
      this._render();
    }
  }
  _render() {
    const s = this._state;
    let body = "";
    if (this._error) body += `<div class="banner err">${esc(this._error)}</div>`;
    if (!s) body += `<p class="muted">Loading…</p>`;
    else {
      const h = s.hub;
      body += h.mode === "active"
        ? `<div class="banner ok">Tempera is in control of rooms marked <b>Live</b>.</div>`
        : `<div class="banner">Observe mode: Tempera is watching and showing what it would do. It is not controlling your heating.</div>`;
      const t = h.today;
      body += `<div class="summary">
        <span>House: <b>${esc(h.context)}</b></span>
        <span>Boiler: <b>${h.boiler_would_fire ? "would fire" : "would be off"}</b>${h.actual_boiler_on == null ? "" : ` (actually ${h.actual_boiler_on ? "on" : "off"})`}</span>
        ${t ? `<span>Today: <b>${t.boiler_starts}</b> starts / <b>${Math.round(t.boiler_run_minutes)}</b> min (would), <b>${t.actual_boiler_starts}</b> / <b>${Math.round(t.actual_boiler_run_minutes)}</b> min (actual)</span>` : ""}
        ${h.litres_today != null ? `<span>Oil (est.): <b>${h.litres_today} L</b></span>` : ""}
      </div>`;
      if (h.suggestion) body += `<div class="banner warn">${esc(h.suggestion)}</div>`;
      if (!s.rooms.length) body += `<p class="muted">No rooms set up yet.${s.admin ? " Open Tempera Admin to add rooms." : ""}</p>`;
      body += `<div class="grid">${s.rooms.map((r) => this._card(r)).join("")}</div>`;
    }
    const admin = this._state?.admin ? `<button data-action="admin">Admin</button>` : "";
    this.shadowRoot.innerHTML = `<style>${STYLE}</style>${this._header("Tempera", admin)}<main>${body}</main>`;
    this._menu();
  }
  _card(r) {
    const boosting = !!r.boost_until;
    const mayBoost = (r.can || []).includes("boost");
    const status = r.demand
      ? `<span class="flame">Heating</span> <span class="muted">valve ${r.valve_pct ?? 0}%</span>`
      : `<span class="muted">Idle</span>`;
    return `<div class="card">
      <h2>${esc(r.name)} <span class="chip ${esc(r.mode)}">${esc((r.mode === "setpoint" && r.level) || r.mode || "–")}</span></h2>
      <div class="temp">${fmtTemp(r.current)}<small>→ ${fmtTemp(r.setpoint)}</small></div>
      <div class="status">${status} <span class="chip ${r.room_mode === "active" ? "live" : "observe"}">${r.room_mode === "active" ? "Live" : "Observe"}</span></div>
      <div class="muted">${esc(r.message || "")}</div>
      ${r.safety ? `<div class="muted" style="color:var(--warning-color)">${esc(r.safety)}</div>` : ""}
      <div class="row">${!mayBoost ? "" : boosting
        ? `<button class="btn secondary" data-action="cancel" data-room="${esc(r.id)}">Cancel boost (until ${fmtTime(r.boost_until)})</button>`
        : `<button class="btn" data-action="boost" data-room="${esc(r.id)}">Boost 2h</button>`}</div>
    </div>`;
  }
}

// ------------------------------------------------------------------ admin panel

const TABS = [["rooms", "Rooms"], ["hub", "Hub & boiler"], ["temps", "Temperatures"], ["log", "Log"], ["stats", "Stats"], ["access", "Access"]];

class TemperaAdminPanel extends Base {
  constructor() {
    super();
    this.tab = "rooms";
    this.sel = 0;
    this.cfg = null;
    this.orig = "";
    this.entities = [];
    this.adminUsers = [];
    this.users = null;
    this.perms = null;
    this.events = null;
    this.rollups = null;
    this.logRoom = "";
    this.msg = null;
    this.denied = false;
    this.busy = false;
  }
  set hass(h) {
    const first = !this._hass;
    this._hass = h;
    if (first) this._start();
  }
  disconnectedCallback() { this._hass = null; }

  async _start() {
    const root = this.shadowRoot;
    root.addEventListener("click", (e) => this._click(e));
    root.addEventListener("input", (e) => this._input(e));
    root.addEventListener("change", (e) => this._input(e));
    root.addEventListener("focusin", (e) => { if (e.target.dataset?.search) this._search(e.target); });
    await this._loadConfig();
  }
  async _ws(msg) { return this._hass.callWS(msg); }

  async _loadConfig() {
    try {
      const r = await this._ws({ type: "tempera/get_config" });
      this.cfg = r.config;
      this.orig = JSON.stringify(normalise(r.config));
      this.rev = r.rev;
      this.entities = r.entities.map((e) => (typeof e === "string" ? { id: e, name: "" } : e));
      this.adminUsers = r.admin_users;
      this.denied = false;
      (this.cfg.params ||= {}).bank_holiday_follows ||= "sun";
      this.orig = JSON.stringify(normalise(this.cfg));
      if (this.sel >= this.cfg.rooms.length) this.sel = 0;
    } catch (e) {
      if ((e.code || "") === "unauthorized" || /admin access/i.test(e.message || "")) this.denied = true;
      else this.msg = { kind: "err", text: e.message || String(e) };
    }
    this._render();
  }

  get dirty() { return this.cfg && JSON.stringify(normalise(this.cfg)) !== this.orig; }

  // ---- events

  _input(e) {
    const el = e.target;
    // "change" fires as the box loses focus: rebuilding the results then would swallow the tap on one.
    if (el.dataset?.search) return e.type === "input" ? this._search(el) : undefined;
    if (el.dataset?.perm) return this._permInput(el);
    if (!el.dataset || !el.dataset.path) return;
    if (el.value !== "__temp") setPath(this.cfg, el.dataset.path, readValue(el));
    const save = this.shadowRoot.querySelector('[data-action="save"]');
    if (save) save.disabled = !this.dirty;
    // These change what else is on the page.
    if (e.type === "change" && /bank_holiday_follows$/.test(el.dataset.path)) this._render();
    if (e.type === "change" && el.dataset.target) {
      if (el.value === "__temp") setPath(this.cfg, el.dataset.path, 18);
      this._render();
    }
  }

  async _click(e) {
    const b = e.target.closest("[data-action]");
    if (!b || b.disabled) return;
    const a = b.dataset.action;
    const room = this.cfg?.rooms?.[this.sel];
    const d = b.dataset;
    switch (a) {
      case "tab": this.tab = d.tab; this.msg = null; if (d.tab === "log") await this._loadLog(); if (d.tab === "stats") await this._loadStats(); if (d.tab === "access") await this._loadUsers(); break;
      case "home": return this._go("/tempera");
      case "select": this.sel = Number(d.idx); break;
      case "save": return this._save(false);
      case "discover": return this._discover();
      case "addroom": {
        const name = prompt("Room name?");
        if (!name) return;
        const id = slugify(name);
        if (this.cfg.rooms.some((r) => r.id === id)) { this.msg = { kind: "err", text: "A room with that name exists." }; break; }
        this.cfg.rooms.push({ id, name, area_id: null, mode: "observe", trvs: [], temp_source: { kind: "needs_sensor", entities: [] }, windows: [], ranges: {}, tolerance_lower: 0.3, tolerance_upper: 0, minutes_per_degree: 25, valve_policy: "decisive", call_open_pct: 100, min_open_pct: 30, min_open_trvs: 1 });
        this.sel = this.cfg.rooms.length - 1;
        break;
      }
      case "delroom": if (confirm(`Delete ${room.name}? This is saved when you press Save.`)) { this.cfg.rooms.splice(this.sel, 1); this.sel = 0; } break;
      case "addtrv": (room.trvs ||= []).push({ climate: "", opening_number: "", closing_number: "" }); break;
      case "deltrv": room.trvs.splice(Number(d.idx), 1); break;
      case "addrange": ((room.ranges ||= {})[d.day] ||= []).push(["07:00", "08:00", "comfort"]); break;
      case "delrange": room.ranges[d.day].splice(Number(d.idx), 1); break;
      case "copyrange": {
        const targets = { all: DAYS.slice(0, 7), week: DAYS.slice(0, 5), weekend: ["sat", "sun"] }[d.to];
        const source = JSON.stringify(room.ranges?.[d.day] || []);
        for (const day of targets) if (day !== d.day) (room.ranges ||= {})[day] = JSON.parse(source);
        break;
      }
      case "pick": {
        const current = getPath(this.cfg, d.path);
        setPath(this.cfg, d.path, d.multi ? [...(current || []), d.id] : d.id);
        const kind = room && d.path.endsWith("temp_source.entities") && room.temp_source.kind === "needs_sensor";
        if (kind) room.temp_source.kind = d.id.startsWith("climate.") ? "trv" : "thermometer";
        break;
      }
      case "unpick": {
        const current = getPath(this.cfg, d.path);
        setPath(this.cfg, d.path, d.multi ? current.filter((x) => x !== d.id) : "");
        break;
      }
      case "stay-on": room.stay_rule = { anchor: new Date().toISOString().slice(0, 10), period_days: 14 }; break;
      case "stay-off": delete room.stay_rule; break;
      case "goactive": if (confirm("Switch the whole hub to ACTIVE? Tempera will then be allowed to control the boiler and any room marked Live. Save to apply.")) this.cfg.hub.mode = "active"; break;
      case "goobserve": this.cfg.hub.mode = "observe"; break;
      case "reloadlog": await this._loadLog(); break;
      case "addmode": {
        const name = (prompt("Mode name?") || "").trim();
        if (!name) return;
        const temps = ((this.cfg.params ||= {}).house_temps ||= {});
        const error = newModeError(name, Object.keys(temps));
        if (error) { this.msg = { kind: "err", text: error }; break; }
        temps[name] = { home: 18, away: 15, holiday: 12 };
        this.msg = null;
        break;
      }
      case "delmode": {
        const used = roomsUsing(this.cfg, d.name);
        if (used.length) { this.msg = { kind: "err", text: `${d.name} is used by ${used.join(", ")}. Change those times first.` }; break; }
        delete this.cfg.params.house_temps[d.name];
        for (const r of this.cfg.rooms) delete r.temp_overrides?.[d.name];
        this.msg = null;
        break;
      }
      case "addgroup": {
        const name = (prompt("Group name?") || "").trim();
        if (name) this.perms.groups[name] ||= [];
        break;
      }
      case "delgroup":
        delete this.perms.groups[d.name];
        this.perms.grants = this.perms.grants.filter((g) => g.who !== `group:${d.name}`);
        break;
      case "addgrant": this.perms.grants.push({ who: "everyone", rooms: "all", can: [] }); break;
      case "delgrant": this.perms.grants.splice(Number(d.idx), 1); break;
      case "saveperms":
        try { await this._ws({ type: "tempera/set_permissions", permissions: this.perms }); this.msg = { kind: "ok", text: "Card permissions saved." }; }
        catch (err) { this.msg = { kind: "err", text: err.message || String(err) }; }
        break;
      case "togglegrant": return this._toggleGrant(d.user, b.checked ?? true);
      default: return;
    }
    this._render();
  }

  async _save(confirmActive) {
    this.busy = true;
    this._render();
    try {
      await this._ws({ type: "tempera/save_config", config: normalise(this.cfg), confirm_active: confirmActive, ...(this.rev == null ? {} : { rev: this.rev }) });
      this.msg = { kind: "ok", text: "Saved. Tempera is reloading with the new settings…" };
      this.busy = false;
      this._render();
      setTimeout(() => this._loadConfig(), 2500);
      return;
    } catch (e) {
      if (e.code === "confirm_required") {
        if (confirm("This change lets Tempera CONTROL your heating (boiler and/or TRVs). Are you sure?")) return this._save(true);
        this.msg = { kind: "warn", text: "Not saved." };
      } else this.msg = { kind: "err", text: e.message || String(e) };
    }
    this.busy = false;
    this._render();
  }

  async _discover() {
    this.busy = true; this._render();
    try {
      const r = await this._ws({ type: "tempera/discover", include_unsuggested: confirm("Also list areas that only have a thermometer (no TRV)?") });
      this.msg = { kind: "ok", text: `Added ${r.added.length} room(s): ${r.added.join(", ") || "none new"}.${r.warnings.length ? " Warnings: " + r.warnings.join("; ") : ""}` };
      this.busy = false; this._render();
      setTimeout(() => this._loadConfig(), 2500);
      return;
    } catch (e) { this.msg = { kind: "err", text: e.message || String(e) }; }
    this.busy = false; this._render();
  }

  async _loadLog() {
    try { this.events = await this._ws({ type: "tempera/events", limit: 150, ...(this.logRoom ? { room: this.logRoom } : {}) }); }
    catch (e) { this.msg = { kind: "err", text: e.message || String(e) }; }
  }
  async _loadStats() {
    try { this.rollups = await this._ws({ type: "tempera/rollups", days: 14 }); }
    catch (e) { this.msg = { kind: "err", text: e.message || String(e) }; }
  }
  async _loadUsers() {
    try {
      this.users = await this._ws({ type: "tempera/users" });
      this.perms = await this._ws({ type: "tempera/get_permissions" });
    }
    catch (e) { this.users = []; this.msg = { kind: "warn", text: "Only Home Assistant administrators can change who has access." }; }
  }
  async _toggleGrant(userId, on) {
    const set = new Set(this.adminUsers);
    on ? set.add(userId) : set.delete(userId);
    try {
      await this._ws({ type: "tempera/set_admin_users", users: [...set] });
      this.adminUsers = [...set];
      this.msg = { kind: "ok", text: "Access updated." };
    } catch (e) { this.msg = { kind: "err", text: e.message || String(e) }; }
    this._render();
  }

  _permInput(el) {
    const { perm, idx, value, name } = el.dataset;
    const toggle = (list, v) => (el.checked ? [...new Set([...list, v])] : list.filter((x) => x !== v));
    const grant = this.perms.grants[Number(idx)];
    if (perm === "member") this.perms.groups[name] = toggle(this.perms.groups[name], value);
    else if (perm === "who") grant.who = el.value;
    else if (perm === "can") grant.can = toggle(grant.can, value);
    else if (perm === "allrooms") { grant.rooms = el.checked ? "all" : []; this._render(); }
    else if (perm === "room") grant.rooms = toggle(grant.rooms, value);
  }

  _permissions() {
    if (!this.users?.length || !this.perms) return "";
    const box = (attrs, on, text) => `<label class="f check"><input type="checkbox" ${attrs} ${on ? "checked" : ""}><span>${esc(text)}</span></label>`;
    const people = this.users.filter((u) => !u.is_admin);
    const groups = Object.entries(this.perms.groups).map(([name, members]) => `<div style="margin-bottom:10px">
      <b>${esc(name)}</b> <button class="btn small danger" data-action="delgroup" data-name="${esc(name)}">Delete group</button>
      <div class="fields">${people.map((u) => box(`data-perm="member" data-name="${esc(name)}" data-value="${esc(u.id)}"`, members.includes(u.id), u.name)).join("")}</div></div>`).join("");
    const whos = [["everyone", "Everyone"], ...Object.keys(this.perms.groups).map((n) => [`group:${n}`, `Group: ${n}`]), ...people.map((u) => [`user:${u.id}`, u.name])];
    const cans = [["boost", "Boost"], ["temporary", "Set a temperature for a while"], ["levels", "Comfort and eco temperatures"], ["times", "Times"]];
    const grants = this.perms.grants.map((g, i) => `<div style="border-top:1px solid var(--divider-color);padding:10px 0">
      <div class="row" style="margin:0 0 8px"><select data-perm="who" data-idx="${i}" style="width:auto">${whos.map(([v, t]) => `<option value="${esc(v)}" ${v === g.who ? "selected" : ""}>${esc(t)}</option>`).join("")}</select>
        <button class="btn small danger" data-action="delgrant" data-idx="${i}">Remove</button></div>
      <div class="muted">May change</div><div class="fields">${cans.map(([k, t]) => box(`data-perm="can" data-idx="${i}" data-value="${k}"`, g.can.includes(k), t)).join("")}</div>
      <div class="muted">In</div><div class="fields">${box(`data-perm="allrooms" data-idx="${i}"`, g.rooms === "all", "All rooms")}
        ${g.rooms === "all" ? "" : this.cfg.rooms.map((r) => box(`data-perm="room" data-idx="${i}" data-value="${esc(r.id)}"`, g.rooms.includes(r.id), r.name)).join("")}</div></div>`).join("");
    return `<div class="card" style="margin-top:14px"><h2>What people can change on the cards</h2>
      <p class="muted">Each line adds permissions. Administrators can always change everything. Room temperature limits are set on each room's Basics.</p>
      <h3>Groups</h3>${groups}<button class="btn small secondary" data-action="addgroup">Add group</button>
      <h3>Permissions</h3>${grants}
      <div class="row"><button class="btn small secondary" data-action="addgrant">Add permission</button><button class="btn" data-action="saveperms">Save permissions</button></div></div>`;
  }

  // ---- field builders

  _f(label, path, { type = "text", step, hint, ph, options } = {}) {
    const v = getPath(this.cfg, path);
    const attrs = `data-path="${esc(path)}" data-type="${type}"`;
    if (type === "bool") {
      return `<label class="f check"><input type="checkbox" ${attrs} ${v ? "checked" : ""}><span>${esc(label)}</span></label>`;
    }
    if (type === "select") {
      return `<label class="f"><span>${esc(label)}</span><select ${attrs}>${options.map((o) => (Array.isArray(o) ? o : [o, o])).map(([o, text]) => `<option value="${esc(o)}" ${o === (v ?? "") ? "selected" : ""}>${esc(text)}</option>`).join("")}</select>${hint ? `<small>${esc(hint)}</small>` : ""}</label>`;
    }
    const shown = type === "list" ? (v || []).join(", ") : (v ?? "");
    const inputType = type === "number" ? "number" : type === "time" ? "time" : type === "date" ? "date" : "text";
    return `<label class="f"><span>${esc(label)}</span><input ${attrs} type="${inputType}" value="${esc(shown)}" ${step ? `step="${step}"` : ""} ${ph ? `placeholder="${esc(ph)}"` : ""}>${hint ? `<small>${esc(hint)}</small>` : ""}</label>`;
  }

  /** A mode to pick, or "set temperature" with a number box. */
  _target(path, value) {
    const custom = value !== "" && !isNaN(Number(value));
    const names = modeNames(this.cfg).filter((m) => m !== "boost");
    const select = `<select data-type="text" data-target="1" data-path="${esc(path)}" style="width:auto">
      ${names.map((m) => `<option value="${esc(m)}" ${m === value ? "selected" : ""}>${esc(m)}</option>`).join("")}
      <option value="__temp" ${custom ? "selected" : ""}>Set temperature</option></select>`;
    return select + (custom ? `<input type="number" step="0.5" data-type="text" data-path="${esc(path)}" value="${esc(value)}">` : "");
  }

  _entity(id) { return this.entities.find((e) => e.id === id); }

  /** A searchable entity picker. `multi` keeps a list, otherwise one id. */
  _pick(label, path, domains, { multi = false, deviceClass = "", hint } = {}) {
    const value = getPath(this.cfg, path);
    const ids = multi ? value || [] : value ? [value] : [];
    const data = `data-path="${esc(path)}" ${multi ? `data-multi="1"` : ""}`;
    const picked = ids.map((id) => {
      const e = this._entity(id);
      return `<div class="picked"><span>${esc(e ? e.name || id : "Not found in Home Assistant")}<small>${esc(id)}</small></span>
        <button data-action="unpick" ${data} data-id="${esc(id)}" title="Remove">×</button></div>`;
    }).join("");
    const search = multi || !ids.length
      ? `<input type="search" autocomplete="off" data-search="${esc(path)}" ${multi ? `data-multi="1"` : ""} data-domains="${domains.join(",")}" data-class="${deviceClass}" placeholder="Search by name or entity id"><div class="results"></div>`
      : "";
    return `<div class="f"><span>${esc(label)}</span>${picked}${search}${hint ? `<small>${esc(hint)}</small>` : ""}</div>`;
  }

  _search(input) {
    for (const box of this.shadowRoot.querySelectorAll(".results")) box.innerHTML = "";
    const { search: path, domains, class: deviceClass, multi } = input.dataset;
    const current = getPath(this.cfg, path);
    const found = matchEntities(this.entities, input.value, domains.split(","), { deviceClass, exclude: multi ? current || [] : [] });
    input.nextElementSibling.innerHTML = found.map((e) => `<button data-action="pick" data-path="${esc(path)}" ${multi ? `data-multi="1"` : ""} data-id="${esc(e.id)}">${esc(e.name || e.id)}<small>${esc(e.id)}</small></button>`).join("")
      || `<small>Nothing matches.</small>`;
  }

  // ---- render

  _render() {
    if (!this._hass) return;
    let body;
    if (this.denied) {
      body = `<div class="banner err">You do not have access to Tempera Admin. Ask a Home Assistant administrator to add you under Tempera Admin → Access.</div>`;
    } else if (!this.cfg) {
      body = this.msg ? `<div class="banner err">${esc(this.msg.text)}</div>` : `<p class="muted">Loading…</p>`;
    } else {
      const tabs = `<div class="tabs">${TABS.map(([k, l]) => `<button data-action="tab" data-tab="${k}" class="${this.tab === k ? "active" : ""}">${l}</button>`).join("")}</div>`;
      const msg = this.msg ? `<div class="banner ${this.msg.kind === "ok" ? "ok" : this.msg.kind === "err" ? "err" : "warn"}">${esc(this.msg.text)}</div>` : "";
      const live = this.cfg.hub.mode === "active" ? `<div class="banner warn">Hub is ACTIVE: Tempera may control the boiler and rooms marked Live.</div>` : "";
      body = msg + live + tabs + this[`_tab_${this.tab}`]();
    }
    const saveBtn = this.cfg ? `<button data-action="save" ${this.dirty && !this.busy ? "" : "disabled"}>${this.busy ? "Working…" : "Save"}</button>` : "";
    const keyOf = (el) => `${this.tab}/${this.sel}/${el.firstElementChild.textContent.replace(/\s*\(\d+\)$/, "")}`;
    this.open ||= new Map();
    for (const el of this.shadowRoot.querySelectorAll?.("main details") || []) if (el.dataset.key) this.open.set(el.dataset.key, el.open);
    this.shadowRoot.innerHTML = `<style>${STYLE}</style>${this._header("Tempera Admin", `<button data-action="home">Rooms view</button>${saveBtn}`)}<main>${body}</main>`;
    for (const el of this.shadowRoot.querySelectorAll?.("main details") || []) {
      el.dataset.key = keyOf(el);
      if (this.open.has(el.dataset.key)) el.open = this.open.get(el.dataset.key);
    }
    this._menu();
  }

  _tab_rooms() {
    const rooms = this.cfg.rooms;
    const list = `<div class="roomlist">
      ${rooms.map((r, i) => `<div class="item ${i === this.sel ? "sel" : ""}" data-action="select" data-idx="${i}"><span>${esc(r.name)}</span><span class="chip ${r.mode === "active" ? "live" : "observe"}">${r.mode === "active" ? "Live" : "Observe"}</span></div>`).join("") || `<p class="muted">No rooms yet.</p>`}
      <div class="row"><button class="btn small" data-action="discover">Discover rooms</button><button class="btn small secondary" data-action="addroom">Add room</button></div>
    </div>`;
    const room = rooms[this.sel];
    return `<div class="split">${list}<div>${room ? this._room_editor(room, this.sel) : `<p class="muted">Select a room, or press Discover rooms to find them from your areas.</p>`}</div></div>`;
  }

  _room_editor(r, i) {
    const p = (k) => `rooms.${i}.${k}`;
    const trvs = (r.trvs || []).map((t, j) => `<div class="fields" style="margin-bottom:8px">
        ${this._pick("TRV (climate)", p(`trvs.${j}.climate`), ["climate"])}
        ${this._pick("Valve opening number", p(`trvs.${j}.opening_number`), ["number"])}
        ${this._pick("Valve closing number", p(`trvs.${j}.closing_number`), ["number"])}
        <div><button class="btn small danger" data-action="deltrv" data-idx="${j}">Remove</button></div></div>`).join("");
    const house = this.cfg.params?.bank_holiday_follows || "sun";
    const follows = r.bank_holiday_follows || house;
    const houseText = FOLLOW_OPTIONS.find(([v]) => v === house)[1];
    const dayRows = DAYS.filter((day) => day !== "bank_holiday" || follows === "own").map((day) => {
      const rows = r.ranges?.[day] || [];
      return `<div class="dayrow"><b>${DAY_LABEL[day]}</b><div>
        ${rows.map((w, j) => `<div class="win">
          <input type="time" data-type="text" data-path="${p(`ranges.${day}.${j}.0`)}" value="${esc(w[0])}"> to
          <input type="time" data-type="text" data-path="${p(`ranges.${day}.${j}.1`)}" value="${esc(w[1])}">
          at ${this._target(p(`ranges.${day}.${j}.2`), w[2])}
          <button class="btn small danger" data-action="delrange" data-day="${day}" data-idx="${j}">×</button></div>`).join("") || `<span class="muted">Base temperature all day</span>`}
        <div class="row"><button class="btn small secondary" data-action="addrange" data-day="${day}">Add time range</button>
          ${day !== "bank_holiday" ? `<button class="btn small secondary" data-action="copyrange" data-to="week" data-day="${day}">Copy to Mon–Fri</button>
          <button class="btn small secondary" data-action="copyrange" data-to="weekend" data-day="${day}">Copy to weekend</button>
          <button class="btn small secondary" data-action="copyrange" data-to="all" data-day="${day}">Copy to all days</button>` : ""}</div></div></div>`;
    }).join("");
    const ranges = `<div class="fields">
      <div class="f"><span>Base temperature (outside every range)</span><div class="win">${this._target(p("base"), r.base ?? "eco")}</div></div>
      ${this._f("Bank holidays use", p("bank_holiday_follows"), { type: "select", options: [["", `House setting (${houseText})`], ...FOLLOW_OPTIONS] })}
      </div>${dayRows}`;
    const stay = r.stay_rule
      ? `<div class="fields">${this._f("First day of a stay (a Saturday)", p("stay_rule.anchor"), { type: "date" })}${this._f("Repeats every (days)", p("stay_rule.period_days"), { type: "number" })}<div><button class="btn small secondary" data-action="stay-off">Remove stay rule</button></div></div>`
      : `<button class="btn small secondary" data-action="stay-on">Add alternating-weekend stay rule</button> <span class="muted">for a room used only some weekends</span>`;
    const limits = BUILT_IN.map((m) => `<tr><td>${m}</td>
        <td><input type="number" data-type="number" data-path="${p(`valve_limits.${m}.0`)}" value="${esc(r.valve_limits?.[m]?.[0] ?? "")}" placeholder="0" min="0" max="100"></td>
        <td><input type="number" data-type="number" data-path="${p(`valve_limits.${m}.1`)}" value="${esc(r.valve_limits?.[m]?.[1] ?? "")}" placeholder="100" min="0" max="100"></td></tr>`).join("");
    const ov = modeNames(this.cfg).map((m) => `<tr><td>${m}</td>${CONTEXTS.map((c) => `<td><input type="number" step="0.5" data-type="number" data-path="${p(`temp_overrides.${m}.${c}`)}" value="${esc(r.temp_overrides?.[m]?.[c] ?? "")}" placeholder="${esc(this.cfg.params?.house_temps?.[m]?.[c] ?? "")}"></td>`).join("")}</tr>`).join("");
    return `
    <div class="row" style="justify-content:space-between;margin:0 0 10px"><h3 style="margin:0">${esc(r.name)}</h3><button class="btn small danger" data-action="delroom">Delete room</button></div>
    <details open><summary>Basics</summary><div class="body"><div class="fields">
      ${this._f("Name", p("name"))}
      ${this._f("Mode", p("mode"), { type: "select", options: ["observe", "active"], hint: "Observe = watch only. Active = Tempera controls this room (needs hub Active too)." })}
      ${this._f("Area", p("area_id"), { hint: "From Home Assistant areas" })}
      ${this._f("Lowest temperature people can choose (°C)", p("min_temp"), { type: "number", step: "0.5", hint: "Blank = no limit. Away and holiday setbacks can still go lower" })}
      ${this._f("Highest temperature (°C)", p("max_temp"), { type: "number", step: "0.5", hint: "Blank = no limit. Also caps boost" })}
    </div></div></details>
    <details open><summary>Temperature source</summary><div class="body"><div class="fields">
      ${this._f("Source", p("temp_source.kind"), { type: "select", options: ["thermometer", "trv", "needs_sensor"], hint: "Thermometer in the room if there is one, else the TRV reading" })}
      ${this._pick("Sensors / TRVs to read", p("temp_source.entities"), ["sensor", "climate"], { multi: true, deviceClass: "temperature" })}
      ${this._pick("Window / door sensors", p("windows"), ["binary_sensor", "input_boolean"], { multi: true, hint: "Optional" })}
    </div></div></details>
    <details><summary>TRVs (${(r.trvs || []).length})</summary><div class="body">${trvs || `<p class="muted">No TRVs: this room asks the boiler for heat directly.</p>`}<button class="btn small secondary" data-action="addtrv">Add TRV</button></div></details>
    <details open><summary>Times and temperatures</summary><div class="body"><p class="muted">Times are when the room should be at that temperature: Tempera starts early to get there and can ease off early before a drop. Between ranges the room sits at its base temperature.</p>${ranges}</div></details>
    <details><summary>Presence and rules</summary><div class="body"><div class="fields">
      ${this._pick("Follow these people / sensors", p("presence.sources"), ["person", "device_tracker", "binary_sensor", "input_boolean", "sensor"], { multi: true, hint: "Home, on, or a number above 0 counts as here. Empty = follow the times only" })}
      ${this._f("Match", p("presence.match"), { type: "select", options: ["any", "all"] })}
      ${this._f("Count as here after (min)", p("presence_on_delay_min"), { type: "number", step: "1", ph: "0" })}
      ${this._f("Still count as here after leaving (min)", p("presence_off_delay_min"), { type: "number", step: "1", ph: "0" })}
      ${this._f("When nobody it follows is home", p("unoccupied_mode"), { type: "select", options: ["eco", "frost"] })}
      ${this._f("Eco after a long absence or on holiday (°C)", p("long_absence_temp"), { type: "number", step: "0.5", hint: "Blank = no change" })}
    </div><h3>Stay rule</h3>${stay}</div></details>
    <details><summary>Comfort tuning</summary><div class="body"><div class="fields">
      ${this._f("Minutes per degree (preheat)", p("minutes_per_degree"), { type: "number", step: "1" })}
      ${this._f("Dead time before radiators warm (min)", p("dead_time_minutes"), { type: "number", step: "1", ph: "0" })}
      ${this._f("Lower tolerance (°C)", p("tolerance_lower"), { type: "number", step: "0.1", hint: "Call for heat when this far below target (0.3 works in any weather)" })}
      ${this._f("Upper tolerance (°C)", p("tolerance_upper"), { type: "number", step: "0.1", hint: "Keep heating until target plus this" })}
      ${this._f("Valves while calling", p("valve_policy"), { type: "select", options: ["decisive", "proportional"], hint: "Decisive: open wide when cold, shut when warm" })}
      ${this._f("Open to (%) while calling", p("call_open_pct"), { type: "number", step: "5", hint: "Decisive policy" })}
      ${this._f("Never open less than (%)", p("min_open_pct"), { type: "number", step: "5", hint: "No dribble openings while calling" })}
      ${this._f("TRVs that must be open to call the boiler", p("min_open_trvs"), { type: "number", step: "1", hint: "0 = all of them in this room" })}
      ${this._f("Early stop margin (°C)", p("coast_margin"), { type: "number", step: "0.1", hint: "Stop early when rising and within this of target" })}
      ${this._f("Trickle when others are heating", p("trickle_enabled"), { type: "bool" })}
      ${this._f("Window open delay (min)", p("window_open_delay_min"), { type: "number", step: "0.5" })}
      ${this._f("Window close delay (min)", p("window_close_delay_min"), { type: "number", step: "0.5" })}
      ${this._f("Sensor stale after (min)", p("stale_after_min"), { type: "number" })}
      ${this._f("Valve % if no temperature", p("default_on_percent"), { type: "number" })}
    </div></div></details>
    <details><summary>Valve control</summary><div class="body"><div class="fields">
      ${this._f("TPI internal coefficient", p("coef_int"), { type: "number", step: "0.01" })}
      ${this._f("TPI external coefficient", p("coef_ext"), { type: "number", step: "0.01" })}
    </div><h3>Valve % limits when open (blank = none)</h3>
    <table><tr><th>Mode</th><th>Min %</th><th>Max %</th></tr>${limits}</table></div></details>
    <details><summary>Temperature overrides for this room</summary><div class="body"><p class="muted">Blank = use the house temperature (shown faintly).</p>
    <table><tr><th></th>${CONTEXTS.map((c) => `<th>${c}</th>`).join("")}</tr>${ov}</table></div></details>`;
  }

  _tab_hub() {
    const h = (k) => `hub.${k}`;
    const active = this.cfg.hub.mode === "active";
    return `
    <details open><summary>Control mode</summary><div class="body">
      <p>Hub mode is <b>${esc(this.cfg.hub.mode)}</b>. ${active ? "Tempera may control the boiler and any room marked Live." : "Tempera only watches and records what it would do."}</p>
      ${active ? `<button class="btn" data-action="goobserve">Switch hub to Observe</button>` : `<button class="btn danger" data-action="goactive">Switch hub to Active…</button>`}
      <p class="muted">Changes take effect when you press Save. Going Active asks you to confirm again.</p></div></details>
    <details open><summary>Where Tempera reads from</summary><div class="body"><div class="fields">
      ${this._pick("Outdoor temperature sensor", h("outdoor_entity"), ["sensor", "input_number"], { deviceClass: "temperature" })}
      ${this._pick("Workday sensor", h("workday_entity"), ["binary_sensor"], { hint: "Tells Tempera which weekdays are bank holidays" })}
      ${this._f("Bank holidays use", "params.bank_holiday_follows", { type: "select", options: FOLLOW_OPTIONS })}
      ${this._pick("Anyone home", h("anyone_home_entity"), ["binary_sensor", "input_boolean"], { hint: "Off = house is Away" })}
      ${this._pick("Long absence", h("long_absence_entity"), ["binary_sensor", "input_boolean"], { hint: "Optional: on = nobody has been home for a long time" })}
      ${this._pick("Holiday mode", h("holiday_entity"), ["input_boolean", "binary_sensor"], { hint: "On = house is on Holiday" })}
      ${this._f("Burner litres per hour", h("oil_litres_per_hour"), { type: "number", step: "0.1", hint: "For the oil estimate" })}
      ${this._f("Ignore integrations (platforms)", h("ignore_platforms"), { type: "list", hint: "Their entities are never offered as TRVs or thermometers" })}
      ${this._f("Keep raw events (days)", h("event_retention_days"), { type: "number" })}
    </div></div></details>
    <details open><summary>Boiler</summary><div class="body"><div class="fields">
      ${this._pick("Boiler switch", "boiler.switch_entity", ["switch", "input_boolean"], { hint: "Leave empty to run in shadow only" })}
      ${this._f("Rooms needed to fire", "boiler.activation_threshold", { type: "number" })}
      ${this._f("Start delay (s)", "boiler.start_delay_s", { type: "number" })}
      ${this._f("Minimum run (min)", "boiler.min_run_min", { type: "number", hint: "Short-cycle protection" })}
      ${this._f("Minimum gap between runs (min)", "boiler.min_gap_min", { type: "number", hint: "Short-cycle protection" })}
      ${this._f("Keep-alive resend (s)", "boiler.keep_alive_s", { type: "number" })}
      ${this._f("Heartbeat timeout (s)", "boiler.heartbeat_timeout_s", { type: "number" })}
      ${this._f("Valve % open before a room can call", "boiler.min_valve_pct", { type: "number" })}
      ${this._f("Short run is under (min)", "boiler.short_run_min", { type: "number" })}
    </div></div></details>
    <details><summary>Heating behaviour</summary><div class="body"><div class="fields">
      ${this._f("Evening coast: stop this many min before a drop", "params.coast_minutes", { type: "number" })}
      ${this._f("…only when outdoor is at least (°C)", "params.coast_outdoor_temp", { type: "number", step: "0.5" })}
      ${this._f("Trickle target (°C)", "params.trickle_target", { type: "number", step: "0.5" })}
      ${this._f("Trickle starts this many min before a rise", "params.trickle_lead_minutes", { type: "number" })}
      ${this._f("Trickle hysteresis (°C)", "params.trickle_hysteresis", { type: "number", step: "0.1" })}
      ${this._f("Preheat cap (min)", "params.preheat_cap_minutes", { type: "number" })}
      ${this._f("Preheat looks ahead (min)", "params.preheat_horizon_minutes", { type: "number" })}
      ${this._f("Cold below (°C)", "params.cold_outdoor_below", { type: "number", step: "0.5" })}
      ${this._f("Preheat multiplier when cold", "params.cold_multiplier", { type: "number", step: "0.1" })}
      ${this._f("Boost holds for (min)", "params.boost_hold_minutes", { type: "number" })}
      ${this._f("No comfort heating when outdoor ≥ comfort minus (°C)", "params.cutout_margin", { type: "number", step: "0.5" })}
      ${this._f("Skip preheat if forecast high ≥ (°C)", "params.forecast_skip_preheat_high", { type: "number", step: "0.5", hint: "Optional; needs a forecast source (not wired yet)" })}
    </div></div></details>
    <details><summary>TRV commands</summary><div class="body"><div class="fields">
      ${this._f("Resend every (s)", "driver.resend_seconds", { type: "number" })}
      ${this._f("Setpoint tolerance (°C)", "driver.setpoint_tolerance", { type: "number", step: "0.1" })}
      ${this._f("TRV setpoint strategy", "driver.setpoint_strategy", { type: "select", options: ["room_setpoint", "max_when_demand"], hint: "room_setpoint matches a typical existing setup" })}
    </div></div></details>`;
  }

  _tab_temps() {
    const rows = modeNames(this.cfg).map((m) => `<tr><td><b>${esc(m)}</b>${MODES.includes(m) ? "" : ` <button class="btn small danger" data-action="delmode" data-name="${esc(m)}" title="Delete mode">×</button>`}</td>${CONTEXTS.map((c) => `<td><input type="number" step="0.5" data-type="number" data-path="params.house_temps.${m}.${c}" value="${esc(getPath(this.cfg, `params.house_temps.${m}.${c}`) ?? "")}"></td>`).join("")}</tr>`).join("");
    return `<div class="card"><h2>House temperatures (°C)</h2>
      <p class="muted">Home = someone is home. Away = everyone is out. Holiday = holiday mode is on. Each room can override any cell from its own page.</p>
      <table><tr><th></th>${CONTEXTS.map((c) => `<th>${c}</th>`).join("")}</tr>${rows}</table>
      <div class="row"><button class="btn small" data-action="addmode">Create mode</button></div>
      <p class="muted">A mode you create can be picked for any time range. Save to apply.</p></div>`;
  }

  _tab_log() {
    const opts = `<option value="">All rooms</option>${this.cfg.rooms.map((r) => `<option value="${esc(r.id)}" ${r.id === this.logRoom ? "selected" : ""}>${esc(r.name)}</option>`).join("")}`;
    const rows = (this.events || []).map((e) => `<tr><td>${esc(fmtDateTime(e.ts))}</td><td><span class="chip">${esc(e.kind)}</span></td><td>${esc(e.room || "")}</td>
      <td class="evmsg">${esc(e.message)}${Object.keys(e.data || {}).length ? `<details><summary class="muted">numbers</summary><pre>${esc(JSON.stringify(e.data, null, 2))}</pre></details>` : ""}</td></tr>`).join("");
    return `<div class="row" style="margin:0 0 10px"><select id="logroom" style="width:auto" data-path="__logroom" data-type="text">${opts}</select><button class="btn small" data-action="reloadlog">Refresh</button></div>
      <div class="card"><table><tr><th>Time</th><th>Type</th><th>Room</th><th>What happened</th></tr>${rows || `<tr><td colspan="4" class="muted">No events yet.</td></tr>`}</table></div>`;
  }

  _tab_stats() {
    const days = this.rollups || [];
    const lph = this.cfg.hub.oil_litres_per_hour;
    const sum = (k) => days.reduce((a, d) => a + (d[k] || 0), 0);
    const row = (d) => `<tr><td>${esc(d.date)}</td><td class="num">${d.boiler_starts}</td><td class="num">${Math.round(d.boiler_run_minutes)}</td><td class="num">${d.short_cycles}</td>
      <td class="num">${d.actual_boiler_starts}</td><td class="num">${Math.round(d.actual_boiler_run_minutes)}</td><td class="num">${d.actual_short_cycles}</td>
      <td class="num">${lph ? ((d.actual_boiler_run_minutes / 60) * lph).toFixed(1) : "–"}</td></tr>`;
    const roomMin = {};
    for (const d of days) for (const [r, m] of Object.entries(d.room_demand_minutes || {})) roomMin[r] = (roomMin[r] || 0) + m;
    const name = (id) => this.cfg.rooms.find((r) => r.id === id)?.name || id;
    return `<div class="card"><h2>Boiler, last ${days.length} days</h2>
      <p class="muted">"Would" is what Tempera's own logic would have done. "Actual" is what the real boiler switch did. Oil is an estimate from actual run time${lph ? "" : " (set burner litres per hour on the Hub tab)"}.</p>
      <table><tr><th>Date</th><th class="num">Would: starts</th><th class="num">run min</th><th class="num">short</th><th class="num">Actual: starts</th><th class="num">run min</th><th class="num">short</th><th class="num">Oil L (est.)</th></tr>
      ${days.map(row).join("") || `<tr><td colspan="8" class="muted">No data yet.</td></tr>`}
      ${days.length ? `<tr><th>Total</th><th class="num">${sum("boiler_starts")}</th><th class="num">${Math.round(sum("boiler_run_minutes"))}</th><th class="num">${sum("short_cycles")}</th><th class="num">${sum("actual_boiler_starts")}</th><th class="num">${Math.round(sum("actual_boiler_run_minutes"))}</th><th class="num">${sum("actual_short_cycles")}</th><th class="num">${lph ? ((sum("actual_boiler_run_minutes") / 60) * lph).toFixed(1) : "–"}</th></tr>` : ""}</table></div>
      <div class="card" style="margin-top:14px"><h2>Minutes each room asked for heat</h2>
      <table><tr><th>Room</th><th class="num">Minutes</th></tr>${Object.entries(roomMin).sort((a, b) => b[1] - a[1]).map(([r, m]) => `<tr><td>${esc(name(r))}</td><td class="num">${Math.round(m)}</td></tr>`).join("") || `<tr><td colspan="2" class="muted">No data yet.</td></tr>`}</table></div>`;
  }

  _tab_access() {
    return this._tab_admins() + this._permissions();
  }

  _tab_admins() {
    const isAdmin = !!this._hass?.user?.is_admin;
    const users = this.users;
    return `<div class="card"><h2>Who can open Tempera Admin</h2>
      <p class="muted">Home Assistant administrators always can. Tick other people to give them access. This is enforced by Tempera on the server, not just hidden in the menu.</p>
      ${!isAdmin ? `<p class="muted">Only Home Assistant administrators can change this.</p>` : ""}
      <table>${(users || []).map((u) => `<tr><td>${esc(u.name)}</td><td>${u.is_admin ? `<span class="muted">Administrator (always)</span>` : `<input type="checkbox" data-action="togglegrant" data-user="${esc(u.id)}" ${this.adminUsers.includes(u.id) ? "checked" : ""} ${isAdmin ? "" : "disabled"}>`}</td></tr>`).join("") || `<tr><td class="muted">${users ? "No users." : "Loading…"}</td></tr>`}</table></div>`;
  }
}

// log room filter: handled outside the draft config
const origInput = TemperaAdminPanel.prototype._input;
TemperaAdminPanel.prototype._input = function (e) {
  const el = e.target;
  if (el?.dataset?.path === "__logroom") {
    this.logRoom = el.value;
    this._loadLog().then(() => this._render());
    return;
  }
  return origInput.call(this, e);
};

// checkbox grants use data-action on change events, route them to _click
const origClick = TemperaAdminPanel.prototype._click;
TemperaAdminPanel.prototype._click = function (e) {
  const t = e.target;
  if (t?.dataset?.action === "togglegrant" && e.type === "click") return; // wait for the change event
  return origClick.call(this, e);
};
const origInput2 = TemperaAdminPanel.prototype._input;
TemperaAdminPanel.prototype._input = function (e) {
  const t = e.target;
  if (t?.dataset?.action === "togglegrant" && e.type === "change") return this._toggleGrant(t.dataset.user, t.checked);
  return origInput2.call(this, e);
};

if (!customElements.get("tempera-home-panel")) customElements.define("tempera-home-panel", TemperaHomePanel);
if (!customElements.get("tempera-admin-panel")) customElements.define("tempera-admin-panel", TemperaAdminPanel);
