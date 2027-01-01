/* Shared helpers for the Tempera panels. Plain ES module, no build step, no DOM needed for the logic. */

export const DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun", "bank_holiday"];
export const DAY_LABEL = {
  mon: "Monday", tue: "Tuesday", wed: "Wednesday", thu: "Thursday", fri: "Friday",
  sat: "Saturday", sun: "Sunday", bank_holiday: "Bank holiday",
};
export const WEEK = DAYS.slice(0, 7);
export const SHORT = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
export const MODES = ["comfort", "eco", "boost", "frost"];
const BUILT_IN = [...MODES, "trickle", "setpoint"];
export const CONTEXTS = ["home", "away", "holiday"];
export const FOLLOW_OPTIONS = [...WEEK.map((d) => [d, `${DAY_LABEL[d]}'s times`]), ["own", "Their own times"]];

export const cap = (s) => (s ? s[0].toUpperCase() + s.slice(1) : "");
export const clone = (v) => (v === undefined ? undefined : JSON.parse(JSON.stringify(v)));
export const same = (a, b) => JSON.stringify(a ?? null) === JSON.stringify(b ?? null);
export const esc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

/** Built-in modes first, then the ones people created. */
export const modeNames = (cfg) => [...new Set([...MODES, ...Object.keys(cfg?.params?.house_temps || {})])];
/** The types offered for a time range: boost is manual only. */
export const scheduleTypes = (cfg) => modeNames(cfg).filter((m) => m !== "boost");

export function newModeError(name, existing) {
  if (!/^[A-Za-z][A-Za-z0-9 _-]{0,23}$/.test(name)) return "Start with a letter; use letters, numbers, spaces, - and _ (up to 24).";
  if ([...existing, ...BUILT_IN].some((m) => m.toLowerCase() === name.toLowerCase())) return "That name is already used.";
  return null;
}

/** Names of everything whose times use a mode. */
/** What a house mode says at one place, the way the engine reads it: the mode before what it starts from,
 * and within each the room, then its group, floor and the whole house. `found` is null for the normal schedule. */
export function modeSetting(modes, modeId, { room, group, floor } = {}) {
  const seen = new Set();
  let mode = modes.find((m) => m.id === modeId);
  while (mode && !seen.has(mode.id)) {
    seen.add(mode.id);
    const places = [["rooms", room], ["groups", group], ["floors", floor]];
    for (const [scope, key] of places) {
      const found = key ? mode[scope]?.[key] : null;
      if (found) return { found: found.follow ? null : found, mode, scope };
    }
    if (mode.house) return { found: mode.house.follow ? null : mode.house, mode, scope: "house" };
    const base = mode.base;
    mode = modes.find((m) => m.id === base);
  }
  return { found: null, mode: null, scope: null };
}

/** Which temperature column a mode uses. */
export function modeContext(modes, modeId) {
  const seen = new Set();
  let mode = modes.find((m) => m.id === modeId);
  while (mode && !seen.has(mode.id)) {
    if (mode.context) return mode.context;
    seen.add(mode.id);
    const base = mode.base;
    mode = modes.find((m) => m.id === base);
  }
  return "home";
}

/** Any setting as a week of times, to show it or to start editing from it. */
export function asWeek(setting) {
  if (setting.week) return clone(setting.week);
  if (!setting.ranges) return { ranges: {}, base: setting.target };
  const ranges = Object.fromEntries([...WEEK, "bank_holiday"].map((d) => [d, clone(setting.ranges)]));
  return { ranges, base: setting.base ?? "eco", bank_holiday_follows: "own" };
}

export function roomsUsing(cfg, mode) {
  const uses = (s) => !!s && (s.base === mode || s.unoccupied_mode === mode || Object.values(Array.isArray(s.ranges) ? { all: s.ranges } : s.ranges || {}).some((rows) => rows.some((x) => x[2] === mode)));
  return [
    ...(uses(cfg.room_defaults) ? ["the house defaults"] : []),
    ...(cfg.groups || []).filter((g) => uses(g.settings)).map((g) => `the ${g.name} group`),
    ...(cfg.rooms || []).filter(uses).map((r) => r.name),
    ...(cfg.house_modes || []).filter((m) => [m.house, ...["rooms", "groups", "floors"].flatMap((k) => Object.values(m[k] || {}))]
      .some((s) => !!s && (s.target === mode || uses(s) || uses(s.week)))).map((m) => `the ${m.name} mode`),
  ];
}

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

export const parseList = (text) => String(text || "").split(",").map((s) => s.trim()).filter(Boolean);

export function slugify(name) {
  return String(name).toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "") || "room";
}

/** Make a draft config safe to send: drop blanks the backend cannot parse. */
export function normalise(cfg) {
  const c = clone(cfg);
  const tidy = (s) => {
    for (const [m, v] of Object.entries(s.valve_limits || {})) {
      const lo = v?.[0], hi = v?.[1];
      if (lo == null && hi == null) delete s.valve_limits[m];
      else s.valve_limits[m] = [lo ?? 0, hi ?? 100];
    }
    for (const [m, cols] of Object.entries(s.temp_overrides || {})) {
      for (const [k, v] of Object.entries(cols || {})) if (v == null) delete cols[k];
      if (!Object.keys(cols || {}).length) delete s.temp_overrides[m];
    }
    for (const [d, rows] of Object.entries(s.ranges || {})) {
      s.ranges[d] = (rows || []).filter((x) => x[0] && x[1]).map(([a, b, v]) => {
        const t = String(v ?? "").trim();
        return [a, b, t === "" ? "comfort" : isNaN(Number(t)) ? t : Number(t)];
      });
    }
    // Blank boxes mean "use the default", so leave them out rather than sending null.
    for (const [k, v] of Object.entries(s)) {
      if (k !== "area_id" && (v === null || v === "" || v === undefined)) delete s[k];
    }
  };
  if (c.room_defaults) tidy(c.room_defaults);
  for (const g of c.groups || []) tidy((g.settings ||= {}));
  for (const r of c.rooms || []) {
    tidy(r);
    if (r.trvs) {
      r.trvs = r.trvs.filter((t) => t.climate).map((t) => ({
        climate: t.climate, opening_number: t.opening_number || null, closing_number: t.closing_number || null,
      }));
    }
  }
  const h = c.hub || {};
  for (const k of ["outdoor_entity", "weather_entity", "workday_entity", "long_absence_entity", "anyone_home_entity", "holiday_entity"]) {
    if (h[k] === "") h[k] = null;
  }
  if (c.boiler && c.boiler.switch_entity === "") c.boiler.switch_entity = null;
  return c;
}

