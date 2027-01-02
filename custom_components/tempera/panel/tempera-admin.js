/* Schedule, Modes, Insights, Setup and the admin tabs of a room.
 * Edits are made to a draft of the stored settings and only take effect on Save.
 */
import { Base } from "./tempera-base.js?v=0.19.0";
import {
  CONTEXTS, DAY_MODES, FOLLOW_OPTIONS, MODES, PERMS, SHORT, STYLE, addDays, addRange, asRepeat, asWeek, clone, effective, esc,
  everyoneCan, fitsMode, fmtDateTime, getPath, groupOf, hhmm, inferDayMode, inherited, joinGroup, leaveGroup,
  matchEntities, modeContext, modeNames, moveRange, nearestType, newModeError, niceDay, normalise, ownValues, parseList,
  regroup, repeatSummary, roomsUsing, same, scheduleTypes, setEveryone, setPath, setShare, sharedKeys, slugify,
  stayLabel, toList, toRows, typeColour, typeTemp, upcomingStays,
  ROOM_TABS, groupEvents, helpPanel, typeLabel, houseMessage, HOUSE_ACTIONS, keepState, menuRow, subTabs, tip,
} from "./tempera-lib.js?v=0.19.0";
import { modeAction, modePage, modesPage, modeValue, write } from "./tempera-modes.js?v=0.19.0";
import { backLabel, copyDayFold, copySheet, overviewPage, scheduleAction, splitModeKey, todayIndex } from "./tempera-schedule.js?v=0.19.0";

const SHARE_LABEL = { times: "Times", temperatures: "Temperatures", presence: "Who is home", heating: "Heating behaviour" };
const ZOOMS = [["Whole day", 0, 1440], ["Morning", 240, 720], ["Evening", 900, 1440]];
const LEARNED = { minutes_per_degree: "Warm-up min per degree", mpd_per_outdoor_deg: "Extra for cold days", dead_time_minutes: "Delay before warming (min)", coast_margin: "Early stop margin (°C)", cooling_rate: "Cooling rate" };
const PLOT = 240, PAD = 8.7; // plot height, side padding in %

/** [key, label, type, step, hint] */
const ADVANCED = [
  ["Warm-up and accuracy", "heating", [
    ["minutes_per_degree", "Warm-up time per degree (min)", "number", 1],
    ["dead_time_minutes", "Delay before radiators warm (min)", "number", 1],
    ["tolerance_lower", "Start heating when below by (°C)", "number", 0.1],
    ["tolerance_upper", "Keep heating until above by (°C)", "number", 0.1],
    ["coast_margin", "Early stop margin (°C)", "number", 0.1, "Stop early when rising and within this of the target"],
    ["trickle_enabled", "Keep warm while other rooms heat", "bool"],
  ]],
  ["Valves and windows", "heating", [
    ["dial", "Turning the radiator's own dial", "select", ["follow", "ignore", "lock"], "Follow: the room holds it until the next change. Ignore: it is put back. Lock: also turns on the child lock"],
    ["valve_policy", "Valves while heating", "select", ["decisive", "proportional"], "Decisive: open wide when cold, shut when warm"],
    ["call_open_pct", "Valve opening while heating (%)", "number", 5],
    ["min_open_pct", "Never open less than (%)", "number", 5],
    ["min_open_trvs", "Valves that must be open to call the boiler", "number", 1, "0 means all of them"],
    ["window_open_delay_min", "Pause after a window opens (min)", "number", 0.5],
    ["window_close_delay_min", "Resume after it closes (min)", "number", 0.5],
    ["stale_after_min", "Room sensor is quiet after (min)", "number", 30, "Then the valves and extra sensors are used"],
    ["stale_trv_after_min", "Radiator valve is quiet after (min)", "number", 30],
    ["quiet_warn_min", "Warn when no new reading for (min)", "number", 60],
    ["default_on_percent", "Valve % with no temperature", "number", 5],
    ["coef_int", "TPI inside coefficient", "number", 0.01],
    ["coef_ext", "TPI outside coefficient", "number", 0.01],
  ]],
  ["Learning", "heating", [
    ["learning", "Learning", "select", ["suggest", "auto", "off"]],
    ["mpd_per_outdoor_deg", "Warm-up change per degree colder (negative)", "number", 0.1, "Blank: not learned"],
    ["cooling_rate", "Cooling rate", "number", 0.001, "Sets how early heating stops. Blank: not learned"],
  ]],
  ["Safety and limits", "temperatures", [
    ["min_temp", "Lowest temperature people can pick (°C)", "number", 0.5, "Blank: no limit"],
    ["max_temp", "Highest temperature (°C)", "number", 0.5, "Blank: no limit. Also caps boost"],
    ["long_absence_temp", "Eco after a long absence (°C)", "number", 0.5, "Blank: no change"],
  ]],
  ["Who is home", "presence", [
    ["presence_on_delay_min", "Count as here after (min)", "number", 1],
    ["presence_off_delay_min", "Still count as here after leaving (min)", "number", 1],
    ["unoccupied_mode", "When nobody is home", "select", "types"],
  ]],
];
const INSIGHTS = [["oil", "Boiler & oil"], ["learning", "Learning"], ["log", "Log"]];
// addresses used before 0.14.0
const MOVED = { groups: "setup/rooms", settings: "setup", access: "setup/access", learning: "insights/learning", log: "insights/log", stats: "insights/oil" };

export class TemperaAdminPanel extends Base {
  constructor() {
    super();
    this.who = "house";
    this.scope = null;
    this.dayTab = 0;
    this.sel = 0;
    this.path = "schedule";
    this._apply("schedule");
    this.helpOpen = false;
    this.viewDay = todayIndex();
    this.copy = null;
    this.copyDays = new Set();
    this.bulk = "all";
    this.live = null;
    this.cfg = null;
    this.orig = "";
    this.entities = [];
    this.adminUsers = [];
    this.users = null;
    this.perms = null;
    this.zoom = 0;
    this.open = new Set();
    this.extraDate = "";
    this.msg = null;
    this.denied = false;
    this.busy = false;
    this._unload = (e) => { if (this.dirty) { e.preventDefault(); e.returnValue = ""; } };
  }
  set hass(h) {
    const first = !this._hass;
    this._hass = h;
    if (first) this._start();
    else this._menu();
  }
  set route(r) {
    const path = (r?.path || "").replace(/^\/+|\/+$/g, "") || "schedule";
    if (path === this.path) return;
    this.path = path;
    this._apply(path);
    if (this.cfg) this._enter();
  }

  /** Set what is shown from an address such as "setup/rooms" or "room/lounge/times". */
  _apply(path) {
    const [page, a, b] = (MOVED[path] || path).split("/");
    this.page = ["schedule", "modes", "insights", "setup", "room"].includes(page) ? page : "schedule";
    this.sub = a || null;
    this.arg = b || null;
    this.copy = null;
    this.helpOpen = false;
    this.copyDays?.clear();
    const scope = this.page === "schedule" && a ? decodeURIComponent(a) : this.page === "room" ? `r:${a}` : null;
    if (scope) { this.scope = scope; this.dayTab = 0; this.sel = 0; }
    if (scope?.startsWith("m:")) this.schedMode = splitModeKey(scope)?.modeId || "";
    if (this.page === "room") this.who = `r:${a}`;
    if (this.page === "setup") this.who = a === "group" ? `g:${b}` : "house";
  }

  /** Move within the admin panel. */
  to(path) {
    this.path = path;
    this._apply(path);
    this._go(`/tempera-admin/${path}`);
    window.scrollTo(0, 0);
    return this._enter();
  }

  /** Leave for the Home panel, which loses anything not saved. */
  _leave(path) {
    if (this.dirty && !confirm("You have changes that are not saved. Leave without saving?")) return;
    if (this.cfg) this.orig = JSON.stringify(normalise(this.cfg));
    this._go(path);
  }
  connectedCallback() { window.addEventListener("beforeunload", this._unload); }
  disconnectedCallback() { window.removeEventListener("beforeunload", this._unload); this._hass = null; }

  async _start() {
    if (!this._bound) {
      this._bound = true;
      const root = this.shadowRoot;
      root.addEventListener("click", (e) => this._click(e));
      root.addEventListener("input", (e) => this._input(e));
      root.addEventListener("change", (e) => this._input(e));
      root.addEventListener("focusin", (e) => { if (e.target.dataset?.search) this._search(e.target); });
      root.addEventListener("pointerdown", (e) => this._dragStart(e));
      root.addEventListener("toggle", (e) => {
        const key = e.target.dataset?.key;
        if (key) e.target.open ? this.open.add(key) : this.open.delete(key);
      }, true);
    }
    await this._loadConfig();
    if (this.cfg) await this._enter();
  }
  async _ws(msg) { return this._hass.callWS(msg); }

  async _loadConfig() {
    try {
      const r = await this._ws({ type: "tempera/get_config" });
      this.cfg = r.config;
      this.cfg.room_defaults ||= {};
      this.cfg.groups ||= [];
      this.cfg.floors ||= [];
      this.layout = r.layout || { ha_floors: [], area_floor: {} };
      this._sortRooms();
      (this.cfg.params ||= {}).bank_holiday_follows ||= "sun";
      this.builtin = r.builtin;
      this.shared = r.shared;
      this.orig = JSON.stringify(normalise(this.cfg));
      this.rev = r.rev;
      this.entities = r.entities.map((e) => (typeof e === "string" ? { id: e, name: "" } : e));
      this.adminUsers = r.admin_users;
      this.denied = false;
    } catch (e) {
      if ((e.code || "") === "unauthorized" || /admin access/i.test(e.message || "")) this.denied = true;
      else this.msg = { kind: "err", text: e.message || String(e) };
    }
    this._render();
  }

  /** Fetch what the page on screen needs, then draw it. */
  async _enter() {
    this.msg = null;
    const { page, sub, arg } = this;
    const tab = page === "insights" ? sub || "oil" : page === "room" ? arg || "times" : null;
    if (tab === "log") await this._loadLog();
    if (tab === "oil") await Promise.all([this._loadStats(), this._loadLearning()]);
    if (tab === "learning") await this._loadLearning();
    if (page === "setup" || page === "modes" || tab === "settings") await this._loadUsers();
    if (page === "modes" || page === "schedule") await this._loadLive();
    this._render();
  }

  async _loadLive() {
    try { this.live = await this._ws({ type: "tempera/state" }); }
    catch (e) { this.live = null; }
  }

  get dirty() { return !!this.cfg && JSON.stringify(normalise(this.cfg)) !== this.orig; }

  // ---------------------------------------------------------------- scopes

  /** "house", "g:<id>" or "r:<id>" -> what is being edited. */
  _scopeFrom(value) {
    const moded = splitModeKey(String(value || ""));
    if (moded) {
      // a place's own times in a house mode; `target` is a week that is written back on the first change
      const mode = this.cfg.house_modes?.find((m) => m.id === moded.modeId);
      const setting = mode && (moded.table === "house" ? mode.house : mode[moded.table]?.[moded.id]);
      const place = this._scopeFrom(moded.place);
      return place && setting && !setting.follow
        ? { kind: "mode", key: value, mode, at: moded, target: asWeek(setting), name: place.name } : null;
    }
    if (value === "house") return { kind: "house", key: value, target: this.cfg.room_defaults, name: "House defaults" };
    const [kind, id] = String(value || "").split(/:(.*)/);
    if (kind === "g") {
      const group = this.cfg.groups.find((g) => g.id === id);
      return group && { kind: "group", key: value, group, target: (group.settings ||= {}), name: `${group.name} group` };
    }
    const room = this.cfg.rooms.find((r) => r.id === id);
    return room && kind === "r" ? { kind: "room", key: value, room, target: room, name: room.name } : null;
  }

  /** The settings a scope ends up using. */
  _values(scope) {
    if (scope.kind === "mode") {
      const values = clone(this._values(this._scopeFrom(scope.at.place)));
      delete values.bank_holiday_follows;
      delete values.day_mode;
      return { ...values, ...clone(scope.target) };
    }
    if (scope.kind === "room") return effective(this.cfg, this.builtin, this.shared, scope.room);
    const house = { ...clone(this.builtin), ...clone(this.cfg.room_defaults) };
    return scope.kind === "group" ? { ...house, ...clone(scope.group.settings) } : house;
  }

