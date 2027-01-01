/* The Schedule tab: every schedule in one place, and copying between them. */
import { DAY_MODES, SHORT, WEEK, asWeek, clone, copyDay, copyTimes, daySegments, esc, fitsMode, groupOf, headed, hhmm,
  inferDayMode, modeContext, modeSetting, typeColour, typeTemp, lowText } from "./tempera-lib.js?v=0.18.0";
import { read, write } from "./tempera-modes.js?v=0.18.0";

const DAY_NAMES = [...SHORT, "Bank hol"];
const DAY_KEYS = [...WEEK, "bank_holiday"];

export function todayIndex() { return (new Date().getDay() + 6) % 7; }

/** Where a schedule's times come from, in a few words. */
function source(panel, scope) {
  if (scope.kind === "house") return "Used by every room without its own";
  const own = panel.shared.times.some((k) => scope.target[k] !== undefined);
  if (scope.kind === "group") return own ? "Group times" : "Same as the house";
  if (own) return "Own times";
  const g = groupOf(panel.cfg, scope.room);
  return g?.share.includes("times") ? `From the ${g.name} group` : "Same as the house";
}

function bar(panel, values, context) {
  const day = DAY_KEYS[panel.viewDay];
  const rows = values.ranges?.[day] || [];
  const colour = (t) => (typeof t === "string" ? typeColour(t) : "#d9480f");
  const segments = daySegments(rows, values.base ?? "eco");
  const label = segments.map((x) => `${hhmm(x.from)} ${x.t}`).join(", ");
  return `<div class="daybar" role="img" aria-label="${esc(label)}" title="${esc(label)}">${segments.map((x) => {
    const temp = typeTemp(panel.cfg, values, x.t, context), wide = x.to - x.from;
    const faint = x.t === (values.base ?? "eco") ? "opacity:.45;" : "";
    return `<span style="width:${(wide / 1440) * 100}%;background:${colour(x.t)};${faint}">${wide >= 150 ? `${temp}°` : ""}</span>`;
  }).join("")}</div>`;
}

function row(panel, key, title) {
  const scope = panel._scopeFrom(key);
  return `<div class="card">
    <div class="between"><div style="min-width:0;flex:1"><b>${esc(title || scope.name)}</b><div class="muted">${esc(source(panel, scope))}</div></div>
      <button class="btn secondary small" data-action="copyopen" data-scope="${esc(key)}">Copy</button>
      <button class="btn small" data-action="edittimes" data-scope="${esc(key)}">Edit</button></div>
    ${bar(panel, panel._values(scope))}</div>`;
}

// ------------------------------------------------------------------ a mode's schedule

/** "m:<mode>:<house | g:id | r:id>" taken apart. */
export function splitModeKey(key) {
  const [, modeId, place] = /^m:([^:]+):(.+)$/.exec(key) || [];
  if (!modeId) return null;
  const [kind, id] = place.split(/:(.*)/);
  return { modeId, place, table: place === "house" ? "house" : kind === "g" ? "groups" : "rooms", id: id || "" };
}

function placeIds(panel, scope) {
  if (scope.kind === "group") return { group: scope.group.id };
  if (scope.kind !== "room") return {};
  const floors = panel._floors();
  return { room: scope.room.id, group: scope.room.group, floor: panel._floorOf(scope.room, floors) };
}

/** What one place really does in a mode: whether the times are its own, the week of times and a few words. */
export function inMode(panel, modeId, place) {
  const modes = panel.cfg.house_modes;
  const mode = modes.find((m) => m.id === modeId);
  const at = splitModeKey(`m:${modeId}:${place}`);
  const scope = panel._scopeFrom(place);
  const own = read(mode, at.table, at.id);
  const { found, mode: from, scope: level } = modeSetting(modes, modeId, placeIds(panel, scope));
  const values = clone(panel._values(scope));
  if (found) {
    const week = asWeek(found);
    delete values.bank_holiday_follows;
    delete values.day_mode;
    Object.assign(values, week);
  }
  const where = { rooms: "this room", groups: "the group", floors: "the floor", house: "the whole house" }[level];
  let words;
  if (own?.target !== undefined) words = `${typeof own.target === "number" ? `${own.target}°` : own.target} all day in this mode`;
  else if (own) words = own.follow ? "Set to use the main schedule" : "Own times for this mode";
  else if (!found) words = "From the main schedule";
  else {
    const all = found.target === undefined ? "Times" : typeof found.target === "number" ? `${found.target}° all day` : `${found.target} all day`;
    words = `${all}, set for ${where}${from !== mode ? ` in ${from.name}` : ""}`;
  }
  return { scope, mode, own, found, values, words, context: modeContext(modes, modeId) };
}

/** The label of the button that removes a place's own times. */
export function backLabel(panel, modeId, place) {
  const copy = clone(panel.cfg.house_modes);
  const at = splitModeKey(`m:${modeId}:${place}`);
  write(copy.find((m) => m.id === modeId), at.table, at.id, null);
  return modeSetting(copy, modeId, placeIds(panel, panel._scopeFrom(place))).found ? "Remove own times" : "Back to main";
}