// ------------------------------------------------------------------ inheritance

export const groupOf = (cfg, room) => (cfg.groups || []).find((g) => g.id === room?.group) || null;
export const sharedKeys = (shared, group) => (group?.share || []).flatMap((name) => shared[name] || []);

/** What a room would use if it set nothing itself: built-in values, house defaults, then its group. */
export function inherited(cfg, builtin, shared, room) {
  const out = { ...clone(builtin), ...clone(cfg.room_defaults || {}) };
  const group = groupOf(cfg, room);
  for (const k of sharedKeys(shared, group)) if (group.settings?.[k] !== undefined) out[k] = clone(group.settings[k]);
  return out;
}

export function effective(cfg, builtin, shared, room) {
  const out = inherited(cfg, builtin, shared, room);
  for (const [k, v] of Object.entries(room || {})) if (v !== undefined) out[k] = clone(v);
  return out;
}

/** Where a room's value comes from: "room", "group" or "house". */
export function sourceOf(cfg, shared, room, key) {
  if (room[key] !== undefined) return "room";
  const group = groupOf(cfg, room);
  if (group && sharedKeys(shared, group).includes(key) && group.settings?.[key] !== undefined) return "group";
  return "house";
}

const seed = (cfg, builtin, shared, room, group, categories) => {
  const from = effective(cfg, builtin, shared, room);
  group.settings ||= {};
  for (const name of categories) {
    if ((shared[name] || []).some((k) => group.settings[k] !== undefined)) continue;
    for (const k of shared[name] || []) {
      if (from[k] !== undefined && from[k] !== null && !same(from[k], builtin[k])) group.settings[k] = clone(from[k]);
    }
  }
};
const follow = (shared, room, categories) => {
  for (const name of categories) for (const k of shared[name] || []) delete room[k];
};
/** Keep what a room does now when it stops following a group. */
const keep = (cfg, builtin, shared, room, categories) => {
  const now = effective(cfg, builtin, shared, room);
  const without = inherited(cfg, builtin, shared, { ...room, group: undefined });
  for (const name of categories) {
    for (const k of shared[name] || []) {
      if (now[k] !== null && now[k] !== undefined && !same(now[k], without[k])) room[k] = now[k];
    }
  }
};

export function leaveGroup(cfg, builtin, shared, room) {
  const group = groupOf(cfg, room);
  if (group) keep(cfg, builtin, shared, room, group.share);
  delete room.group;
}

export function joinGroup(cfg, builtin, shared, room, groupId) {
  leaveGroup(cfg, builtin, shared, room);
  const group = cfg.groups.find((g) => g.id === groupId);
  seed(cfg, builtin, shared, room, group, group.share);
  follow(shared, room, group.share);
  room.group = groupId;
}

export function setShare(cfg, builtin, shared, group, category, on) {
  const members = cfg.rooms.filter((r) => r.group === group.id);
  if (on) {
    if (members[0]) seed(cfg, builtin, shared, members[0], group, [category]);
    group.share = [...new Set([...group.share, category])];
    for (const r of members) follow(shared, r, [category]);
  } else {
    for (const r of members) keep(cfg, builtin, shared, r, [category]);
    group.share = group.share.filter((c) => c !== category);
  }
}

/** Rooms in a group that have their own value for something the group shares. */
export function ownValues(shared, room, category) {
  return (shared[category] || []).some((k) => room[k] !== undefined);
}

// ------------------------------------------------------------------ times