  // ---------------------------------------------------------------- events

  _input(e) {
    const el = e.target;
    // "change" fires as the box loses focus: rebuilding the results then would swallow the tap on one.
    if (el.dataset?.search) return e.type === "input" ? this._search(el) : undefined;
    if (e.type !== "change") return undefined;
    const d = el.dataset || {};
    if (d.pick === "roompick") return this.to(`room/${el.value}/${this.arg || "times"}`);
    const value = el.type === "checkbox" ? el.checked
      : d.type === "number" ? (el.value === "" ? null : Number(el.value))
      : d.type === "list" ? parseList(el.value) : el.value;
    if (d.path) setPath(this.cfg, d.path, value);
    else if (d.set) this._set(this._scopeFrom(d.scope), d.set, value);
    else if (d.pick) this._pickValue(d.pick, value, el);
    else return undefined;
    return this._render();
  }

  _set(scope, path, value) {
    const top = path.split(".")[0];
    if (scope.target[top] === undefined && path !== top) scope.target[top] = clone(this._values(scope)[top]) ?? {};
    setPath(scope.target, path, value);
    if (value === null && path === top) delete scope.target[top];
  }

  _pickValue(what, value, el) {
    if (what === "mode") return modeValue(this, el.dataset, value);
    const room = this.cfg.rooms.find((r) => `r:${r.id}` === this.who);
    if (what === "bulk") this.bulk = value;
    else if (what === "group") value ? this._join(room, value) : leaveGroup(this.cfg, this.builtin, this.shared, room);
    else if (what === "use") {
      if (value === "repeat") {
        room.stay_rule = { ...asRepeat(null), anchor: this._today(), days: [4, 5, 6], every_weeks: 2 };
      } else delete room.stay_rule;
    } else if (what === "stayfrom" && value) room.stay_rule = { ...asRepeat(room.stay_rule), anchor: value, skip: [] };
    else if (what === "extra") this.extraDate = value;
    else if (what === "base") this._writeTimes({ base: value === "__temp" ? 16 : value });
    else if (what === "basetemp") this._writeTimes({ base: Number(value) });
    else if (what === "bank") this._writeTimes({ bank_holiday_follows: value || null });
    else if (what === "start" || what === "end") this._slideRange(what, Number(value));
    else if (what === "temp") this._setType(Number(value));
    else if (what === "groupname") this.cfg.groups.find((g) => g.id === this.renaming).name = value;
    else if (what.startsWith("roomfloor:")) {
      this._ownLayout();
      this.cfg.rooms.find((r) => r.id === what.slice(10)).floor = value;
      this._ownLayout();
    } else if (what === "logroom") { this.logRoom = value; this._loadLog().then(() => this._render()); }
  }

  _floors() { return this.cfg.floors.length ? this.cfg.floors : this.layout.ha_floors; }
  _floorOf(room, floors = this._floors()) {
    const id = room.floor ?? this.layout.area_floor[room.area_id] ?? "";
    return floors.some((f) => f.id === id) ? id : "";
  }
  /** The first change makes the arrangement Tempera's own: floors, each room's floor, and room order. */
  _ownLayout() {
    const floors = clone(this._floors());
    for (const r of this.cfg.rooms) r.floor = this._floorOf(r, floors);
    this.cfg.floors = floors;
    this._sortRooms();
  }
  _sortRooms() {
    const floors = this._floors();
    const at = (r) => { const i = floors.findIndex((f) => f.id === this._floorOf(r, floors)); return i < 0 ? floors.length : i; };
    this.cfg.rooms.sort((a, b) => at(a) - at(b));
  }

  _layoutCard() {
    const floors = this._floors();
    const arrows = (action, id, name, i, n) => [[-1, "↑", "up"], [1, "↓", "down"]].map(([by, sign, word]) =>
      `<button class="round" data-action="${action}" data-id="${esc(id)}" data-by="${by}" aria-label="Move ${esc(name)} ${word}" ${i + by < 0 || i + by >= n ? "disabled" : ""}>${sign}</button>`).join("");
    const block = (id, name, i) => {
      const rooms = this.cfg.rooms.filter((r) => this._floorOf(r, floors) === id);
      if (!id && !rooms.length) return "";
      return `<div class="setting"><div class="between"><b style="flex:1">${esc(name)}</b>
          ${id ? `${arrows("movefloor", id, name, i, floors.length)}<button class="link" data-action="renamefloor" data-id="${esc(id)}">Rename</button><button class="link" data-action="delfloor" data-id="${esc(id)}">Delete</button>` : ""}</div>
        ${rooms.map((r, n) => `<div class="between"><span style="flex:1">${esc(r.name)}</span>
          <select data-pick="roomfloor:${esc(r.id)}" aria-label="Floor for ${esc(r.name)}" style="width:auto">
            ${floors.map((f) => `<option value="${esc(f.id)}" ${f.id === id ? "selected" : ""}>${esc(f.name)}</option>`).join("")}<option value="" ${id ? "" : "selected"}>No floor</option></select>
          ${arrows("moveroom", r.id, r.name, n, rooms.length)}</div>`).join("")}</div>`;
    };
    return `<div class="card"><h2>Floors and room order</h2>
      <span class="muted">${this.cfg.floors.length ? "Your own arrangement." : "Following Home Assistant’s floors."} This is the order rooms are shown in.</span>
      ${floors.map((f, i) => block(f.id, f.name, i)).join("")}${block("", "No floor", 0)}
      <div class="wrap"><button class="btn secondary" data-action="addfloor">+ New floor</button>
        ${this.cfg.floors.length ? `<button class="link" data-action="hafloors">Use Home Assistant’s floors</button>` : ""}</div></div>`;
  }

  _layoutAction(d) {
    if (d.action === "hafloors") {
      this.cfg.floors = [];
      for (const r of this.cfg.rooms) delete r.floor;
      return;
    }
    if (d.action === "addfloor" || d.action === "renamefloor") {
      const old = this._floors().find((f) => f.id === d.id);
      const name = (prompt("Floor name?", old?.name || "") || "").trim();
      if (!name) return;
      this._ownLayout();
      if (old) this.cfg.floors.find((f) => f.id === d.id).name = name;
      else {
        let id = slugify(name);
        while (this.cfg.floors.some((f) => f.id === id)) id += "_2";
        this.cfg.floors.push({ id, name });
      }
      return;
    }
    this._ownLayout();
    const swap = (list, i, j) => { [list[i], list[j]] = [list[j], list[i]]; };
    if (d.action === "delfloor") {
      this.cfg.floors = this.cfg.floors.filter((f) => f.id !== d.id);
      for (const r of this.cfg.rooms) if (r.floor === d.id) r.floor = "";
    } else if (d.action === "movefloor") {
      const i = this.cfg.floors.findIndex((f) => f.id === d.id);
      swap(this.cfg.floors, i, i + Number(d.by));
      this._ownLayout();
    } else {
      const i = this.cfg.rooms.findIndex((r) => r.id === d.id);
      const by = Number(d.by);
      let j = i + by;
      while (this.cfg.rooms[j] && this.cfg.rooms[j].floor !== this.cfg.rooms[i].floor) j += by;
      if (this.cfg.rooms[j]) swap(this.cfg.rooms, i, j);
    }
  }

  _join(room, groupId) {
    const group = this.cfg.groups.find((g) => g.id === groupId);
    const losing = group.share.filter((c) => ownValues(this.shared, room, c) && !same(
      sharedKeys(this.shared, { share: [c] }).map((k) => effective(this.cfg, this.builtin, this.shared, room)[k]),
      sharedKeys(this.shared, { share: [c] }).map((k) => effective(this.cfg, this.builtin, this.shared, { ...room, ...Object.fromEntries(sharedKeys(this.shared, { share: [c] }).map((x) => [x, undefined])), group: groupId })[k])));
    const members = this.cfg.rooms.some((r) => r.group === groupId);
    if (losing.length && members && !confirm(`${room.name} will use the group's ${losing.map((c) => SHARE_LABEL[c].toLowerCase()).join(" and ")} instead of its own. Continue?`)) return;
    joinGroup(this.cfg, this.builtin, this.shared, room, groupId);
  }