function modeRow(panel, place, title) {
  const m = inMode(panel, panel.schedMode, place);
  const key = esc(`m:${panel.schedMode}:${place}`);
  const mine = m.own && !m.own.follow;
  const buttons = mine
    ? `<button class="btn secondary small" data-action="modeback" data-scope="${key}">${backLabel(panel, panel.schedMode, place)}</button>
       <button class="btn small" data-action="edittimes" data-scope="${key}">Edit</button>`
    : `<button class="btn secondary small" data-action="modeown" data-scope="${key}">Set own times</button>`;
  return `<div class="card">
    <div class="between" style="flex-wrap:wrap"><div style="min-width:0;flex:1"><b>${esc(title || m.scope.name)}</b><div class="muted">${esc(m.words)}${mine ? "" : " (read only)"}</div></div>${buttons}</div>
    ${bar(panel, m.values, m.context)}</div>`;
}

const lowLine = (panel, id) => {
  const low = panel.live?.rooms.find((r) => r.id === id)?.low;
  return low ? `<div class="muted" style="margin:-4px 12px 2px">${esc(lowText(low))}</div>` : "";
};

export function overviewPage(panel) {
  const modes = panel.cfg.house_modes || [];
  if (!modes.some((m) => m.id === panel.schedMode)) panel.schedMode = "";
  const mode = modes.find((m) => m.id === panel.schedMode);
  const draw = mode ? modeRow : row;
  const groups = panel.cfg.groups.filter((g) => g.share.includes("times") || mode?.groups?.[g.id]);
  const pick = modes.length ? `<div class="wrap" role="group" aria-label="Which schedule">${[{ id: "", name: "Main" }, ...modes].map((m) =>
    `<button class="chip ${m.id === panel.schedMode ? "on" : ""}" aria-pressed="${m.id === panel.schedMode}" data-action="schedmode" data-id="${esc(m.id)}">${esc(m.name)}</button>`).join("")}</div>` : "";
  const note = !mode ? "" : `<div class="banner">What happens while ${esc(mode.name)} is on, at ${esc(mode.name)} temperatures. Rows marked read only change when you change what they come from.</div>`;
  const floors = panel._floors();
  const rooms = panel.cfg.rooms.map((r) => ({ id: r.id, floor: floors.find((f) => f.id === panel._floorOf(r, floors))?.name || "", group_id: r.group }));
  const hours = `<div class="between muted" style="font-size:11px;padding:0 12px"><span>00:00</span><span>06:00</span><span>12:00</span><span>18:00</span><span>24:00</span></div>`;
  return `${pick}${note}<div class="wrap" style="gap:4px">${DAY_NAMES.map((n, i) => `<button class="chip ${i === panel.viewDay ? "on" : ""}" style="flex:1;padding:0 2px;border-radius:8px" data-action="viewday" data-idx="${i}">${n}</button>`).join("")}</div>
    ${hours}${draw(panel, "house", mode ? "Whole house" : "House times")}
    ${groups.length ? `<h2 style="margin:6px 0 0;font-size:18px">Groups</h2>${groups.map((g) => draw(panel, `g:${g.id}`, g.name)).join("")}` : ""}
    ${headed(rooms, panel.cfg.groups, "floor").map((h) => `${h.floor ? `<h2 style="margin:6px 0 0;font-size:18px">${esc(h.floor)}</h2>` : ""}${draw(panel, `r:${h.room.id}`)}${mode ? "" : lowLine(panel, h.room.id)}`).join("")}`;
}

// ------------------------------------------------------------------ copying

/** The sheet that asks where to copy a whole week of times. */
export function copySheet(panel) {
  if (!panel.copy) return "";
  const from = panel._scopeFrom(panel.copy.from);
  const picked = panel.copy.to;
  const chip = (key, label) => (key === panel.copy.from ? "" : `<button class="chip ${picked.has(key) ? "on" : ""}" data-action="copypick" data-scope="${esc(key)}" aria-pressed="${picked.has(key)}">${picked.has(key) ? "✓ " : ""}${esc(label)}</button>`);
  const groups = panel.cfg.groups.filter((g) => g.share.includes("times"));
  const floors = panel._floors();
  const quick = floors.filter((f) => panel.cfg.rooms.some((r) => panel._floorOf(r, floors) === f.id));
  return `<div class="card" id="copysheet" style="border:2px solid var(--primary-color)">
    <h2>Copy ${esc(from.name)} to…</h2>
    <span class="muted">Copies the whole week: times, rest of the day and bank holidays. Each one chosen gets its own copy.</span>
    <div class="wrap">${chip("house", "House times")}${groups.map((g) => chip(`g:${g.id}`, `${g.name} group`)).join("")}</div>
    <div class="wrap">${panel.cfg.rooms.map((r) => chip(`r:${r.id}`, r.name)).join("")}</div>
    <div class="wrap"><button class="link" data-action="copyall">All rooms</button>${quick.map((f) => `<button class="link" data-action="copyfloor" data-id="${esc(f.id)}">All ${esc(f.name)}</button>`).join("")}<button class="link" data-action="copynone">Clear</button></div>
    <div class="two"><button class="btn secondary" data-action="copyclose">Cancel</button><button class="btn" data-action="copygo" ${picked.size ? "" : "disabled"}>Copy to ${picked.size}</button></div></div>`;
}