export const toMin = (t) => {
  const [h, m] = String(t).split(":").map(Number);
  return h * 60 + (m || 0);
};
export const hhmm = (min) => {
  const m = ((Math.round(min) % 1440) + 1440) % 1440;
  return `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
};

/** Stored rows -> [{s, e, t}] in minutes, sorted. An end past 1440 runs into the next day. */
export function toList(rows) {
  return (rows || []).map(([a, b, t]) => {
    const s = toMin(a);
    let e = toMin(b) || 1440;
    if (e <= s) e += 1440;
    return { s, e, t: t ?? "comfort" };
  }).sort((x, y) => x.s - y.s);
}
export const toRows = (list) => list.map((x) => [hhmm(x.s), hhmm(x.e), x.t]);

export const SNAP = 15;
const snap = (v) => Math.round(v / SNAP) * SNAP;

/** Move one range without overlapping its neighbours. The last one may run past midnight. */
export function moveRange(list, i, start, end) {
  const last = list.length - 1;
  const lo = i > 0 ? list[i - 1].e : Math.max(0, list[last].e - 1440);
  const hi = i < last ? list[i + 1].s : 1440 + (last > 0 ? list[0].s : 1440);
  const length = end - start;
  const s = Math.max(lo, Math.min(snap(start), Math.min(hi, 1440) - SNAP));
  let e = Math.max(snap(end), s + SNAP);
  e = Math.min(e, hi, s + 1440 - SNAP, i < last ? 1440 : hi);
  if (length <= 0) e = s + SNAP;
  const out = list.map((x) => ({ ...x }));
  out[i] = { ...out[i], s, e };
  return out;
}

/** A new hour in the biggest gap, or the list unchanged if there is no room. */
export function addRange(list, type = "comfort") {
  const gaps = [];
  let from = list.length ? Math.max(0, list[list.length - 1].e - 1440) : 0;
  for (const x of list) {
    gaps.push([from, x.s]);
    from = x.e;
  }
  gaps.push([from, 1440]);
  const gap = gaps.sort((a, b) => b[1] - b[0] - (a[1] - a[0]))[0];
  if (!gap || gap[1] - gap[0] < 60) return { list, index: -1 };
  const s = Math.max(gap[0], Math.min(720, gap[1] - 60));
  const out = [...list, { s, e: s + 60, t: type }].sort((a, b) => a.s - b.s);
  return { list: out, index: out.findIndex((x) => x.s === s) };
}

export const DAY_MODES = {
  single: { label: "Every day the same", tabs: [["Every day", WEEK]] },
  weekday_weekend: { label: "Weekdays + weekend", tabs: [["Mon–Fri", WEEK.slice(0, 5)], ["Sat–Sun", ["sat", "sun"]]] },
  weekday_sat_sun: { label: "Weekdays, Sat, Sun", tabs: [["Mon–Fri", WEEK.slice(0, 5)], ["Saturday", ["sat"]], ["Sunday", ["sun"]]] },
  seven: { label: "All 7 days", tabs: WEEK.map((d, i) => [SHORT[i], [d]]) },
};

/** True if this way of grouping days can show these ranges without losing anything. */
export function fitsMode(ranges, mode) {
  return DAY_MODES[mode].tabs.every(([, days]) => days.every((d) => same(ranges?.[d] || [], ranges?.[days[0]] || [])));
}
export const inferDayMode = (ranges) => Object.keys(DAY_MODES).find((m) => fitsMode(ranges, m)) || "seven";

/** The ranges regrouped: each new tab takes its first day's times. */
export function regroup(ranges, mode) {
  const out = clone(ranges || {});
  for (const [, days] of DAY_MODES[mode].tabs) for (const d of days) out[d] = clone(ranges?.[days[0]] || []);
  return out;
}

// ------------------------------------------------------------------ temperature types

export function typeTemp(cfg, settings, target, context = "home") {
  if (typeof target === "number" || (target !== "" && !isNaN(Number(target)))) return Number(target);
  return settings?.temp_overrides?.[target]?.[context] ?? cfg.params?.house_temps?.[target]?.[context] ?? 14;
}
export function nearestType(cfg, settings, types, temp, context) {
  const off = (t) => Math.abs(typeTemp(cfg, settings, t, context) - temp);
  return types.reduce((best, t) => (off(t) < off(best) ? t : best), types[0]);
}
const COLOURS = { comfort: "#b23c00", boost: "#c62828", trickle: "#8a5a00", setpoint: "#6a1b9a", eco: "#2e7d32", frost: "#1565c0" };
const SPARE = ["#8a5a00", "#00695c", "#ad1457", "#455a64"];
/** 120 -> "2 hours", 90 -> "90 min". */
export function duration(minutes) {
  const m = Number(minutes) || 120;
  return m % 60 ? `${m} min` : `${m / 60} hour${m === 60 ? "" : "s"}`;
}
export function typeColour(name) {
  const key = String(name ?? "").toLowerCase();
  if (COLOURS[key]) return COLOURS[key];
  return SPARE[[...key].reduce((a, c) => a + c.charCodeAt(0), 0) % SPARE.length];
}

// ------------------------------------------------------------------ repeating days

const DAY_MS = 86400000;
const parseDay = (iso) => Date.parse(`${iso}T00:00:00Z`);
const isoDay = (t) => new Date(t).toISOString().slice(0, 10);
const weekday = (t) => (new Date(t).getUTCDay() + 6) % 7;
export const niceDay = (iso) => {
  const t = parseDay(iso);
  return `${SHORT[weekday(t)]} ${new Date(t).getUTCDate()} ${MONTHS[new Date(t).getUTCMonth()]}`;
};
export const addDays = (iso, n) => isoDay(parseDay(iso) + n * DAY_MS);

/** The older "anchor Saturday, every N days" rule written the new way. */
export function asRepeat(rule) {
  if (rule?.days?.length) return rule;
  const anchor = rule?.anchor || isoDay(Date.now());
  return {
    anchor: addDays(anchor, -1), days: [4, 5, 6], every_weeks: Math.max(1, Math.round((rule?.period_days || 14) / 7)),
    first_day_evening_only: true, last_day_morning_only: true, bank_holidays: true, skip: [], extra: [],
  };
}

/** The next few stays as {dates, skipped}. Bank holiday stretching is applied by Tempera, not shown here. */
export function upcomingStays(rule, today, count = 4) {
  const days = [...(rule.days || [])].sort((a, b) => a - b);
  if (!days.length) return [];
  const every = rule.every_weeks || 1;
  const anchor = parseDay(rule.anchor);
  const first = anchor - weekday(anchor) * DAY_MS;
  const now = parseDay(today);
  const thisWeek = now - weekday(now) * DAY_MS;
  let n = Math.round((thisWeek - first) / (7 * DAY_MS));
  n -= ((n % every) + every) % every;
  const out = [];
  for (let i = 0; i < 60 && out.length < count; i++, n += every) {
    const dates = days.map((d) => isoDay(first + (n * 7 + d) * DAY_MS));
    if (dates[dates.length - 1] < today) continue;
    out.push({ dates, skipped: dates.every((d) => (rule.skip || []).includes(d)) });
  }
  return out;
}
export const stayLabel = (dates) => (dates.length === 1 ? niceDay(dates[0]) : `${niceDay(dates[0])} – ${niceDay(dates[dates.length - 1])}`);

export function repeatSummary(rule) {
  const days = [...(rule.days || [])].sort((a, b) => a - b);
  if (!days.length) return "Pick at least one day.";
  const every = rule.every_weeks || 1;
  return `Every ${every === 1 ? "week" : `${every} weeks`} on ${days.map((d) => SHORT[d]).join(", ")}. Other days it stays at its rest-of-day temperature.`;
}

// ------------------------------------------------------------------ permissions for everyone

export const PERMS = [["boost", "Boost"], ["temporary", "Change temperature for a while"], ["levels", "Change type temperatures"], ["times", "Change times"]];

export function everyoneCan(perms, roomId) {
  const out = new Set();
  for (const g of perms.grants || []) if (g.who === "everyone" && (g.rooms === "all" || g.rooms.includes(roomId))) g.can.forEach((c) => out.add(c));
  return out;
}

export function setEveryone(perms, roomIds, roomId, component, on) {
  const rooms = {};
  for (const [c] of PERMS) rooms[c] = new Set(roomIds.filter((r) => everyoneCan(perms, r).has(c)));
  on ? rooms[component].add(roomId) : rooms[component].delete(roomId);
  const grants = (perms.grants || []).filter((g) => g.who !== "everyone");
  for (const [c] of PERMS) {
    if (!rooms[c].size) continue;
    grants.push({ who: "everyone", rooms: rooms[c].size === roomIds.length ? "all" : [...rooms[c]], can: [c] });
  }
  return { ...perms, grants };
}

// ------------------------------------------------------------------ formatting and graphs

export const fmtTemp = (v) => (v == null ? "–" : `${Number(v).toFixed(1)}°`);
export const advanceLabel = (r) => (r.advanced ? "Cancel advance"
  : r.advance_to ? `Advance to ${r.advance_to.name ? cap(r.advance_to.name) : `${Math.round(r.advance_to.temp * 10) / 10}°`}` : null);
/** The type in force: the one a person chose, else the scheduled one when nothing overrides it. */
export const activeType = (r) => (r.override_until ? r.override_mode : r.boost_until ? null : r.type);
export const fmtSet = (v) => (v == null ? "–" : `${Math.round(v * 10) / 10}°`);
export const fmtTime = (iso) => (iso ? new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : "");
export const fmtDateTime = (iso) => (iso ? new Date(iso).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit" }) : "");

/** The value in force at a minute from [[minute, value]] rows. */
export function valueAt(rows, minute, maxAge = Infinity) {
  let found = null;
  for (const [m, v] of rows || []) {
    if (m > minute) break;
    found = [m, v];
  }
  return found && minute - found[0] <= maxAge ? found[1] : null;
}

/** An SVG graph of one room's day, as returned by tempera/day. */
export function dayGraph(day, { width = 346, height = 70, axes = false, cursor = null, label = "" } = {}) {
  if (!day) return `<svg viewBox="0 0 ${width} ${height}" width="100%" height="${height}"></svg>`;
  const left = axes ? 26 : 0, top = axes ? 8 : 2, bottom = height - (axes ? 20 : 2);
  const values = [
    ...(day.plan || []).map((r) => r[1]), ...(day.actual || []).map((r) => r[1]), ...(day.predicted || []).map((r) => r[1]),
    ...(day.outdoor || []).map((r) => r[1]), ...(day.predicted_outdoor || []).map((r) => r[1]),
  ].filter((v) => v != null);
  const lo = values.length ? Math.floor((Math.min(...values) - 1) / 5) * 5 : 0;
  const hi = values.length ? Math.ceil((Math.max(...values) + 1) / 5) * 5 : 25;
  const x = (m) => (left + (Math.max(0, Math.min(1440, m)) / 1440) * (width - left)).toFixed(1);
  const y = (v) => (bottom - ((v - lo) / (hi - lo || 1)) * (bottom - top)).toFixed(1);
  const line = (rows) => {
    let d = "", last = null;
    for (const [m, v] of rows || []) {
      if (v == null) continue;
      d += `${last === null || m - last > 90 ? "M" : "L"}${x(m)} ${y(v)}`;
      last = m;
    }
    return d;
  };
  const plan = (day.plan || []).map((r, i) => (i ? `H${x(r[0])}V${y(r[1])}` : `M${x(r[0])} ${y(r[1])}`)).join("") + (day.plan?.length ? `H${x(1440)}` : "");
  const blocks = (...lists) => lists.flatMap((l) => l || [])
    .map(([a, b]) => `M${x(a)} ${top}H${x(b)}V${bottom}H${x(a)}z`).join("");
  const shade = blocks(day.heating, day.predicted_heating);
  const keep = blocks(day.keep_warm);
  const path = (d, colour, w, dash) => (d ? `<path d="${d}" fill="none" stroke="${colour}" stroke-width="${w}"${dash ? ` stroke-dasharray="${dash}"` : ""}/>` : "");
  let grid = "";
  if (axes) {
    for (let v = lo; v <= hi; v += 5) grid += `<path d="M${left} ${y(v)}H${width}" class="grid"/><text x="0" y="${Number(y(v)) + 4}">${v}°</text>`;
    for (const h of [0, 6, 12, 18, 24]) grid += `<text x="${Math.min(width - 14, Math.max(left, Number(x(h * 60)) - 7))}" y="${height - 4}">${String(h).padStart(2, "0")}</text>`;
  }
  const at = cursor ?? day.now_min;
  return `<svg class="graph" viewBox="0 0 ${width} ${height}" width="100%" role="img" aria-label="${esc(label || "Planned, room and outside temperatures")}">
    ${shade ? `<path d="${shade}" class="heat"/>` : ""}${keep ? `<path d="${keep}" class="keepwarm"/>` : ""}${grid}
    ${path(line(day.outdoor), "var(--tp-out)", 1.5)}${path(line(day.predicted_outdoor), "var(--tp-out)", 1.5, "4 3")}
    ${path(plan, "var(--tp-plan)", 2)}${path(line(day.actual), "var(--tp-room)", 2.2)}${path(line(day.predicted), "var(--tp-room)", 2.2, "5 4")}
    ${at == null ? "" : `<path d="M${x(at)} ${top}V${bottom}" class="now"/>`}</svg>`;
}

// ------------------------------------------------------------------ styles

export const STYLE = `
  :host { display:block; min-height:100vh; background:var(--primary-background-color); color:var(--primary-text-color);
          font-family:var(--paper-font-body1_-_font-family, Roboto, sans-serif);
          --tp-plan:#d9480f; --tp-room:var(--primary-color, #0b57d0); --tp-out:#8a9099; --tp-keep:#ab47bc; }
  * { box-sizing:border-box; }
  header { display:flex; align-items:center; gap:12px; padding:8px 12px; min-height:56px; background:var(--app-header-background-color, var(--primary-color));
           color:var(--app-header-text-color, #fff); position:sticky; top:0; z-index:5; }
  header h1 { font-size:20px; font-weight:400; margin:0; flex:1; }
  header button { background:rgba(255,255,255,.18); color:inherit; border:0; border-radius:8px; padding:10px 14px; cursor:pointer; font:inherit; }
  header button:disabled { opacity:.5; cursor:default; }
  nav { display:flex; background:var(--card-background-color,#fff); border-bottom:1px solid var(--divider-color); }
  nav button { flex:1; padding:14px 0 11px; background:none; border:0; border-bottom:3px solid transparent; font:inherit; color:var(--secondary-text-color); cursor:pointer; }
  nav button.active { color:var(--primary-text-color); font-weight:700; border-bottom-color:var(--primary-color); }
  /* every tab is the same width so nothing jumps between them; forms stay readable inside it */
  main { padding:12px; max-width:1400px; margin:0 auto; display:flex; flex-direction:column; gap:10px; }
  main.form > * { width:100%; max-width:900px; box-sizing:border-box; }
  .roomgrid { display:grid; grid-template-columns:repeat(auto-fill, minmax(min(400px, 100%), 1fr)); gap:10px; align-items:start; }
  .roomgrid > h3 { grid-column:1 / -1; }
  .banner { padding:10px 14px; border-radius:10px; background:var(--card-background-color,#fff); border-left:5px solid var(--info-color, #1976d2); font-size:14px; }
  .banner.warn { border-left-color:var(--warning-color, #e65100); }
  .banner.err { border-left-color:var(--error-color, #b71c1c); }
  .banner.ok { border-left-color:var(--success-color, #2e7d32); }
  .card { background:var(--card-background-color, #fff); border-radius:14px; padding:12px; box-shadow:var(--ha-card-box-shadow, 0 1px 3px rgba(0,0,0,.2)); display:flex; flex-direction:column; gap:8px; }
  .card h2 { margin:0; font-size:17px; font-weight:600; }
  .between { display:flex; justify-content:space-between; align-items:center; gap:8px; }
  .wrap { display:flex; flex-wrap:wrap; gap:6px; align-items:center; }
  .two { display:grid; grid-template-columns:repeat(2, minmax(0,1fr)); gap:6px; }
  .seven { display:grid; grid-template-columns:repeat(7, minmax(0,1fr)); gap:4px; }
  .muted { color:var(--secondary-text-color); font-size:13px; }
  .hot { color:var(--tp-plan); }
  .alert { font-size:13px; border:1px solid var(--error-color,#b71c1c); border-radius:8px; padding:8px 10px; }
  .hold { font-size:13px; border:1px solid var(--tp-plan); border-radius:8px; padding:2px 2px 2px 10px; }
  .big { font-size:28px; font-weight:300; }
  .huge { font-size:48px; font-weight:300; min-width:130px; text-align:center; }
  button.btn { background:var(--primary-color); color:var(--text-primary-color, #fff); border:1px solid var(--primary-color); border-radius:10px; min-height:44px; padding:8px 14px; cursor:pointer; font:inherit; }
  button.btn.secondary { background:transparent; color:var(--primary-color); }
  button.btn.danger { background:var(--error-color, #b71c1c); border-color:var(--error-color, #b71c1c); color:#fff; }
  button.btn.small { min-height:36px; padding:4px 10px; font-size:13px; }
  button.btn:disabled { opacity:.5; cursor:default; }
  button.link { background:none; border:0; color:var(--primary-color); font:inherit; font-size:14px; min-height:40px; padding:0 6px; cursor:pointer; text-align:left; }
  button.round { width:44px; height:44px; flex:none; border-radius:10px; border:1px solid var(--divider-color); background:var(--card-background-color,#fff); color:var(--primary-text-color); font-size:22px; cursor:pointer; }
  button.round.xl { width:56px; height:56px; border-radius:28px; font-size:28px; }
  button.round:disabled { opacity:.4; cursor:default; }
  button.chip { min-height:40px; padding:0 12px; border-radius:20px; border:1px solid var(--divider-color); background:var(--card-background-color,#fff); color:var(--primary-text-color); font:inherit; font-size:13px; cursor:pointer; }
  button.chip.on { background:var(--primary-color); border-color:var(--primary-color); color:var(--text-primary-color,#fff); }
  button.name { background:none; border:0; padding:0; color:inherit; font:inherit; font-size:16px; font-weight:700; cursor:pointer; text-align:left; }
  svg.graph { display:block; }
  svg.graph text { font-size:11px; fill:var(--secondary-text-color); }
  svg.graph .grid { stroke:var(--divider-color); stroke-width:1; fill:none; }
  svg.graph .heat { fill:var(--tp-plan); opacity:.22; }
  svg.graph .keepwarm { fill:var(--tp-keep); opacity:.38; }
  svg.graph .now { stroke:var(--primary-text-color); stroke-width:1; }
  .legend { display:flex; flex-wrap:wrap; gap:4px 14px; font-size:12px; color:var(--secondary-text-color); }
  .legend i { display:inline-block; width:14px; height:3px; vertical-align:middle; margin-right:4px; }
  details { background:var(--card-background-color,#fff); border-radius:14px; box-shadow:var(--ha-card-box-shadow, 0 1px 3px rgba(0,0,0,.2)); }
  details > summary { padding:14px 12px; cursor:pointer; font-weight:600; }
  details > .body { padding:0 12px 12px; display:flex; flex-direction:column; gap:10px; }
  .fields { display:grid; grid-template-columns:repeat(auto-fill, minmax(210px, 1fr)); gap:12px; }
  label.f, div.f { display:flex; flex-direction:column; gap:4px; font-size:13px; color:var(--secondary-text-color); min-width:0; }
  label.f.check { flex-direction:row; align-items:center; gap:8px; min-height:36px; }
  label.f small, div.f small { font-size:11px; }
  .setting { border-top:1px solid var(--divider-color); padding-top:8px; display:flex; flex-direction:column; gap:2px; }
  input, select { font:inherit; min-height:44px; padding:8px; border-radius:10px; border:1px solid var(--divider-color); background:var(--card-background-color,#fff); color:var(--primary-text-color); width:100%; }
  input[type=checkbox] { width:22px; height:22px; min-height:0; }
  input[type=range] { padding:0; border:0; min-height:32px; background:none; }
  table { width:100%; border-collapse:collapse; font-size:14px; }
  th, td { text-align:left; padding:6px 4px; border-bottom:1px solid var(--divider-color); vertical-align:top; }
  th { color:var(--secondary-text-color); font-weight:500; }
  td.num, th.num { text-align:right; }
  .scroll { overflow-x:auto; }
  .picked { display:flex; justify-content:space-between; align-items:center; gap:6px; padding:4px 8px; border:1px solid var(--divider-color); border-radius:8px; color:var(--primary-text-color); }
  .picked small, .results small { display:block; color:var(--secondary-text-color); word-break:break-all; }
  .picked button { background:none; border:0; cursor:pointer; color:inherit; font-size:18px; }
  .results { max-height:220px; overflow:auto; }
  .results button { display:block; width:100%; text-align:left; padding:8px; border:0; border-bottom:1px solid var(--divider-color); background:var(--card-background-color,#fff); color:var(--primary-text-color); cursor:pointer; font:inherit; }
  .evmsg { word-break:break-word; }
  header button.helpbtn { width:36px; height:36px; padding:0; border-radius:18px; font-weight:700; }
  header button.helpbtn.on { background:#fff; color:var(--primary-color); }
  .banner.help p { margin:4px 0; }
  .tag { align-self:flex-start; border:1px solid var(--info-color, #1976d2); border-radius:12px; padding:2px 10px; font-size:12px; color:var(--secondary-text-color); }
  .subtabs { display:flex; gap:4px; }
  .subtabs button { flex:1; padding:0 4px; }
  .menurow { display:flex; align-items:center; gap:10px; width:100%; text-align:left; font:inherit; color:inherit; cursor:pointer; min-height:56px; padding:10px 14px; border:0; border-radius:14px; background:var(--card-background-color,#fff); box-shadow:var(--ha-card-box-shadow, 0 1px 3px rgba(0,0,0,.2)); }
  .menurow span { flex:1; min-width:0; } .menurow small { display:block; color:var(--secondary-text-color); font-size:12px; }
  .menurow i { font-style:normal; font-size:22px; color:var(--secondary-text-color); }
  details.tip { display:inline; background:none; box-shadow:none; border-radius:0; }
  details.tip > summary { display:inline-block; list-style:none; padding:2px 6px; font-weight:400; color:var(--primary-color); }
  details.tip > summary::-webkit-details-marker { display:none; }
  details.tip > span { display:block; font-size:12px; font-weight:400; color:var(--secondary-text-color); padding:2px 0 4px; }
  .daybar { position:relative; display:flex; height:22px; border-radius:6px; overflow:hidden; background:var(--primary-background-color); }
  .daybar span { font-size:10px; line-height:22px; color:#fff; overflow:hidden; white-space:nowrap; text-align:center; }

  pre { margin:4px 0 0; padding:8px; background:var(--primary-background-color); border-radius:6px; overflow:auto; font-size:12px; }
  .savebar { position:sticky; bottom:0; display:flex; gap:8px; padding:8px 0; background:var(--primary-background-color); z-index:4; }
  .savebar .btn { flex:1; }
  .timeline { display:flex; touch-action:none; user-select:none; }
  .axis { width:28px; position:relative; height:240px; font-size:11px; color:var(--secondary-text-color); }
  .axis span { position:absolute; transform:translateY(-50%); }
  .plot { flex:1; height:240px; position:relative; border-radius:8px; background:var(--primary-background-color); overflow:hidden; touch-action:none; }
  .plot .base { position:absolute; left:0; right:0; border-top:2px dashed var(--secondary-text-color); }
  .block { position:absolute; bottom:0; padding:2px 0 0; border:0; border-top:5px solid; font:inherit; font-size:12px; font-weight:700; color:var(--primary-text-color); overflow:hidden; cursor:grab; touch-action:none; }
  .block i { position:absolute; inset:0; opacity:.16; background:currentColor; pointer-events:none; }
  .block.sel i { opacity:.34; }
  .block span { display:block; position:relative; pointer-events:none; }
  .handle { position:absolute; z-index:2; width:28px; height:44px; padding:0; border-radius:8px; border:2px solid; background:var(--card-background-color,#fff); touch-action:none; cursor:ew-resize; font:inherit; }
  .hours { display:flex; justify-content:space-between; margin:0 14px 0 42px; font-size:11px; color:var(--secondary-text-color); }
`;

export const GROUP_BY = [["both", "Floor, then group"], ["floor", "Floor"], ["group", "Group"], ["none", "No headings"]];

/** Rooms in the order to show them, each with the headings to draw above it.
 *  Floor is the upper level: a group that spans floors appears once under each. */
export function headed(rooms, groups = [], by = "both") {
  const useFloor = (by === "both" || by === "floor") && rooms.some((r) => r.floor);
  const useGroup = by === "both" || by === "group";
  const floors = [...new Set(rooms.map((r) => r.floor || ""))]; // rooms arrive in floor order
  const place = (r) => { const i = groups.findIndex((g) => g.id === r.group_id); return i < 0 ? groups.length : i; };
  const floorAt = (r) => (useFloor ? floors.indexOf(r.floor || "") : 0);
  const sorted = [...rooms].sort((a, b) => floorAt(a) - floorAt(b) || (useGroup ? place(a) - place(b) : 0));
  let floor, group, grouped = false;
  return sorted.map((room) => {
    const out = { room, floor: null, group: null };
    const f = useFloor ? room.floor || "Other" : "";
    if (f !== floor) {
      floor = f;
      group = undefined;
      grouped = false;
      if (useFloor) out.floor = f;
    }
    if (useGroup) {
      const g = groups[place(room)]?.name || "";
      if (g !== group) {
        group = g;
        // rooms in no group only need a heading when they follow a group
        if (g || grouped) out.group = g || "Other";
        grouped ||= !!g;
      }
    }
    return out;
  });
}

/** A time for a datetime-local box, in this browser's time. */
const localInput = (iso) => {
  if (!iso) return "";
  const d = new Date(iso), p = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`;
};
const when = (iso) => new Date(iso).toLocaleString([], { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
const BOX = 'style="min-height:40px;font:inherit;max-width:100%"';
const ROW = 'style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;margin-top:6px"';

const POPUP = 'style="padding:16px;border-radius:12px;border:1px solid var(--divider-color,#ccc);max-width:min(340px,90vw);background:var(--card-background-color,#fff);color:var(--primary-text-color,#111);box-shadow:0 8px 32px rgba(0,0,0,.4)"';

const PAUSES = [[30, "30 min"], [60, "1 hour"], [180, "3 hours"], [1440, "1 day"]];

/** Turn all heating off for a while, or back on. */
export function pauseControl(hub) {
  if (hub.paused_until === undefined) return "";
  const off = hub.can_pause ? "" : "disabled";
  if (hub.paused_until) {
    return `<div ${ROW} role="status"><b style="flex:1">Heating off until ${esc(when(hub.paused_until))}</b>
      <button class="btn" data-action="unpause" ${off}>Resume now</button></div>`;
  }
  // a button opening a small window over the page; `popover` needs no script and closes on a tap outside it
  return `<div ${ROW}><button class="btn secondary" popovertarget="tp-pause" ${off}>Heating off for a while…</button></div>
    <div popover id="tp-pause" role="dialog" aria-label="Turn all heating off" ${POPUP}>
    <b>Turn all heating off for</b>
    <div ${ROW}>${PAUSES.map(([m, label]) => `<button class="btn secondary" data-action="pause" data-minutes="${m}" ${off}>${label}</button>`).join("")}</div>
    <div ${ROW}><input type="number" min="1" step="1" value="2" data-house="pause-n" aria-label="How long" ${BOX.slice(0, -1)};width:5em">
    <select data-house="pause-unit" aria-label="Unit" ${BOX}><option value="1">minutes</option><option value="60" selected>hours</option><option value="1440">days</option></select>
    <button class="btn secondary" data-action="pause-custom" ${off}>Turn off</button></div>
    <div ${ROW}><button class="btn secondary" popovertarget="tp-pause" popovertargetaction="hide">Cancel</button></div></div>`;
}

/** "Falls to about 16° by 07:00", from the forecast. */
export function lowText(low, now = new Date()) {
  if (!low) return "";
  const d = new Date(low.at);
  const day = d.toDateString() === new Date(now).toDateString() ? "" : " tomorrow";
  return `Falls to about ${Math.round(low.temp * 2) / 2}° by ${d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}${day}`;
}

/** The whole-house mode buttons, the end time of the mode that is on, and bookings. */
export function houseControl(hub, { booking = true } = {}) {
  if (!hub.house_mode) return "";
  const locked = hub.card_lock ? `<div role="status"><b>Locked: changes from cards are off.</b></div>` : "";
  const modes = hub.house_modes || [];
  const button = (m) => `<button class="btn ${hub.house_mode === m.id ? "" : "secondary"}" data-action="house" data-mode="${esc(m.id)}" aria-pressed="${hub.house_mode === m.id}" ${m.can ? "" : "disabled"}>${esc(m.name)}</button>`;
  const current = modes.find((m) => m.id === hub.house_mode);
  const end = hub.house_mode === "schedule" ? "" : `<div style="margin-top:8px">${esc(hub.mode_until ? `Until ${when(hub.mode_until)}` : "No end time set")}</div>
    <div ${ROW}><input type="datetime-local" data-house="until" value="${localInput(hub.mode_until)}" aria-label="Ends at" ${current?.can ? "" : "disabled"} ${BOX}>
    <button class="btn secondary" data-action="house-until" data-mode="${esc(hub.house_mode)}" ${current?.can ? "" : "disabled"}>Set end time</button></div>`;
  const booked = (hub.bookings || []).map((b) => `<div ${ROW}><span style="flex:1">${esc(b.name)}: ${esc(when(b.start))} to ${esc(when(b.end))}</span>
    <button class="btn secondary" data-action="unbook" data-booking="${esc(b.id)}" ${modes.find((m) => m.id === b.mode)?.can ? "" : "disabled"}>Cancel</button></div>`).join("");
  const bookable = modes.filter((m) => m.id !== "schedule" && m.can);
  const form = !booking || !bookable.length ? "" : `<details data-key="booking" style="margin-top:8px"><summary>Book a mode in advance</summary>
    <div ${ROW}><select data-house="book-mode" aria-label="Mode" ${BOX}>${bookable.map((m) => `<option value="${esc(m.id)}">${esc(m.name)}</option>`).join("")}</select></div>
    <div ${ROW}><span>From</span><input type="datetime-local" data-house="book-start" aria-label="From" ${BOX}></div>
    <div ${ROW}><span>To</span><input type="datetime-local" data-house="book-end" aria-label="To" ${BOX}>
    <button class="btn secondary" data-action="book">Book</button></div></details>`;
  return locked + `<div class="house" style="margin:8px 0"><div style="display:flex;gap:6px;flex-wrap:wrap">${modes.map(button).join("")}</div>${pauseControl(hub)}${end}${booked}${form}</div>`;
}

export const HOUSE_ACTIONS = ["house", "house-until", "book", "unbook", "pause", "pause-custom", "unpause"];

/** The message a tap on those controls sends, or null. */
export function houseMessage(button, root) {
  const { action, mode, booking } = button.dataset;
  const value = (name) => root.querySelector(`[data-house="${name}"]`)?.value;
  if (action === "house") return { type: "tempera/house_mode", mode };
  if (action === "pause") return { type: "tempera/pause", minutes: Number(button.dataset.minutes) };
  if (action === "pause-custom") {
    const minutes = Number(value("pause-n")) * Number(value("pause-unit"));
    return minutes > 0 ? { type: "tempera/pause", minutes } : null;
  }
  if (action === "unpause") return { type: "tempera/unpause" };
  if (action === "unbook") return { type: "tempera/cancel_booking", booking };
  if (action === "house-until") return value("until") ? { type: "tempera/house_mode", mode, until: value("until") } : null;
  if (action !== "book") return null;
  const [start, end] = [value("book-start"), value("book-end")];
  return start && end ? { type: "tempera/book_mode", mode: value("book-mode"), start, end } : null;
}

// ------------------------------------------------------------------ copying times

/** Give each target its own copy of a schedule. `values` are the source's effective settings. */
export function copyTimes(keys, values, targets) {
  for (const target of targets) {
    for (const k of keys) {
      if (values[k] === undefined || values[k] === null) delete target[k];
      else target[k] = clone(values[k]);
    }
  }
}

/** One day's times copied onto other days. */
export function copyDay(ranges, from, days) {
  const out = clone(ranges || {});
  for (const d of days) out[d] = clone(out[from] || []);
  return out;
}

/** A day as pieces to draw as a bar: [{ from, to, t }] in minutes, gaps filled with the rest-of-day type. */
export function daySegments(rows, base) {
  const list = toList(rows), out = [];
  let at = 0;
  // the last block of a day may run past midnight: show its morning part at the start
  const late = list.find((x) => x.e > 1440);
  if (late) { out.push({ from: 0, to: late.e - 1440, t: late.t }); at = late.e - 1440; }
  for (const x of list) {
    const from = Math.max(at, x.s), to = Math.min(1440, x.e);
    if (to <= from) continue;
    if (from > at) out.push({ from: at, to: from, t: base });
    out.push({ from, to, t: x.t });
    at = to;
  }
  if (at < 1440) out.push({ from: at, to: 1440, t: base });
  return out;
}

/** Identical log lines next to each other become one, with a count. Times are ignored. */
export function groupEvents(events) {
  const out = [];
  const seen = new Map();
  for (const e of events || []) {
    const key = `${e.kind}|${e.room || ""}|${e.message}`;
    const at = seen.get(key);
    if (at !== undefined && e.kind === "would_call") { out[at].count += 1; continue; }
    seen.set(key, out.length);
    out.push({ ...e, count: 1 });
  }
  return out;
}

// ------------------------------------------------------------------ help

const HELP = {
  home: [
    "\u2212 and + hold a temperature until the next scheduled change. Tap a room's name for Advance, Boost, its times, learning and settings.",
    "The mode buttons change the whole house. One mode is on at a time, and Schedule is your normal week.",
    "On the graphs: orange is the target, blue is the room (dashed is predicted), grey is outside, and shading shows heating: orange for normal heating, purple for keep warm.",
  ],
  room: [
    "Now: change the temperature for a while. Times: this room's own schedule. Learning: how fast it warms. Settings: devices, presence and who can change it.",
    "Keep warm: while one room is calling for heat, another can take some too, so it has a head start. It warms to the keep-warm temperature, and only when its own next warm-up is due soon.",
    "Advance starts the next scheduled setting early. Boost is a short burst of heat. Skip tomorrow leaves tomorrow at the rest-of-day temperature.",
  ],
  schedules: [
    "Every schedule in one place. Edit changes one. Copy puts its times on other rooms, groups or the house.",
    "A room uses its own times, or its group's (if the group shares times), or the house times.",
    "The bar shows one day. Pick the day at the top.",
  ],
  schedule: [
    "Each coloured block is a time with a temperature type. Outside the blocks the room uses \u201cRest of the day\u201d.",
    "Drag \u2016 for start and end. Drag a block sideways to move it, or up and down to change its type. The sliders do the same.",
    "Copy this day puts these times on other days. Copy to rooms puts the whole week somewhere else.",
    "A mode can replace these times while it is on. The times here stay as they are.",
  ],
  modes: [
    "One mode is on at a time. Give it an end time and rooms warm early enough to be back on schedule.",
    "Book a mode to start and end it by itself. Open a mode to change what it does.",
  ],
  mode: [
    "\u201cWhole house\u201d is what every room does in this mode. Set a floor, group or room only where you want something different.",
    "If more than one is set, a room beats its group, a group beats its floor, and a floor beats the whole house.",
    "Anything the mode leaves unset comes from the mode it starts from, then the normal schedule.",
    "Example: for a pet sitter, leave Whole house on the normal schedule and set only the empty bedrooms to frost.",
  ],
  oil: [
    "\u201cWould\u201d is Tempera's own logic. \u201cActual\u201d is your real boiler switch.",
    "In Observe this is a rough guide only, because your current system is what warms the rooms.",
  ],
  learning: [
    "Tempera measures how each room really warms and cools. It never turns the heating on to learn.",
    "Suggest: you press Apply to use what it found. Auto: it applies small steps itself. Undo puts the last change back.",
    "Relearn forgets what was learned. Learn from history starts from what Home Assistant still remembers.",
  ],
  log: ["What Tempera decided and why, newest first. Repeated lines are grouped. Tap Details for the numbers behind a line."],
  setup: ["Things you set once. Day-to-day changes are on Home, Schedule and Modes."],
  temps: [
    "A temperature type is a name for a temperature, such as comfort or eco. Times and modes use the names, so changing a number here changes them all.",
    "Each type also has an away and a holiday temperature.",
  ],
  rooms: [
    "Floors set the headings and the order rooms are shown in.",
    "A group lets several rooms share settings. Choose what it shares. A room's own setting still wins.",
    "Tap a room to set its valves and sensors.",
  ],
  group: ["What this group sets for its rooms. A room's own setting still wins."],
  boiler: ["The boiler switch and the house sensors. Observe only watches; Active lets Tempera control rooms marked Live."],
  access: ["Home Assistant administrators can always do everything. Here you let other people in, or let them change rooms."],
  advanced: [
    "Most people never need these. Each has a sensible built-in value.",
    "These apply to every room that does not have its own.",
    "Keep warm starts only when another room is calling for heat, and stops when no other room is. A room being in its heating time is not enough if it is already warm, and keep-warm rooms do not count for each other.",
    "It also needs the room to be below the keep-warm temperature, with its next rise due within the minutes set here. It is skipped if nobody is there, a window is open, the heating is off, it is a holiday, or you have set the room by hand.",
    "Valves open as they do for normal heating, unless you set limits for keep warm under a room's valve limits. Turn it off for one room with \u201cKeep warm while other rooms heat\u201d.",
  ],
};

/** What a temperature type is called on screen. */
export const typeLabel = (t) => (t === "trickle" ? "keep warm" : t);

/** The help for a page, shown when the ? in the title bar is on. */
export function helpPanel(page, on) {
  const lines = on ? HELP[page] : null;
  return lines ? `<div class="banner help">${lines.map((l) => `<p>${esc(l)}</p>`).join("")}</div>` : "";
}

/** A small \u24d8 that unfolds one sentence. Works by tap as well as by mouse. */
export function tip(key, text) {
  return `<details class="tip" data-key="tip:${esc(key)}"><summary aria-label="Help" title="${esc(text)}">\u24d8</summary><span>${esc(text)}</span></details>`;
}

/** A row of sub tabs. `items` are [id, label]. */
export function subTabs(items, active, action = "sub") {
  return `<div class="subtabs">${items.map(([id, label]) => `<button class="chip ${id === active ? "on" : ""}" data-action="${action}" data-sub="${esc(id)}" aria-current="${id === active}">${esc(label)}</button>`).join("")}</div>`;
}

/** A tappable line that opens another page. */
export function menuRow(label, note, attrs) {
  return `<button class="menurow" ${attrs}><span><b>${esc(label)}</b>${note ? `<small>${esc(note)}</small>` : ""}</span><i>\u203a</i></button>`;
}

export const ROOM_TABS = [["now", "Now"], ["times", "Times"], ["learning", "Learning"], ["settings", "Settings"]];

/** Redraw without closing what was opened or losing what was typed into a booking. */
export function keepState(root, draw) {
  const open = [...root.querySelectorAll("details[data-key]")].map((d) => [d.dataset.key, d.open]);
  const typed = [...root.querySelectorAll('[data-house^="book-"], [data-house^="pause-"]')].filter((el) => el.tagName !== "BUTTON")
    .map((el) => [el.dataset.house, el.value]);
  const shown = [...root.querySelectorAll("[popover][id]")].filter((el) => el.matches(":popover-open")).map((el) => el.id);
  draw();
  for (const id of shown) root.querySelector(`[popover][id="${id}"]`)?.showPopover();
  for (const [key, was] of open) {
    const d = root.querySelector(`details[data-key="${key}"]`);
    if (d) d.open = was;
  }
  for (const [name, value] of typed) {
    const el = root.querySelector(`[data-house="${name}"]`);
    if (el && value) el.value = value;
  }
}