  async _click(e) {
    const b = e.target.closest("[data-action]");
    if (!b || b.disabled) return undefined;
    const d = b.dataset;
    const room = this.cfg?.rooms?.find((r) => `r:${r.id}` === this.who);
    if (HOUSE_ACTIONS.includes(d.action)) {
      const message = houseMessage(b, this.shadowRoot);
      if (!message) return undefined;
      try { this.live = await this._ws(message); this.msg = null; }
      catch (err) { this.msg = { kind: "err", text: err.message || String(err) }; }
      return this._render();
    }
    switch (d.action) {
      case "nav": return d.tab === "home" ? this._leave("/tempera") : this.to(d.tab);
      case "help": this.helpOpen = !this.helpOpen; break;
      case "home": return this._leave("/tempera");
      case "roomtab": return d.sub === "now" ? this._leave(`/tempera/room/${this.sub}`) : this.to(`room/${this.sub}/${d.sub}`);
      case "sub": return this.to(`insights/${d.sub}`);
      case "to": return this.to(d.path);
      case "openmode": return this.to(`modes/${d.id}`);
      case "viewday": case "schedmode": case "modeown": case "modeback": case "copyclose": case "copypick": case "copyall": case "copyfloor": case "copynone": case "copygo": case "daypick": case "daycopy": scheduleAction(this, d); break;
      case "modeschedule": this.schedMode = d.id; return this.to("schedule");
      case "copyopen": scheduleAction(this, d); this._render(); window.scrollTo(0, 0); return undefined;
      case "save": return this._save(false);
      case "revert": this.busy = false; await this._loadConfig(); this.msg = { kind: "ok", text: "Changes undone." }; break;
      // schedule
      case "addmode": case "copymode": case "delmode": case "movemode": case "addrow": case "delrow": modeAction(this, d); break;
      case "daymode": this._dayMode(d.mode); break;
      case "daytab": this.dayTab = Number(d.idx); this.sel = 0; break;
      case "zoom": this.zoom = Number(d.idx); break;
      case "selblock": this.sel = Number(d.idx); break;
      case "type": this._setType(d.type === "__temp" ? 18 : d.type); break;
      case "newtype": { const name = this._newType(); if (name) this._setType(name); break; }
      case "addtime": {
        const added = addRange(this._list(), scheduleTypes(this.cfg)[0]);
        if (added.index < 0) this.msg = { kind: "warn", text: "There is no gap of an hour left in this day." };
        else { this._writeList(added.list); this.sel = added.index; }
        break;
      }
      case "removetime": this._writeList(this._list().filter((_, i) => i !== this.sel)); this.sel = 0; break;
      case "inherittimes": {
        const scope = this._scopeFrom(this.scope);
        for (const k of this.shared.times) delete scope.room[k];
        this.dayTab = 0; this.sel = 0;
        break;
      }
      case "followall": {
        const scope = this._scopeFrom(this.scope);
        for (const r of this.cfg.rooms) if (r.group === scope.group.id) for (const k of this.shared.times) delete r[k];
        break;
      }
      case "edittimes": return this.to(`schedule/${d.scope}`);
      case "settingsfor": {
        const [kind, id] = d.scope.split(/:(.*)/);
        return this.to(kind === "g" ? `setup/group/${id}` : kind === "r" ? `room/${id}/settings` : "setup/temps");
      }
      // types
      case "newtypehouse": this._newType(); break;
      case "typestep": {
        const temps = this.cfg.params.house_temps[d.name];
        temps.home = Math.max(4, Math.min(30, temps.home + Number(d.by)));
        break;
      }
      case "deltype": {
        const used = roomsUsing(this.cfg, d.name);
        if (used.length) { this.msg = { kind: "err", text: `${d.name} is used by ${used.join(", ")}. Change those times first.` }; break; }
        delete this.cfg.params.house_temps[d.name];
        for (const s of [this.cfg.room_defaults, ...this.cfg.groups.map((g) => g.settings), ...this.cfg.rooms]) { delete s?.temp_overrides?.[d.name]; delete s?.valve_limits?.[d.name]; }
        break;
      }
      // floors and order
      case "movefloor": case "moveroom": case "addfloor": case "renamefloor": case "delfloor": case "hafloors": this._layoutAction(d); break;
      case "movegroup": {
        const i = this.cfg.groups.findIndex((g) => g.id === d.group);
        const j = i + Number(d.by);
        [this.cfg.groups[i], this.cfg.groups[j]] = [this.cfg.groups[j], this.cfg.groups[i]];
        break;
      }
      // groups
      case "addgroup": {
        const name = (prompt("Group name?") || "").trim();
        if (!name) return undefined;
        let id = slugify(name);
        while (this.cfg.groups.some((g) => g.id === id)) id += "_2";
        this.cfg.groups.push({ id, name, share: ["times"], settings: {} });
        break;
      }
      case "rename": {
        const group = this.cfg.groups.find((g) => g.id === d.group);
        const name = (prompt("Group name?", group.name) || "").trim();
        if (name) group.name = name;
        break;
      }
      case "delgroup": {
        const group = this.cfg.groups.find((g) => g.id === d.group);
        if (!confirm(`Delete the ${group.name} group? Its rooms keep the settings they have now.`)) return undefined;
        for (const r of this.cfg.rooms) if (r.group === group.id) leaveGroup(this.cfg, this.builtin, this.shared, r);
        this.cfg.groups = this.cfg.groups.filter((g) => g !== group);
        break;
      }
      case "member": {
        const r = this.cfg.rooms.find((x) => x.id === d.room);
        r.group === d.group ? leaveGroup(this.cfg, this.builtin, this.shared, r) : this._join(r, d.group);
        break;
      }
      case "share": {
        const group = this.cfg.groups.find((g) => g.id === d.group);
        const on = !group.share.includes(d.category);
        const members = this.cfg.rooms.filter((r) => r.group === group.id);
        const value = (r) => this.shared[d.category].map((k) => effective(this.cfg, this.builtin, this.shared, r)[k]);
        const from = this.shared[d.category].some((k) => group.settings?.[k] !== undefined)
          ? this.shared[d.category].map((k) => this._values(this._scopeFrom(`g:${group.id}`))[k])
          : members[0] && value(members[0]);
        const own = members.filter((r) => ownValues(this.shared, r, d.category) && !same(value(r), from));
        if (on && own.length && !confirm(`${own.map((r) => r.name).join(", ")} will lose their own ${SHARE_LABEL[d.category].toLowerCase()} and follow the group. Continue?`)) return undefined;
        setShare(this.cfg, this.builtin, this.shared, group, d.category, on);
        break;
      }
      // settings
      case "override": { const scope = this._scopeFrom(d.scope); scope.target[d.key] = clone(this._values(scope)[d.key]); break; }
      case "usedefault": delete this._scopeFrom(d.scope).target[d.key]; break;
      case "repeatday": {
        const rule = asRepeat(room.stay_rule), day = Number(d.day);
        rule.days = rule.days.includes(day) ? rule.days.filter((x) => x !== day) : [...rule.days, day].sort();
        if (!rule.days.length) { this.msg = { kind: "warn", text: "Keep at least one day, or choose Every week." }; break; }
        room.stay_rule = { ...rule, skip: [] };
        break;
      }
      case "every": {
        const rule = asRepeat(room.stay_rule);
        room.stay_rule = { ...rule, every_weeks: Math.max(1, Math.min(8, rule.every_weeks + Number(d.by))), skip: [] };
        break;
      }
      case "stayflag": { const rule = asRepeat(room.stay_rule); rule[d.flag] = !(rule[d.flag] ?? true); room.stay_rule = rule; break; }
      case "skipstay": {
        const rule = asRepeat(room.stay_rule), dates = d.dates.split(",");
        const skipped = dates.every((x) => (rule.skip || []).includes(x));
        rule.skip = skipped ? rule.skip.filter((x) => !dates.includes(x)) : [...new Set([...(rule.skip || []), ...dates])].sort();
        room.stay_rule = rule;
        break;
      }
      case "addextra": {
        if (!this.extraDate) return undefined;
        const rule = asRepeat(room.stay_rule);
        rule.extra = [...new Set([...(rule.extra || []), this.extraDate])].sort();
        room.stay_rule = rule;
        this.extraDate = "";
        break;
      }
      case "delextra": room.stay_rule.extra = room.stay_rule.extra.filter((x) => x !== d.date); break;
      case "perm": {
        const next = setEveryone(this.perms, this.cfg.rooms.map((r) => r.id), room.id, d.perm, !everyoneCan(this.perms, room.id).has(d.perm));
        try {
          await this._ws({ type: "tempera/set_permissions", permissions: next });
          this.perms = next;
        } catch (err) { this.msg = { kind: "err", text: err.message || String(err) }; }
        break;
      }
      case "discover": return this._discover();
      case "addroom": {
        const name = (prompt("Room name?") || "").trim();
        if (!name) return undefined;
        const id = slugify(name);
        if (this.cfg.rooms.some((r) => r.id === id)) { this.msg = { kind: "err", text: "A room with that name exists." }; break; }
        this.cfg.rooms.push({ id, name, area_id: null, mode: "observe", trvs: [], temp_source: { kind: "needs_sensor", entities: [] }, windows: [] });
        this.open.add("devices");
        return this.to(`room/${id}/settings`);
      }
      case "delroom":
        if (!confirm(`Delete ${room.name}? This happens when you press Save.`)) return undefined;
        this.cfg.rooms = this.cfg.rooms.filter((r) => r !== room);
        return this.to("setup/rooms");
      case "addtrv": (room.trvs ||= []).push({ climate: "", opening_number: "", closing_number: "" }); break;
      case "deltrv": room.trvs.splice(Number(d.idx), 1); break;
      case "pickentity": {
        const current = getPath(this.cfg, d.path);
        setPath(this.cfg, d.path, d.multi ? [...(current || []), d.id] : d.id);
        if (room && d.path.endsWith("temp_source.entities") && room.temp_source.kind === "needs_sensor") {
          room.temp_source.kind = d.id.startsWith("climate.") ? "trv" : "thermometer";
        }
        if (d.path.endsWith("presence.sources")) getPath(this.cfg, d.path.replace(/\.sources$/, "")).match ||= "any";
        break;
      }
      case "unpick": {
        const current = getPath(this.cfg, d.path);
        setPath(this.cfg, d.path, d.multi ? current.filter((x) => x !== d.id) : "");
        break;
      }
      case "goactive": if (confirm("Switch the whole hub to ACTIVE? Tempera will then be allowed to control the boiler and any room marked Live. Save to apply.")) this.cfg.hub.mode = "active"; break;
      case "goobserve": this.cfg.hub.mode = "observe"; break;
      // log, access
      case "learn": await this._learnAction(d.do, d.scope); break;
      case "reloadlog": await this._loadLog(); break;
      case "addusergroup": {
        const name = (prompt("Group of people: name?") || "").trim();
        if (name) this.perms.groups[name] ||= [];
        break;
      }
      case "delusergroup":
        delete this.perms.groups[d.name];
        this.perms.grants = this.perms.grants.filter((g) => g.who !== `group:${d.name}`);
        break;
      case "addgrant": this.perms.grants.push({ who: "everyone", rooms: "all", can: [] }); break;
      case "delgrant": this.perms.grants.splice(Number(d.idx), 1); break;
      case "saveperms":
        try { await this._ws({ type: "tempera/set_permissions", permissions: this.perms }); this.msg = { kind: "ok", text: "Permissions saved." }; }
        catch (err) { this.msg = { kind: "err", text: err.message || String(err) }; }
        break;
      case "togglegrant": return this._toggleGrant(d.user, b.checked);
      case "perm-box": return this._permBox(b);
      default: return undefined;
    }
    return this._render();
  }

  // ---------------------------------------------------------------- saving and loading

  async _save(confirmActive) {
    this.busy = true;
    this._render();
    try {
      await this._ws({ type: "tempera/save_config", config: normalise(this.cfg), confirm_active: confirmActive, ...(this.rev == null ? {} : { rev: this.rev }) });
      this.orig = JSON.stringify(normalise(this.cfg));
      this.msg = { kind: "ok", text: "Saved. Tempera is reloading with the new settings…" };
      this.busy = false;
      this._render();
      setTimeout(() => this._hass && this._loadConfig(), 2500);
      return;
    } catch (e) {
      if (e.code === "confirm_required") {
        if (confirm("This change lets Tempera CONTROL your heating (boiler and/or valves). Are you sure?")) return this._save(true);
        this.msg = { kind: "warn", text: "Not saved." };
      } else this.msg = { kind: "err", text: e.message || String(e) };
    }
    this.busy = false;
    this._render();
  }