/** The fold in the editor that copies the day on screen to other days. */
export function copyDayFold(panel, t) {
  const from = t.days[0];
  const others = DAY_KEYS.filter((d) => !t.days.includes(d) && (d !== "bank_holiday" || t.tabs.some(([, days]) => days.includes(d))));
  if (!others.length) return "";
  return panel._details("copyday", "Copy these times to other days", `<div class="wrap">${others.map((d) => {
    const on = panel.copyDays.has(d);
    return `<button class="chip ${on ? "on" : ""}" data-action="daypick" data-day="${d}" aria-pressed="${on}">${on ? "✓ " : ""}${DAY_NAMES[DAY_KEYS.indexOf(d)]}</button>`;
  }).join("")}</div><button class="btn" data-action="daycopy" data-from="${from}" ${panel.copyDays.size ? "" : "disabled"}>${panel.copyDays.size ? `Copy to ${panel.copyDays.size} day${panel.copyDays.size === 1 ? "" : "s"}` : "Choose days above"}</button>`);
}

export function scheduleAction(panel, d) {
  const c = panel.copy;
  switch (d.action) {
    case "viewday": panel.viewDay = Number(d.idx); break;
    case "schedmode": panel.schedMode = d.id; panel.copy = null; break;
    case "modeown": {
      const at = splitModeKey(d.scope);
      const m = inMode(panel, at.modeId, at.place);
      const week = m.found ? asWeek(m.found) : {
        ranges: clone(m.values.ranges || {}), base: m.values.base ?? "eco",
        ...(m.values.day_mode ? { day_mode: m.values.day_mode } : {}),
        ...(m.values.bank_holiday_follows ? { bank_holiday_follows: m.values.bank_holiday_follows } : {}),
      };
      write(m.mode, at.table, at.id, { week });
      return panel.to(`schedule/${d.scope}`);
    }
    case "modeback": {
      const at = splitModeKey(d.scope);
      const mode = panel.cfg.house_modes.find((x) => x.id === at.modeId);
      const name = panel._scopeFrom(at.place).name;
      if (!confirm(`Remove the times ${name} has for ${mode.name}?`)) break;
      write(mode, at.table, at.id, null);
      panel.msg = { kind: "ok", text: `${name} no longer has its own times for ${mode.name}. Press Save to keep it.` };
      if (panel.sub) return panel.to("schedule");
      break;
    }
    case "copyopen": panel.copy = { from: d.scope, to: new Set() }; panel.msg = null; break;
    case "copyclose": panel.copy = null; break;
    case "copypick": c.to.has(d.scope) ? c.to.delete(d.scope) : c.to.add(d.scope); break;
    case "copyall": for (const r of panel.cfg.rooms) if (`r:${r.id}` !== c.from) c.to.add(`r:${r.id}`); break;
    case "copyfloor": {
      const floors = panel._floors();
      for (const r of panel.cfg.rooms) if (panel._floorOf(r, floors) === d.id && `r:${r.id}` !== c.from) c.to.add(`r:${r.id}`);
      break;
    }
    case "copynone": c.to.clear(); break;
    case "copygo": {
      const from = panel._scopeFrom(c.from);
      const values = panel._values(from);
      const targets = [...c.to].map((k) => panel._scopeFrom(k)).filter(Boolean);
      copyTimes(panel.shared.times, values, targets.map((s) => s.target));
      panel.msg = { kind: "ok", text: `Copied ${from.name} to ${targets.map((s) => s.name).join(", ")}. Press Save to keep it.` };
      panel.copy = null;
      break;
    }
    case "daypick": panel.copyDays.has(d.day) ? panel.copyDays.delete(d.day) : panel.copyDays.add(d.day); break;
    case "daycopy": {
      const t = panel._times();
      const ranges = copyDay(t.ranges, d.from, [...panel.copyDays]);
      const mode = fitsMode(ranges, t.mode) ? t.mode : inferDayMode(ranges);
      panel._writeTimes({ ranges, day_mode: mode in DAY_MODES ? mode : "seven" });
      panel.msg = { kind: "ok", text: `Copied to ${panel.copyDays.size} day${panel.copyDays.size === 1 ? "" : "s"}. Press Save to keep it.` };
      panel.copyDays.clear();
      panel.dayTab = 0;
      panel.sel = 0;
      break;
    }
    default: break;
  }
}