  async _discover() {
    if (this.dirty && !confirm("Finding rooms reloads the settings and drops unsaved changes. Continue?")) return;
    this.busy = true; this._render();
    try {
      const r = await this._ws({ type: "tempera/discover", include_unsuggested: confirm("Also list areas that only have a thermometer (no radiator valve)?") });
      this.msg = { kind: "ok", text: `Added ${r.added.length} room(s): ${r.added.join(", ") || "none new"}.${r.warnings.length ? " Warnings: " + r.warnings.join("; ") : ""}` };
      this.busy = false; this._render();
      setTimeout(() => this._hass && this._loadConfig(), 2500);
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
    } catch (e) { this.users = null; this.perms = null; } // only Home Assistant administrators may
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
  _permBox(el) {
    const { perm, idx, value, name } = el.dataset;
    const toggle = (list, v) => (el.checked ? [...new Set([...list, v])] : list.filter((x) => x !== v));
    const grant = this.perms.grants[Number(idx)];
    if (perm === "member") this.perms.groups[name] = toggle(this.perms.groups[name], value);
    else if (perm === "can") grant.can = toggle(grant.can, value);
    else if (perm === "allrooms") grant.rooms = el.checked ? "all" : [];
    else if (perm === "room") grant.rooms = toggle(grant.rooms, value);
    this._render();
  }

  _today() {
    const n = new Date();
    return `${n.getFullYear()}-${String(n.getMonth() + 1).padStart(2, "0")}-${String(n.getDate()).padStart(2, "0")}`;
  }

  // ---------------------------------------------------------------- the schedule

  /** Everything the schedule page is showing. */
  _times() {
    const scope = this._scopeFrom(this.scope) || this._scopeFrom("house");
    this.scope = scope.key;
    const values = this._values(scope);
    const ranges = values.ranges || {};
    const mode = values.day_mode && fitsMode(ranges, values.day_mode) ? values.day_mode : inferDayMode(ranges);
    const tabs = [...DAY_MODES[mode].tabs];
    const follows = values.bank_holiday_follows || this.cfg.params.bank_holiday_follows;
    if (follows === "own") tabs.push(["Bank hol", ["bank_holiday"]]);
    if (this.dayTab >= tabs.length) this.dayTab = 0;
    return { scope, values, ranges, mode, tabs, days: tabs[this.dayTab][1] };
  }

  _list() {
    const t = this._times();
    return toList(t.ranges[t.days[0]]);
  }

  _writeTimes(changes) {
    const t = this._times();
    for (const [k, v] of Object.entries(changes)) {
      if (v === null) delete t.scope.target[k];
      else t.scope.target[k] = v;
    }
    if (t.scope.kind === "mode") write(t.scope.mode, t.scope.at.table, t.scope.at.id, { week: t.scope.target });
  }

  _writeList(list) {
    const t = this._times();
    const ranges = clone(t.ranges);
    for (const day of t.days) ranges[day] = toRows(list);
    this._writeTimes({ ranges, day_mode: t.mode });
  }

  _dayMode(mode) {
    const t = this._times();
    if (!fitsMode(t.ranges, mode) && !confirm("Some days differ. Each new group of days will use its first day's times. Continue?")) return;
    this.dayTab = 0;
    this.sel = 0;
    this._writeTimes({ ranges: regroup(t.ranges, mode), day_mode: mode });
  }

  _setType(type) {
    const list = this._list();
    if (!list[this.sel]) return;
    list[this.sel].t = type;
    this._writeList(list);
  }

  _newType() {
    const name = (prompt("Name of the new temperature type?") || "").trim();
    if (!name) return null;
    const temps = (this.cfg.params.house_temps ||= {});
    const error = newModeError(name, Object.keys(temps));
    if (error) { this.msg = { kind: "err", text: error }; return null; }
    temps[name] = { home: 18, away: 15, holiday: 12 };
    this.msg = null;
    return name;
  }

  _slideRange(which, minute) {
    const list = this._list(), cur = list[this.sel];
    if (!cur) return;
    let start = cur.s, end = cur.e;
    if (which === "start") start = minute;
    else end = minute <= cur.s && this.sel === list.length - 1 ? minute + 1440 : minute;
    this._writeList(moveRange(list, this.sel, start, end));
  }

  /** The schedule's temperature scale: 8 to 26°, widened to fit every type in use. */
  get _scale() {
    const temps = Object.values(this.cfg.params.house_temps || {}).flatMap((t) => (this._context === "home" ? [t.home] : [t.home, t[this._context]]));
    for (const s of [this.cfg.room_defaults, ...this.cfg.groups.map((g) => g.settings), ...this.cfg.rooms]) {
      temps.push(...Object.values(s?.temp_overrides || {}).map((t) => t.home));
      temps.push(...Object.values(s?.ranges || {}).flat().map((x) => x[2]).concat(s?.base));
    }
    const used = temps.filter((t) => typeof t === "number");
    return [Math.max(4, Math.min(8, ...used.map((t) => Math.floor(t) - 2))),
      Math.min(30, Math.max(26, ...used.map((t) => Math.ceil(t) + 2)))];
  }

  /** Which temperature column the schedule on screen uses. */
  get _context() {
    const at = splitModeKey(this.scope || "");
    return at && this.page === "schedule" ? modeContext(this.cfg.house_modes || [], at.modeId) : "home";
  }

  /** Where each piece of one block sits. */
  _geometry(block, selected, values) {
    const [, z0, z1] = ZOOMS[this.zoom];
    const px = (m) => PAD + ((m - z0) / (z1 - z0)) * (100 - 2 * PAD);
    const temp = typeTemp(this.cfg, values, block.t, this._context);
    const [LOW, HIGH] = this._scale;
    const top = PLOT - ((Math.max(LOW, Math.min(HIGH, temp)) - LOW) / (HIGH - LOW)) * PLOT;
    const wraps = block.e > 1440;
    const left = px(block.s), right = px(Math.min(1440, block.e)), end = px(wraps ? block.e - 1440 : block.e);
    const colour = typeof block.t === "string" ? typeColour(block.t) : "#d9480f";
    const inside = (p) => (p < -2 || p > 102 ? "display:none;" : "");
    return {
      temp, wraps,
      name: typeof block.t === "string" ? block.t : "Set",
      body: `left:${left}%;width:${Math.max(1, right - left)}%;top:${top}px;color:${colour}`,
      morning: wraps ? `left:${px(0)}%;width:${Math.max(1, end - px(0))}%;top:${top}px;color:${colour}` : "display:none",
      start: `${inside(left)}left:calc(${left}% - 26px);top:${Math.min(PLOT - 92, top + 4)}px;color:${colour};z-index:${selected ? 3 : 2}`,
      end: `${inside(end)}left:calc(${end}% - 2px);top:${Math.min(PLOT - 46, top + 50)}px;color:${colour};z-index:${selected ? 3 : 2}`,
      label: `${block.t} from ${hhmm(block.s)} to ${hhmm(block.e)}${wraps ? " next day" : ""}`,
    };
  }

  _dragStart(e) {
    const part = e.target.closest?.("[data-drag]");
    if (!part || e.button > 0) return;
    e.preventDefault();
    const t = this._times();
    const list = this._list();
    const i = Number(part.dataset.idx);
    const box = this.shadowRoot.querySelector(".plot").getBoundingClientRect();
    const [, z0, z1] = ZOOMS[this.zoom];
    const perPixel = (z1 - z0) / (box.width * (1 - (2 * PAD) / 100));
    const orig = { ...list[i] };
    const kind = part.dataset.drag;
    const types = scheduleTypes(this.cfg);
    let axis = null, next = list;
    this.sel = i;
    const [LOW, HIGH] = this._scale;
    const move = (ev) => {
      const dx = ev.clientX - e.clientX, dy = ev.clientY - e.clientY;
      if (!axis && Math.abs(dx) + Math.abs(dy) > 8) axis = Math.abs(dx) > Math.abs(dy) ? "x" : "y";
      if (!axis) return;
      const dm = dx * perPixel;
      if (kind === "start") next = moveRange(list, i, orig.s + dm, orig.e);
      else if (kind === "end") next = moveRange(list, i, orig.s, orig.e + dm);
      else if (axis === "x") next = moveRange(list, i, orig.s + dm, orig.e + dm);
      else {
        const temp = typeTemp(this.cfg, t.values, orig.t, this._context) - (dy / PLOT) * (HIGH - LOW);
        next = list.map((x) => ({ ...x }));
        next[i].t = nearestType(this.cfg, t.values, types, temp, this._context);
      }
      this._paint(next, t.values);
    };
    const stop = (ev) => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", stop);
      window.removeEventListener("pointercancel", stop);
      if (ev.type === "pointerup" && !same(next, list)) this._writeList(next);
      this._render();
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", stop);
    window.addEventListener("pointercancel", stop);
  }

  /** Move the pieces already on the page, so the one under the finger is never replaced mid-drag. */
  _paint(list, values) {
    const root = this.shadowRoot;
    list.forEach((block, i) => {
      const g = this._geometry(block, i === this.sel, values);
      for (const [part, style] of [["body", g.body], ["morning", g.morning], ["start", g.start], ["end", g.end]]) {
        const el = root.querySelector(`[data-part="${part}"][data-idx="${i}"]`);
        if (el) el.style.cssText = style;
      }
      const label = root.querySelector(`[data-part="text"][data-idx="${i}"]`);
      if (label) label.textContent = `${g.name} ${g.temp}°`;
    });
    const title = root.getElementById("seltitle");
    if (title && list[this.sel]) title.textContent = this._title(list[this.sel]);
  }

  _title(block) {
    const name = typeof block.t === "string" ? block.t : `${block.t}°`;
    return `${name} · ${hhmm(block.s)} to ${hhmm(block.e)}${block.e > 1440 ? " next day" : ""}`;
  }

  _timeline(list, values) {
    const [, z0, z1] = ZOOMS[this.zoom];
    const [LOW, HIGH] = this._scale;
    const y = (t) => PLOT - ((t - LOW) / (HIGH - LOW)) * PLOT;
    const axis = [24, 20, 16, 12].map((t) => `<span style="top:${y(t)}px">${t}°</span>`).join("");
    const blocks = list.map((block, i) => {
      const g = this._geometry(block, i === this.sel, values);
      const sel = i === this.sel ? "sel" : "";
      return `<button class="block ${sel}" data-part="body" data-drag="body" data-idx="${i}" data-action="selblock" style="${g.body}" aria-label="${esc(g.label)}"><i></i><span data-part="text" data-idx="${i}">${esc(g.name)} ${g.temp}°</span></button>
        <button class="block ${sel}" data-part="morning" data-action="selblock" data-idx="${i}" style="${g.morning}" aria-label="${esc(g.label)}"><i></i><span>${esc(g.name)}</span></button>
        <button class="handle" data-part="start" data-drag="start" data-idx="${i}" style="${g.start}" aria-label="Drag to change the start time">‖</button>
        <button class="handle" data-part="end" data-drag="end" data-idx="${i}" style="${g.end}" aria-label="Drag to change the end time">‖</button>`;
    }).join("");
    const base = typeTemp(this.cfg, values, values.base, this._context);
    return `<div class="timeline"><div class="axis">${axis}</div>
        <div class="plot"><div class="base" style="top:${y(Math.max(LOW, Math.min(HIGH, base)))}px"></div>${blocks}</div></div>
      <div class="hours">${[0, 1, 2, 3, 4].map((n) => `<span>${n === 4 && z1 === 1440 ? "24:00" : hhmm(z0 + ((z1 - z0) * n) / 4)}</span>`).join("")}</div>`;
  }

  _schedulePage() {
    const t = this._times();
    const { scope, values, mode } = t;
    const list = this._list();
    if (this.sel >= list.length) this.sel = 0;
    const cur = list[this.sel];
    const types = scheduleTypes(this.cfg);
    const chip = (type, label, on) => `<button class="chip ${on ? "on" : ""}" data-action="type" data-type="${esc(type)}" style="${on ? `background:${typeColour(type)};border-color:${typeColour(type)};color:#fff` : ""}">${esc(label)}</button>`;

    let note = "";
    if (scope.kind === "mode") {
      const also = scope.at.place === "house" ? " Every room without its own setting in this mode uses them." : "";
      note = `<div class="banner">${esc(scope.name)} times while ${esc(scope.mode.name)} is on, at ${esc(scope.mode.name)} temperatures. The main schedule is not changed.${also}<br>
        <button class="link" data-action="modeback" data-scope="${esc(scope.key)}">${backLabel(this, scope.mode.id, scope.at.place)}</button></div>`;
    } else if (scope.kind === "room") {
      const own = this.shared.times.some((k) => scope.room[k] !== undefined);
      const group = groupOf(this.cfg, scope.room);
      const from = group?.share.includes("times") ? `the ${group.name} group` : "the house defaults";
      note = own
        ? `<div class="banner between">${esc(scope.name)} has its own times. <button class="link" data-action="inherittimes">Use ${esc(from)}</button></div>`
        : `<div class="banner">These are the times from ${esc(from)}. Changing them here gives ${esc(scope.name)} its own.</div>`;
    } else if (scope.kind === "group") {
      const own = this.cfg.rooms.filter((r) => r.group === scope.group.id && ownValues(this.shared, r, "times"));
      if (own.length) note = `<div class="banner warn between">${esc(own.map((r) => r.name).join(", "))} ${own.length > 1 ? "have" : "has"} their own times. <button class="link" data-action="followall">Follow the group</button></div>`;
    }

    const slider = (which, label, minute, shown) => `<label style="display:grid;grid-template-columns:44px 1fr 48px;align-items:center;gap:6px;font-size:13px">${label}
      <input type="range" data-pick="${which}" min="0" max="1440" step="15" value="${minute}"><b style="text-align:right">${shown}</b></label>`;
    const editor = !cur ? `<span class="muted">No times on these days: the room stays at its rest-of-day temperature.</span>` : `
      <b id="seltitle">${esc(this._title(cur))}</b>
      ${slider("start", "Start", cur.s, hhmm(cur.s))}${slider("end", "End", cur.e > 1440 ? cur.e - 1440 : cur.e, hhmm(cur.e))}
      <span class="muted">Temperature type</span>
      <div class="wrap">${types.map((v) => chip(v, `${v} ${typeTemp(this.cfg, values, v, this._context)}°`, cur.t === v)).join("")}
        ${chip("__temp", "Set temperature", typeof cur.t === "number")}
        <button class="chip" data-action="newtype" style="border-style:dashed">+ New type</button></div>
      ${typeof cur.t === "number" ? `<label class="f"><span>Temperature (°C)</span><input type="number" step="0.5" data-pick="temp" value="${cur.t}"></label>` : ""}`;

    const base = values.base ?? "eco";
    const bank = scope.target.bank_holiday_follows || "";
    const house = FOLLOW_OPTIONS.find(([v]) => v === this.cfg.params.bank_holiday_follows)?.[1] || "";
    const option = (v, label, current) => `<option value="${esc(v)}" ${String(v) === String(current) ? "selected" : ""}>${esc(label)}</option>`;
    return `
      ${note}
      <div><span class="muted">How different are your days?</span> ${tip("daymode", "Choose how many different days you need. Days that share a choice share the same times.")}
        <div class="two">${Object.entries(DAY_MODES).map(([k, m]) => `<button class="chip ${k === mode ? "on" : ""}" data-action="daymode" data-mode="${k}">${m.label}</button>`).join("")}</div></div>
      <div class="card">
        <div class="wrap" style="gap:4px">${t.tabs.map(([label], i) => `<button class="chip ${i === this.dayTab ? "on" : ""}" style="flex:1;border-radius:8px;padding:0 6px" data-action="daytab" data-idx="${i}">${esc(label)}</button>`).join("")}</div>
        <div class="wrap muted">Zoom ${ZOOMS.map(([label], i) => `<button class="chip ${i === this.zoom ? "on" : ""}" data-action="zoom" data-idx="${i}">${label}</button>`).join("")}</div>
        ${this._timeline(list, values)}
        <span class="muted">Drag ‖ for start and end. Drag a block sideways to move it, or up and down to change its type.</span>
      </div>
      <div class="card">
        ${editor}
        <div class="two"><button class="btn secondary" data-action="addtime">Add a time</button><button class="btn secondary" data-action="removetime" ${cur ? "" : "disabled"}>Remove this one</button></div>
      </div>
      ${copyDayFold(this, t)}
      ${scope.kind === "mode" ? "" : `<button class="btn secondary" data-action="copyopen" data-scope="${esc(scope.key)}">Copy this week to rooms…</button>`}
      <div class="card">
        <div class="f"><span>Rest of the day ${tip("base", "The temperature used whenever no block covers the time.")}</span><select data-pick="base" aria-label="Rest of the day">
          ${types.map((v) => option(v, `${v} ${typeTemp(this.cfg, values, v, this._context)}°`, base)).join("")}
          <option value="__temp" ${typeof base === "number" ? "selected" : ""}>Set temperature</option></select></div>
        ${typeof base === "number" ? `<label class="f"><span>Temperature (°C)</span><input type="number" step="0.5" data-pick="basetemp" value="${base}"></label>` : ""}
        <div class="f"><span>Bank holidays follow ${tip("bank", "Which day's times are used on a bank holiday. Needs a workday sensor under Setup.")}</span><select data-pick="bank" aria-label="Bank holidays follow">
          ${option("", `House setting (${house})`, bank)}${FOLLOW_OPTIONS.map(([v, l]) => option(v, l, bank)).join("")}</select></div>
        <button class="link" data-action="settingsfor" data-scope="house">Change what each type means ›</button>
      </div>`;
  }

  // ---------------------------------------------------------------- groups

  _groupsPage() {
    const chip = (on, label, attrs) => `<button class="chip ${on ? "on" : ""}" ${attrs} aria-pressed="${on}">${on ? "✓ " : ""}${esc(label)}</button>`;
    const cards = this.cfg.groups.map((g, i) => `<div class="card">
      <div class="between"><h2 style="flex:1">${esc(g.name)}</h2>${[[-1, "↑", "up"], [1, "↓", "down"]].map(([by, sign, word]) => `<button class="round" data-action="movegroup" data-group="${esc(g.id)}" data-by="${by}" aria-label="Move ${esc(g.name)} ${word}" ${i + by < 0 || i + by >= this.cfg.groups.length ? "disabled" : ""}>${sign}</button>`).join("")}<button class="link" data-action="rename" data-group="${esc(g.id)}">Rename</button></div>
      <span class="muted">Rooms (tap to add or remove)</span>
      <div class="wrap">${this.cfg.rooms.map((r) => chip(r.group === g.id, r.name, `data-action="member" data-group="${esc(g.id)}" data-room="${esc(r.id)}"`)).join("")}</div>
      <span class="muted">Shared by this group</span>
      <div class="wrap">${Object.keys(this.shared).map((c) => chip(g.share.includes(c), SHARE_LABEL[c] || c, `data-action="share" data-group="${esc(g.id)}" data-category="${c}"`)).join("")}</div>
      <div class="between">
        ${g.share.includes("times") ? `<button class="link" data-action="edittimes" data-scope="g:${esc(g.id)}">Edit times ›</button>` : "<span></span>"}
        <button class="link" data-action="settingsfor" data-scope="g:${esc(g.id)}">Other settings ›</button>
        <button class="link" data-action="delgroup" data-group="${esc(g.id)}">Delete</button></div>
    </div>`).join("");
    return `${this._layoutCard()}<h2 style="margin:6px 0 0;font-size:18px">Groups ${tip("groups", "Set something once for several rooms. A room is in one group, and can still have its own setting.")}</h2>
      ${cards}<button class="btn secondary" data-action="addgroup">+ New group</button>`;
  }

  // ---------------------------------------------------------------- learning

  async _loadLearning() {
    try { this.learning = await this._ws({ type: "tempera/learning" }); }
    catch (e) { this.msg = { kind: "err", text: e.message || String(e) }; }
  }

  async _learnAction(action, scope) {
    if (this.dirty) { this.msg = { kind: "err", text: "Save or undo your other changes first." }; return; }
    if (action === "relearn" && !confirm("Forget what has been learned here and start again? Current settings stay.")) return;
    if (action === "apply") {
      const lines = this.learning.rooms.filter((r) => this._inScope(r.id, scope))
        .flatMap((r) => Object.entries(r.proposed).map(([k, v]) => `${r.name}: ${LEARNED[k]} ${r.current[k] ?? "not set"} → ${v}`));
      if (!lines.length) { this.msg = { kind: "warn", text: "Nothing to apply yet." }; return; }
      if (!confirm(`Apply these?\n\n${lines.join("\n")}`)) return;
    }
    try {
      const res = await this._ws({ type: "tempera/learning_action", action, scope });
      this.learning = res.report;
      await this._loadConfig();
      const done = Array.isArray(res.done) ? res.done.join(", ") : Object.entries(res.done).map(([n, c]) => `${n}: ${c} warm-ups`).join(", ");
      this.msg = { kind: "ok", text: done ? `Done. ${done}` : "Nothing to change." };
    } catch (e) { this.msg = { kind: "err", text: e.message || String(e) }; }
  }

  _inScope(id, scope) {
    const [kind, key] = scope.split(":");
    if (scope === "all") return true;
    if (kind === "room") return id === key;
    const room = this.cfg.rooms.find((r) => r.id === id);
    return kind === "group" ? room?.group === key : (this.learningFloors?.[key] || []).includes(id);
  }

  _learnButton(action, scope, label, cls = "btn secondary small") {
    return `<button class="${cls}" data-action="learn" data-do="${action}" data-scope="${esc(scope)}">${label}</button>`;
  }

  _learnState(r) {
    return `${r.warm_ups} of ${r.needed} warm-ups${r.warm_ups >= r.needed ? ` · ${r.confidence} confidence` : ""}${r.on_time[1] ? ` · on time ${r.on_time[0]}/${r.on_time[1]}` : ""}`;
  }

  /** Everything learned about one room, for the room's Learning tab. */
  _roomLearning(id) {
    const r = this.learning?.rooms.find((x) => x.id === id);
    if (!r) return `<p class="muted">${this.learning ? "Nothing learned for this room yet. Save it first if it is new." : "Loading…"}</p>`;
    const button = (action, label, cls) => this._learnButton(action, `room:${r.id}`, label, cls);
    const changes = Object.entries(r.proposed).map(([k, v]) => `<div class="between"><span>${LEARNED[k]}</span><span>${r.current[k] ?? "–"} → <b>${v}</b></span></div>`).join("");
    const how = r.mode === "off" ? "off" : r.mode;
    return `<div class="card">
        <span>${esc(this._learnState(r))}</span>
        ${r.rates.length ? `<span class="muted">Minutes per degree when outside is ${r.rates.map(([o, m]) => `${o}°: ${m}`).join(", ")}</span>` : ""}
        ${r.loses ? `<span class="muted">Cools about ${r.loses.per_hour}° an hour from 19° when it is ${r.loses.outside}° outside</span>` : ""}
        ${changes || `<span class="muted">${r.warm_ups < r.needed ? "Still gathering." : "Settings match what was learned."}</span>`}
        <div class="wrap">${changes ? button("apply", "Apply", "btn small") : ""}${r.can_undo ? button("undo", "Undo") : ""}</div></div>
      <div class="card"><h2>Learning is ${how === "auto" ? "Auto" : how === "off" ? "Off" : "Suggest"} ${tip("learnmode", "Suggest: you press Apply. Auto: small steps are applied for you. Off: nothing is learned.")}</h2>
        <div class="wrap">${[["suggest", "Suggest"], ["auto", "Auto"], ["off", "Off"]].map(([v, l]) => this._learnButton(v, `room:${r.id}`, l, `btn small ${how === v ? "" : "secondary"}`)).join("")}</div>
        <div class="wrap">${button("history", "Learn from history")}${button("relearn", "Relearn")}</div></div>`;
  }

  /** One line per room, plus actions on several rooms at once. */
  _learningList() {
    const l = this.learning;
    if (!l) return `<p class="muted">Loading…</p>`;
    this.learningFloors = Object.fromEntries(l.zones.filter((z) => z.kind === "floor").map((z) => [z.id, z.rooms || []]));
    const rows = l.rooms.map((r) => {
      const ready = Object.keys(r.proposed).length;
      const mode = r.mode === "off" ? "Off · " : r.mode === "auto" ? "Auto · " : "";
      return menuRow(r.name, `${mode}${ready ? "Ready to apply · " : ""}${this._learnState(r)}`, `data-action="to" data-path="room/${esc(r.id)}/learning"`);
    }).join("");
    const scopes = [["all", "Whole house"], ...l.zones.map((z) => [`${z.kind}:${z.id}`, `${z.name} ${z.kind}`])];
    if (!scopes.some(([v]) => v === this.bulk)) this.bulk = "all";
    const button = (action, label) => this._learnButton(action, this.bulk, label);
    return `${rows}<div class="card"><h2>Several rooms at once</h2>
      <select data-pick="bulk" aria-label="Which rooms">${scopes.map(([v, t]) => `<option value="${esc(v)}" ${v === this.bulk ? "selected" : ""}>${esc(t)}</option>`).join("")}</select>
      <div class="wrap">${button("apply", "Apply")}${button("suggest", "Suggest")}${button("auto", "Auto")}${button("history", "Learn from history")}${button("relearn", "Relearn")}</div></div>`;
  }

  _savingsCards() {
    const l = this.learning;
    if (!l) return "";
    const s = l.savings;
    const oil = (min, litres) => `${min} min${litres == null ? "" : ` · about ${litres} L`}`;
    const savings = `<div class="card"><h2>Oil, last 7 days</h2>${s.days ? `
      <div class="between"><span>Your boiler ran</span><b>${oil(s.actual_minutes, s.actual_litres)}</b></div>
      <div class="between"><span>Tempera would have run it</span><b>${oil(s.would_minutes, s.would_litres)}</b></div>
      ${s.actual_per_degree_day == null ? "" : `<div class="between muted"><span>Per degree of cold, per day: actual ${s.actual_per_degree_day} min, Tempera ${s.would_per_degree_day} min</span></div>`}
      <span class="muted">${s.days} day${s.days === 1 ? "" : "s"} counted.${l.observe ? " A rough guide only: in Observe, rooms are warmed by your current system, not by Tempera's choices." : ""}</span>`
      : `<span class="muted">No full day of boiler data yet.</span>`}</div>`;
    const notes = l.suggestions.length ? `<div class="card"><h2>Suggestions</h2>${l.suggestions.map((n) => `<div class="setting">${esc(n)}</div>`).join("")}</div>` : "";
    return savings + notes;
  }

  // ---------------------------------------------------------------- settings

  _details(key, title, body) {
    return `<details data-key="${esc(key)}" ${this.open.has(key) ? "open" : ""}><summary>${esc(title)}</summary><div class="body">${body}</div></details>`;
  }

  _typesCard() {
    const temps = this.cfg.params.house_temps || {};
    const names = modeNames(this.cfg);
    const rows = names.map((m) => `<div class="between">
      <span>${esc(m)}${MODES.includes(m) ? "" : ` <button class="link" data-action="deltype" data-name="${esc(m)}">Delete</button>`}</span>
      <div class="wrap" style="flex-wrap:nowrap"><button class="round" data-action="typestep" data-name="${esc(m)}" data-by="-0.5" aria-label="Lower ${esc(m)}">−</button>
        <b style="min-width:44px;text-align:center">${temps[m]?.home}°</b>
        <button class="round" data-action="typestep" data-name="${esc(m)}" data-by="0.5" aria-label="Higher ${esc(m)}">+</button></div></div>`).join("");
    const away = `<table><tr><th></th><th>Away °C</th><th>Holiday °C</th></tr>${modeNames(this.cfg).map((m) => `<tr><td>${esc(m)}</td>${["away", "holiday"].map((c) => `<td><input type="number" step="0.5" data-type="number" data-path="params.house_temps.${esc(m)}.${c}" value="${temps[m]?.[c] ?? ""}"></td>`).join("")}</tr>`).join("")}</table>`;
    return `<div class="card"><h2>Temperature types ${tip("types", "Times and modes use these names, so changing a number here changes them everywhere.")}</h2><span class="muted">Shared by every room. These are the temperatures when someone is home.</span>
      ${rows}<button class="btn secondary" data-action="newtypehouse">+ New type</button></div>
      ${this._details("away", "When away or on holiday", away)}`;
  }

  /** One advanced setting, showing where its value comes from. */
  _setting(scope, values, [key, label, type, step, hint]) {
    const own = scope.target[key] !== undefined;
    const house = scope.kind === "house";
    const value = values[key];
    const attrs = `data-set="${key}" data-scope="${esc(scope.key)}" data-type="${type === "number" ? "number" : "text"}" ${own || house ? "" : "disabled"}`;
    let control;
    if (type === "bool") control = `<input type="checkbox" ${attrs} ${value ? "checked" : ""} aria-label="${esc(label)}">`;
    else if (type === "select") control = `<select ${attrs}>${(step === "types" ? scheduleTypes(this.cfg) : step).map((o) => `<option ${o === value ? "selected" : ""}>${esc(o)}</option>`).join("")}</select>`;
    else control = `<input type="number" step="${step}" ${attrs} value="${value ?? ""}" style="width:96px">`;
    const note = type === "select" ? hint : typeof hint === "string" ? hint : "";
    let from, action = "";
    if (house) {
      from = own ? "Set for every room without its own" : "Built-in value";
      if (own) action = `<button class="link" data-action="usedefault" data-scope="house" data-key="${key}">Reset</button>`;
    } else {
      const group = scope.kind === "room" ? groupOf(this.cfg, scope.room) : null;
      const viaGroup = group && sharedKeys(this.shared, group).includes(key) && group.settings?.[key] !== undefined;
      from = own ? (scope.kind === "room" ? "Set for this room" : "Set for this group") : viaGroup ? `From the ${group.name} group` : "House default";
      action = own
        ? `<button class="link" data-action="usedefault" data-scope="${esc(scope.key)}" data-key="${key}">Use the default</button>`
        : `<button class="link" data-action="override" data-scope="${esc(scope.key)}" data-key="${key}">Change</button>`;
    }
    return `<div class="setting"><div class="between"><span style="font-size:14px">${esc(label)}</span>${control}</div>
      ${note ? `<span class="muted">${esc(note)}</span>` : ""}<div class="between muted"><span>${esc(from)}</span>${action}</div></div>`;
  }

  _advanced(scope, values) {
    const sections = ADVANCED.filter(([, category]) => scope.kind !== "group" || scope.group.share.includes(category))
      .map(([title, , rows]) => this._details(`adv:${title}`, title, rows.map((row) => this._setting(scope, values, row)).join(""))).join("");
    if (scope.kind === "group" && !scope.group.share.includes("temperatures") && !scope.group.share.includes("heating")) return sections;
    const house = this.cfg.params.house_temps || {};
    const attrs = (path) => `type="number" data-set="${path}" data-scope="${esc(scope.key)}" data-type="number"`;
    const overrides = `<span class="muted">Blank: use the house temperature (shown faintly).</span><table><tr><th></th>${CONTEXTS.map((c) => `<th>${c}</th>`).join("")}</tr>
      ${modeNames(this.cfg).map((m) => `<tr><td>${esc(m)}</td>${CONTEXTS.map((c) => `<td><input ${attrs(`temp_overrides.${m}.${c}`)} step="0.5" value="${values.temp_overrides?.[m]?.[c] ?? ""}" placeholder="${house[m]?.[c] ?? ""}"></td>`).join("")}</tr>`).join("")}</table>
      ${scope.target.temp_overrides !== undefined ? `<button class="link" data-action="usedefault" data-scope="${esc(scope.key)}" data-key="temp_overrides">Use the defaults</button>` : ""}`;
    const limits = `<span class="muted">Valve % limits while open. Blank: none.</span><table><tr><th>Mode</th><th>Min %</th><th>Max %</th></tr>
      ${[...modeNames(this.cfg), "trickle", "setpoint"].map((m) => `<tr><td>${typeLabel(m)}</td>${[0, 1].map((n) => `<td><input ${attrs(`valve_limits.${m}.${n}`)} min="0" max="100" value="${values.valve_limits?.[m]?.[n] ?? ""}"></td>`).join("")}</tr>`).join("")}</table>`;
    const shares = (c) => scope.kind !== "group" || scope.group.share.includes(c);
    return `${sections}${shares("temperatures") ? this._details("overrides", "Different temperatures here", overrides) : ""}
      ${shares("heating") ? this._details("limits", "Valve limits by type", limits) : ""}`;
  }

  _presenceField(scope, values) {
    const own = scope.target.presence !== undefined;
    const sources = values.presence?.sources || [];
    if (!own && scope.kind !== "house") {
      return `<div class="f"><span>Heat only when someone is home</span><span style="color:var(--primary-text-color)">${sources.length ? esc(sources.map((id) => this._entity(id)?.name || id).join(", ")) : "Follows the times only"}</span>
        <button class="link" data-action="override" data-scope="${esc(scope.key)}" data-key="presence">Change</button></div>`;
    }
    scope.target.presence ||= scope.kind === "house" ? undefined : { sources: [], match: "any" };
    const path = scope.kind === "house" ? "room_defaults" : scope.kind === "group"
      ? `groups.${this.cfg.groups.indexOf(scope.group)}.settings` : `rooms.${this.cfg.rooms.indexOf(scope.room)}`;
    return `${this._pick("Heat only when one of these is home", `${path}.presence.sources`, ["person", "device_tracker", "binary_sensor", "input_boolean", "sensor"], { multi: true, hint: "Home, on, or a number above 0 counts as here. None: follow the times only" })}
      ${sources.length > 1 ? `<label class="f"><span>Who has to be home</span><select data-path="${path}.presence.match"><option value="any" ${values.presence.match !== "all" ? "selected" : ""}>Any of them</option><option value="all" ${values.presence.match === "all" ? "selected" : ""}>All of them</option></select></label>` : ""}
      ${own && scope.kind !== "house" ? `<button class="link" data-action="usedefault" data-scope="${esc(scope.key)}" data-key="presence">Use the default</button>` : ""}`;
  }

  _usedCard(room) {
    const rule = room.stay_rule ? asRepeat(room.stay_rule) : null;
    const flag = (k, label) => { const on = rule[k] ?? true; return `<button class="chip ${on ? "on" : ""}" data-action="stayflag" data-flag="${k}" aria-pressed="${on}">${on ? "✓ " : ""}${label}</button>`; };
    let body = "";
    if (rule) {
      const today = this._today();
      const stays = upcomingStays(rule, today).map((s) => `<div class="between setting" style="flex-direction:row">
        <span style="${s.skipped ? "text-decoration:line-through" : ""}">${esc(stayLabel(s.dates))}</span>
        <button class="link" data-action="skipstay" data-dates="${s.dates.join(",")}">${s.skipped ? "Skipped · undo" : "Skip this one"}</button></div>`).join("");
      const extras = (rule.extra || []).filter((x) => x >= addDays(today, -1)).map((x) => `<div class="between setting" style="flex-direction:row"><span>${esc(niceDay(x))} · one-off</span><button class="link" data-action="delextra" data-date="${x}">Remove</button></div>`).join("");
      body = `<span class="muted">Days</span>
        <div class="seven">${SHORT.map((n, i) => `<button class="chip ${rule.days.includes(i) ? "on" : ""}" style="border-radius:8px;padding:0;height:44px" data-action="repeatday" data-day="${i}" aria-pressed="${rule.days.includes(i)}">${n}</button>`).join("")}</div>
        <div class="wrap">Repeat every <button class="round" data-action="every" data-by="-1" aria-label="Fewer weeks">−</button><b>${rule.every_weeks}</b><button class="round" data-action="every" data-by="1" aria-label="More weeks">+</button> ${rule.every_weeks === 1 ? "week" : "weeks"}</div>
        <label class="f"><span>Starting</span><input type="date" data-pick="stayfrom" value="${esc(rule.anchor)}"></label>
        <div class="wrap">${flag("first_day_evening_only", "First day: evening only")}${flag("last_day_morning_only", "Last day: morning only")}${flag("bank_holidays", "Stretch over bank holidays")}</div>
        <div class="banner">${esc(repeatSummary(rule))}</div>
        <b>Coming up</b>${stays}${extras}
        <div class="wrap" style="flex-wrap:nowrap"><input type="date" data-pick="extra" aria-label="Extra date" min="${today}" value="${esc(this.extraDate)}"><button class="btn secondary" data-action="addextra" style="flex:none">Add extra day</button></div>`;
    }
    return `<div class="card"><h2>When this room is used</h2>
      <select data-pick="use" aria-label="When this room is used"><option value="every" ${rule ? "" : "selected"}>Every week</option><option value="repeat" ${rule ? "selected" : ""}>Only on repeating days</option></select>
      ${body}</div>`;
  }

  _whoCard(room) {
    if (!this.perms) return "";
    const can = everyoneCan(this.perms, room.id);
    return `<div class="card"><h2>Who can change this room</h2><span class="muted">For people who are not administrators. Saved straight away.</span>
      ${PERMS.map(([k, label]) => `<button class="btn ${can.has(k) ? "" : "secondary"} between" data-action="perm" data-perm="${k}" aria-pressed="${can.has(k)}"><span>${label}</span><small>${can.has(k) ? "Allowed" : "Not allowed"}</small></button>`).join("")}
      <button class="link" data-action="to" data-path="setup/access">Particular people or groups ›</button></div>`;
  }

  _devices(room) {
    const i = this.cfg.rooms.indexOf(room);
    const p = (k) => `rooms.${i}.${k}`;
    const trvs = (room.trvs || []).map((t, j) => `<div class="setting">
      ${this._pick(`Radiator valve ${j + 1}`, p(`trvs.${j}.climate`), ["climate"])}
      ${this._pick("Valve opening number", p(`trvs.${j}.opening_number`), ["number"])}
      ${this._pick("Valve closing number", p(`trvs.${j}.closing_number`), ["number"])}
      <button class="link" data-action="deltrv" data-idx="${j}">Remove this valve</button></div>`).join("");
    const body = `
      ${this._f("Name", p("name"))}
      ${this._f("Mode", p("mode"), { type: "select", options: [["observe", "Observe: watch only"], ["active", "Live: Tempera controls it"]], hint: "Live also needs the whole hub set to Active" })}
      ${this._f("Area", p("area_id"), { hint: "From Home Assistant areas" })}
      ${this._f("Temperature comes from", p("temp_source.kind"), { type: "select", options: [["thermometer", "A thermometer"], ["trv", "The valves"], ["needs_sensor", "Not set up"]] })}
      ${this._pick("Sensors or valves to read", p("temp_source.entities"), ["sensor", "climate"], { multi: true, deviceClass: "temperature" })}
      ${this._pick("Extra sensors to fall back on", p("temp_source.extra"), ["sensor", "climate"], { multi: true, deviceClass: "temperature", hint: "Optional. Used with the valves when the main sensor goes quiet" })}
      ${this._pick("Window and door sensors", p("windows"), ["binary_sensor", "input_boolean"], { multi: true, hint: "Optional" })}
      ${trvs || `<span class="muted">No radiator valves: this room asks the boiler for heat directly.</span>`}
      <button class="btn secondary" data-action="addtrv">Add a radiator valve</button>
      <button class="link" data-action="delroom">Delete this room</button>`;
    const n = (room.trvs || []).length;
    return this._details("devices", `Devices · ${n} valve${n === 1 ? "" : "s"}`, body);
  }

  /** A room's Settings tab. */
  _roomSettings(scope) {
    const values = this._values(scope);
    const groups = `<label class="f"><span>Group</span><select data-pick="group"><option value="">No group</option>
      ${this.cfg.groups.map((g) => `<option value="${esc(g.id)}" ${scope.room.group === g.id ? "selected" : ""}>${esc(g.name)}</option>`).join("")}</select></label>`;
    return `<div class="card">${this._presenceField(scope, values)}${groups}</div>
      ${this._usedCard(scope.room)}${this._whoCard(scope.room)}${this._devices(scope.room)}
      <b class="muted">Advanced · most people never need these</b>${this._advanced(scope, values)}`;
  }

  _groupSettings(scope) {
    const values = this._values(scope);
    const only = scope.group.share.length === 1 && scope.group.share[0] === "times";
    return `<button class="link" data-action="to" data-path="setup/rooms">‹ Rooms, floors & groups</button><h2 style="margin:0">${esc(scope.name)}</h2>
      ${scope.group.share.includes("presence") ? `<div class="card">${this._presenceField(scope, values)}</div>` : ""}
      ${only ? `<div class="banner">This group only shares times. Turn on more under Rooms, floors & groups.</div>` : ""}
      ${this._advanced(scope, values)}`;
  }

  _setupPage() {
    const back = `<button class="link" data-action="to" data-path="setup">‹ Setup</button>`;
    const house = this._scopeFrom("house");
    if (this.sub === "group") {
      const scope = this._scopeFrom(`g:${this.arg}`);
      return scope ? this._groupSettings(scope) : `${back}<p class="muted">That group no longer exists.</p>`;
    }
    const pages = {
      temps: ["Temperatures & default times", "Comfort, eco and the other types", () => `${this._typesCard()}
        <div class="card"><h2>House times</h2><span class="muted">Used by every room without its own.</span><button class="btn secondary" data-action="edittimes" data-scope="house">Edit house times ›</button></div>
        <div class="card">${this._presenceField(house, this._values(house))}</div>`],
      rooms: ["Rooms, floors & groups", "Add rooms, set their order and group them", () => `<div class="two"><button class="btn secondary" data-action="discover">Find rooms</button><button class="btn secondary" data-action="addroom">Add a room</button></div>
        <h2 style="margin:6px 0 0;font-size:18px">Rooms</h2>
        ${this.cfg.rooms.map((r) => menuRow(r.name, `${(r.trvs || []).length} valve${(r.trvs || []).length === 1 ? "" : "s"}${r.mode === "active" ? " · Live" : ""}`, `data-action="settingsfor" data-scope="r:${esc(r.id)}"`)).join("")}
        ${this._groupsPage()}`],
      boiler: ["Boiler & sensors", "Observe or Active, boiler switch, outside sensor", () => this._hubSettings("boiler")],
      access: ["People & access", "Who can open and change things", () => this._accessPage()],
      advanced: ["Advanced", "Warm-up, fault checks and valve behaviour", () => `${this._hubSettings("advanced")}<b class="muted">For every room without its own</b>${this._advanced(house, this._values(house))}`],
    };
    const page = pages[this.sub];
    if (!page) return Object.entries(pages).map(([k, [label, note]]) => menuRow(label, note, `data-action="to" data-path="setup/${k}"`)).join("");
    return `${back}<h2 style="margin:0">${esc(page[0])}</h2>${page[2]()}`;
  }

  _roomPage() {
    const r = this.cfg.rooms.find((x) => x.id === this.sub);
    if (!r) return `<button class="link" data-action="home">‹ Home</button><p class="muted">That room no longer exists.</p>`;
    const tab = this.arg || "times";
    const head = `<button class="link" data-action="home">‹ Home</button>
      <select data-pick="roompick" aria-label="Room">${this.cfg.rooms.map((x) => `<option value="${esc(x.id)}" ${x.id === r.id ? "selected" : ""}>${esc(x.name)}</option>`).join("")}</select>
      ${subTabs(ROOM_TABS, tab, "roomtab")}`;
    if (tab === "learning") return head + this._roomLearning(r.id);
    if (tab === "settings") return head + this._roomSettings(this._scopeFrom(`r:${r.id}`));
    return head + copySheet(this) + this._schedulePage();
  }

  _scheduleTab() {
    const gone = this.scope?.startsWith("m:") && !this._scopeFrom(this.scope); // removed or undone
    if (!this.sub || gone) return copySheet(this) + overviewPage(this);
    const scope = this._scopeFrom(this.scope) || this._scopeFrom("house");
    const title = scope.kind === "house" ? "House times" : scope.kind === "mode" ? `${scope.mode.name}: ${scope.at.place === "house" ? "Whole house" : scope.name}` : scope.name;
    return `<button class="link" data-action="to" data-path="schedule">‹ All schedules</button><h2 style="margin:0">${esc(title)}</h2>${copySheet(this)}${this._schedulePage()}`;
  }

  _insightsPage() {
    const tab = this.sub || "oil";
    const body = tab === "learning" ? this._learningList() : tab === "log" ? this._logPage() : this._savingsCards() + this._statsPage();
    return subTabs(INSIGHTS, tab) + body;
  }

  // ---- field builders

  _f(label, path, { type = "text", step, hint, options } = {}) {
    const v = getPath(this.cfg, path);
    const attrs = `data-path="${esc(path)}" data-type="${type}"`;
    const small = hint ? `<small>${esc(hint)}</small>` : "";
    if (type === "select") {
      return `<label class="f"><span>${esc(label)}</span><select ${attrs}>${options.map((o) => (Array.isArray(o) ? o : [o, o])).map(([o, text]) => `<option value="${esc(o)}" ${o === (v ?? "") ? "selected" : ""}>${esc(text)}</option>`).join("")}</select>${small}</label>`;
    }
    const shown = type === "list" ? (v || []).join(", ") : (v ?? "");
    return `<label class="f"><span>${esc(label)}</span><input ${attrs} type="${type === "number" ? "number" : "text"}" value="${esc(shown)}" ${step ? `step="${step}"` : ""}>${small}</label>`;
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
    input.nextElementSibling.innerHTML = found.map((e) => `<button data-action="pickentity" data-path="${esc(path)}" ${multi ? `data-multi="1"` : ""} data-id="${esc(e.id)}">${esc(e.name || e.id)}<small>${esc(e.id)}</small></button>`).join("")
      || `<small>Nothing matches.</small>`;
  }

  _hubSettings(part) {
    const h = (k) => `hub.${k}`;
    const active = this.cfg.hub.mode === "active";
    const num = (label, path, step = 1, hint) => this._f(label, path, { type: "number", step, hint });
    const control = `
    <div class="card"><h2>Control</h2>
      <span>Tempera is in <b>${active ? "Active" : "Observe"}</b> mode. ${active ? "It may control the boiler and any room marked Live." : "It only watches and records what it would do."}</span>
      ${active ? `<button class="btn" data-action="goobserve">Switch to Observe</button>` : `<button class="btn danger" data-action="goactive">Switch to Active…</button>`}
      <span class="muted">Takes effect when you press Save.</span></div>`;
    const reads = `${this._details("reads", "Where Tempera reads from", `
      ${this._pick("Outside temperature sensor", h("outdoor_entity"), ["sensor", "input_number"], { deviceClass: "temperature" })}
      ${this._pick("Weather forecast", h("weather_entity"), ["weather"], { hint: "Optional: used to predict the graphs" })}
      ${this._pick("Workday sensor", h("workday_entity"), ["binary_sensor"], { hint: "Tells Tempera which weekdays are bank holidays" })}
      ${this._f("Bank holidays use", "params.bank_holiday_follows", { type: "select", options: FOLLOW_OPTIONS })}
      ${this._f("Heating style", "params.heating_style", { type: "select", options: [["comfort", "Comfort first"], ["balanced", "Balanced"], ["save", "Save oil"]] })}
      ${num("Rooms join a warm-up starting within (min)", "params.team_window_minutes", 1, "Blank: set by the heating style. 0: off")}
      ${this._pick("Anyone home", h("anyone_home_entity"), ["binary_sensor", "input_boolean"], { hint: "Off: the house is Away" })}
      ${this._pick("Long absence", h("long_absence_entity"), ["binary_sensor", "input_boolean"], { hint: "Optional: on when nobody has been home for a long time" })}
      ${num("Burner litres per hour", h("oil_litres_per_hour"), 0.1, "For the oil estimate")}
      ${this._f("Ignore integrations", h("ignore_platforms"), { type: "list", hint: "Their entities are never offered as valves or thermometers" })}
      ${num("Keep the log for (days)", h("event_retention_days"))}`)}`;
    const checks = `${this._details("checks", "Fault checks and suggestions", `
      ${num("Valve not responding after (min)", "health.offline_minutes")}
      ${num("Count a valve as open from (%)", "health.open_pct")}
      ${num("Count a valve as shut up to (%)", "health.shut_pct")}
      ${num("Stuck valve: room over target by (°C)", "health.above_target", 0.1)}
      ${num("…for this long (min)", "health.above_minutes")}
      ${num("Judge warming over (min)", "health.window_minutes")}
      ${num("…if the boiler ran this share of it (0 to 1)", "health.boiler_share", 0.1)}
      ${num("Passing valve: warms by at least (°C)", "health.passing_rise", 0.1)}
      ${num("Not warming: rises by less than (°C)", "health.min_rise", 0.1)}
      ${num("Start timing again after a gap of (min)", "health.max_gap_minutes")}
      ${num("Valve battery is low at (%)", "health.battery_low_pct")}
      ${num("Stall: calling this long with no rise (min)", "watchdog.stall_minutes")}
      ${num("Stall: temperature must rise within (min)", "watchdog.rise_window_min")}
      ${num("Stall: by at least (°C)", "watchdog.min_rise", 0.1)}
      ${num("Stall: valves open under (%)", "watchdog.stalled_valve_pct")}
      ${num("Valve differs from what was asked by (%)", "watchdog.mismatch_points")}
      ${num("…for this long (min)", "watchdog.mismatch_minutes")}
      ${this._f("Boiler cycling suggestions", "antibounce.mode", { type: "select", options: [["suggest", "On"], ["off", "Off"]] })}
      ${num("Look back over (hours)", "antibounce.window_hours", 0.5)}
      ${num("Suggest after this many short gaps", "antibounce.trigger_count")}
      ${num("A gap is short under (min)", "antibounce.short_gap_min")}`)}`;
    const boiler = `${this._details("boiler", "Boiler", `
      ${this._pick("Boiler switch", "boiler.switch_entity", ["switch", "input_boolean"], { hint: "Leave empty to watch without switching the boiler" })}
      ${num("Rooms needed to fire", "boiler.activation_threshold")}
      ${num("Start delay (s)", "boiler.start_delay_s")}
      ${num("Minimum run (min)", "boiler.min_run_min", 1, "Stops the boiler switching on and off too often")}
      ${num("Minimum gap between runs (min)", "boiler.min_gap_min", 1, "Stops the boiler switching on and off too often")}
      ${num("Repeat the boiler on command every (s)", "boiler.keep_alive_s")}
      ${num("Turn the boiler off if Tempera stops responding for (s)", "boiler.heartbeat_timeout_s")}
      ${num("Valve % open before a room can call", "boiler.min_valve_pct")}
      ${num("Short run is under (min)", "boiler.short_run_min")}
      ${num("Relay turns itself off after (min without Home Assistant)", "boiler.offline_cutoff_min", 1, "Only changes how run time is counted after an outage. 0 if your relay has no such cut-off")}`)}`;
    const rest = `${this._details("behaviour", "Heating behaviour (whole house)", `
      ${num("Evening coast: stop this many min before a drop", "params.coast_minutes")}
      ${num("…only when outside is at least (°C)", "params.coast_outdoor_temp", 0.5)}
      ${num("Keep-warm temperature (°C)", "params.trickle_target", 0.5)}
      ${num("Keep-warm starts this many min before a rise", "params.trickle_lead_minutes")}
      ${num("Keep-warm carries on until this far above its temperature (°C)", "params.trickle_hysteresis", 0.1)}
      ${num("Longest warm-up (min)", "params.preheat_cap_minutes")}
      ${num("Warm-up looks ahead (min)", "params.preheat_horizon_minutes")}
      ${num("Cold below (°C)", "params.cold_outdoor_below", 0.5)}
      ${num("Warm-up multiplier when cold", "params.cold_multiplier", 0.1)}
      ${num("Boost holds for (min)", "params.boost_hold_minutes")}
      ${num("Return from holiday: warm-up multiplier", "params.holiday_return_margin", 0.1, "Allows for a house that has cooled right through")}
      ${num("Return from holiday: start at most (hours) before", "params.holiday_return_max_hours")}
      ${num("Return from holiday: ignore presence sensors for (min)", "params.holiday_return_grace_minutes")}
      ${num("Warm-up when the room temperature is unknown (min)", "params.unknown_temp_lead_minutes")}
      ${num("No heating when outside is within (°C) of the target", "params.cutout_margin", 0.5)}
      ${num("…judged on outside temperature averaged over (hours)", "params.cutout_smoothing_hours", 0.5, "0: the latest reading")}
      ${num("Skip warm-up if forecast high is at least (°C)", "params.forecast_skip_preheat_high", 0.5, "Not used yet")}`)}
    ${this._details("commands", "Valve commands", `
      ${num("Repeat an unanswered valve command after (s)", "driver.resend_seconds")}
      ${num("A radiator temperature this close counts as correct (°C)", "driver.setpoint_tolerance", 0.1)}
      ${this._f("Radiators show", "driver.setpoint_strategy", { type: "select", options: [["room_setpoint", "The room's temperature"], ["max_when_demand", "35° when heating, 4° when not"]] })}
      ${num("Lock switches turn off after (hours)", "driver.lock_hours", 0.5, "0: stays on until you turn it off")}
      ${num("Exercise an idle valve after (days)", "driver.exercise_days", 1, "0: never. Done with the boiler off")}
      ${num("…for (min)", "driver.exercise_minutes")}
      ${num("…starting from (hour of day)", "driver.exercise_hour")}`)}`;
    return part === "boiler" ? control + reads + boiler : rest + checks;
  }

  // ---------------------------------------------------------------- log, stats, access

  _logPage() {
    const opts = `<option value="">All rooms</option>${this.cfg.rooms.map((r) => `<option value="${esc(r.id)}" ${r.id === this.logRoom ? "selected" : ""}>${esc(r.name)}</option>`).join("")}`;
    const rows = groupEvents(this.events).map((e, i) => `<div class="setting evmsg"><span class="muted">${esc(fmtDateTime(e.ts))}${e.room ? ` · ${esc(this.cfg.rooms.find((r) => r.id === e.room)?.name || e.room)}` : ""}${e.count > 1 ? ` · ${e.count} times` : ""}</span>
      <span>${esc(e.message)}</span>${Object.keys(e.data || {}).length ? `<details class="tip" data-key="ev:${i}"><summary>Details</summary><pre>${esc(e.kind)} ${esc(JSON.stringify(e.data))}</pre></details>` : ""}</div>`).join("");
    return `<div class="wrap" style="flex-wrap:nowrap"><select data-pick="logroom" aria-label="Room">${opts}</select><button class="btn secondary" data-action="reloadlog">Refresh</button></div>
      <div class="card">${rows || `<span class="muted">No events yet.</span>`}</div>`;
  }

  _statsPage() {
    const days = this.rollups || [];
    const lph = this.cfg.hub.oil_litres_per_hour;
    const row = (d) => `<tr><td>${esc(d.date)}</td><td class="num">${d.boiler_starts}</td><td class="num">${Math.round(d.boiler_run_minutes)}</td>
      <td class="num">${d.actual_boiler_starts}</td><td class="num">${Math.round(d.actual_boiler_run_minutes)}</td><td class="num">${lph ? ((d.actual_boiler_run_minutes / 60) * lph).toFixed(1) : "–"}</td></tr>`;
    const roomMin = {};
    for (const d of days) for (const [r, m] of Object.entries(d.room_demand_minutes || {})) roomMin[r] = (roomMin[r] || 0) + m;
    const keepMin = {};
    for (const d of days) for (const [r, m] of Object.entries(d.keep_warm_minutes || {})) keepMin[r] = (keepMin[r] || 0) + m;
    const keepRun = days.reduce((t, d) => t + (d.keep_warm_boiler_minutes || 0), 0);
    const at = (id) => this.cfg.rooms.findIndex((r) => r.id === id); // same order as everywhere else
    const name = (id) => this.cfg.rooms.find((r) => r.id === id)?.name || id;
    return `<div class="card"><h2>Boiler, last ${days.length} days</h2>
      <span class="muted">"Would" is Tempera's own logic. "Actual" is the real boiler switch. Oil is estimated from actual run time${lph ? "" : " (set litres per hour under Setup, Boiler & sensors)"}.</span>
      <div class="between"><span>Run only for keep warm</span><b>${Math.round(keepRun)} min${lph ? ` · ${((keepRun / 60) * lph).toFixed(1)} L` : ""}</b></div>
      <span class="muted">Actual run time when every room asking for heat was on keep warm. Counted from version 0.19.0.</span>
      <div class="scroll"><table><tr><th>Date</th><th class="num">Would: starts</th><th class="num">min</th><th class="num">Actual: starts</th><th class="num">min</th><th class="num">L</th></tr>${days.map(row).join("")}</table></div></div>
      <div class="card"><h2>Minutes each room asked for heat</h2><span class="muted">Keep warm is part of the total. It is counted from version 0.19.0, and added when the room stops asking for heat.</span><table>${Object.keys(roomMin).length ? `<tr><th>Room</th><th class="num">Total</th><th class="num">Keep warm</th></tr>` : ""}${Object.entries(roomMin).sort((a, b) => at(a[0]) - at(b[0])).map(([r, m]) => `<tr><td>${esc(name(r))}</td><td class="num">${Math.round(m)}</td><td class="num">${Math.round(keepMin[r] || 0)}</td></tr>`).join("") || `<tr><td class="muted">Nothing yet.</td></tr>`}</table></div>`;
  }

  _accessPage() {
    if (!this.users || !this.perms) return `<div class="banner warn">Only Home Assistant administrators can change who has access.</div>`;
    const box = (attrs, on, text) => `<label class="f check"><input type="checkbox" ${attrs} ${on ? "checked" : ""}><span>${esc(text)}</span></label>`;
    const people = this.users.filter((u) => !u.is_admin);
    const admins = people.map((u) => box(`data-action="togglegrant" data-user="${esc(u.id)}"`, this.adminUsers.includes(u.id), u.name)).join("") || `<span class="muted">Everyone here is already an administrator.</span>`;
    const b = (perm, extra) => `data-action="perm-box" data-perm="${perm}" ${extra}`;
    const groups = Object.entries(this.perms.groups).map(([name, members]) => `<div class="setting"><div class="between"><b>${esc(name)}</b><button class="link" data-action="delusergroup" data-name="${esc(name)}">Delete</button></div>
      <div class="fields">${people.map((u) => box(b("member", `data-name="${esc(name)}" data-value="${esc(u.id)}"`), members.includes(u.id), u.name)).join("")}</div></div>`).join("");
    const whos = [["everyone", "Everyone"], ...Object.keys(this.perms.groups).map((n) => [`group:${n}`, `Group: ${n}`]), ...people.map((u) => [`user:${u.id}`, u.name])];
    const grants = this.perms.grants.map((g, i) => `<div class="setting">
      <div class="wrap" style="flex-wrap:nowrap"><select data-path="__grant.${i}" aria-label="Who">${whos.map(([v, t]) => `<option value="${esc(v)}" ${v === g.who ? "selected" : ""}>${esc(t)}</option>`).join("")}</select><button class="link" data-action="delgrant" data-idx="${i}">Remove</button></div>
      <span class="muted">May</span><div class="fields">${PERMS.map(([k, t]) => box(b("can", `data-idx="${i}" data-value="${k}"`), g.can.includes(k), t)).join("")}</div>
      <span class="muted">In</span><div class="fields">${box(b("allrooms", `data-idx="${i}"`), g.rooms === "all", "All rooms")}
        ${g.rooms === "all" ? "" : this.cfg.rooms.map((r) => box(b("room", `data-idx="${i}" data-value="${esc(r.id)}"`), g.rooms.includes(r.id), r.name)).join("")}</div></div>`).join("");
    return `<div class="card"><h2>Who can open these settings</h2>${admins}</div>
      <div class="card"><h2>What people can change</h2><span class="muted">Each line adds permissions. Administrators can always change everything.</span>
        <b>Groups of people</b>${groups}<button class="btn secondary" data-action="addusergroup">Add a group of people</button>
        <b>Permissions</b>${grants}
        <div class="two"><button class="btn secondary" data-action="addgrant">Add permission</button><button class="btn" data-action="saveperms">Save permissions</button></div></div>`;
  }

  // ---------------------------------------------------------------- render

  _helpKey() {
    if (this.page === "schedule") return this.sub ? "schedule" : "schedules";
    if (this.page === "modes") return this.sub ? "mode" : "modes";
    if (this.page === "insights") return this.sub || "oil";
    if (this.page === "setup") return this.sub || "setup";
    return this.arg === "learning" ? "learning" : this.arg === "settings" ? "room" : "schedule";
  }

  _render() {
    if (!this._hass) return;
    // "__grant.N" selects belong to the permissions, not the heating settings
    if (this.cfg?.__grant) {
      for (const [i, who] of Object.entries(this.cfg.__grant)) if (this.perms?.grants[i]) this.perms.grants[i].who = who;
      delete this.cfg.__grant;
    }
    let body;
    if (this.denied) body = `<div class="banner err">You do not have access to these settings. Ask a Home Assistant administrator to add you under Setup → People & access.</div>`;
    else if (!this.cfg) body = this.msg ? `<div class="banner err">${esc(this.msg.text)}</div>` : `<p class="muted">Loading…</p>`;
    else {
      const msg = this.msg ? `<div class="banner ${this.msg.kind === "ok" ? "ok" : this.msg.kind === "err" ? "err" : "warn"}">${esc(this.msg.text)}</div>` : "";
      const live = this.cfg.hub.mode === "active" ? `<div class="banner warn">Active: Tempera may control the boiler and rooms marked Live.</div>` : "";
      const page = { schedule: () => this._scheduleTab(), room: () => this._roomPage(), modes: () => (this.sub ? modePage(this, this.sub) : modesPage(this)), insights: () => this._insightsPage(), setup: () => this._setupPage() }[this.page]();
      const save = this.dirty || this.busy
        ? `<div class="savebar"><button class="btn secondary" data-action="revert">Undo changes</button><button class="btn" data-action="save" ${this.busy ? "disabled" : ""}>${this.busy ? "Working…" : "Save"}</button></div>` : "";
      body = msg + live + helpPanel(this._helpKey(), this.helpOpen) + page + save;
    }
    const tab = this.page === "room" ? "home" : this.page;
    const y = window.scrollY;
    const html = `<style>${STYLE}</style>${this._header("Tempera", this.helpOpen)}${this.denied ? "" : this._nav(tab)}<main class="${this.page === "schedule" ? "" : "form"}">${body}</main>`;
    keepState(this.shadowRoot, () => { this.shadowRoot.innerHTML = html; });
    if (window.scrollY !== y) window.scrollTo(0, y);
    this._menu();
  }
}
