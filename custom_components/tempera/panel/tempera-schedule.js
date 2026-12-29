/* The Schedule tab: every schedule in one place, and copying between them. */
import { DAY_MODES, SHORT, WEEK, copyDay, copyTimes, daySegments, esc, fitsMode, groupOf, headed, hhmm, inferDayMode, menuRow,
  typeColour, typeTemp } from "./tempera-lib.js?v=0.11.1";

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

function bar(panel, values) {
  const day = DAY_KEYS[panel.viewDay];
  const rows = values.ranges?.[day] || [];
  const colour = (t) => (typeof t === "string" ? typeColour(t) : "#d9480f");
  const segments = daySegments(rows, values.base ?? "eco");
  const label = segments.map((x) => `${hhmm(x.from)} ${x.t}`).join(", ");
  return `<div class="daybar" role="img" aria-label="${esc(label)}" title="${esc(label)}">${segments.map((x) => {
    const temp = typeTemp(panel.cfg, values, x.t), wide = x.to - x.from;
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

export function overviewPage(panel) {
  const groups = panel.cfg.groups.filter((g) => g.share.includes("times"));
  const floors = panel._floors();
  const rooms = panel.cfg.rooms.map((r) => ({ id: r.id, floor: floors.find((f) => f.id === panel._floorOf(r, floors))?.name || "", group_id: r.group }));
  const hours = `<div class="between muted" style="font-size:11px;padding:0 12px"><span>00:00</span><span>06:00</span><span>12:00</span><span>18:00</span><span>24:00</span></div>`;
  return `<div class="wrap" style="gap:4px">${DAY_NAMES.map((n, i) => `<button class="chip ${i === panel.viewDay ? "on" : ""}" style="flex:1;padding:0 2px;border-radius:8px" data-action="viewday" data-idx="${i}">${n}</button>`).join("")}</div>
    ${hours}${row(panel, "house", "House times")}
    ${groups.length ? `<h2 style="margin:6px 0 0;font-size:18px">Groups</h2>${groups.map((g) => row(panel, `g:${g.id}`, g.name)).join("")}` : ""}
    ${headed(rooms, panel.cfg.groups, "floor").map((h) => `${h.floor ? `<h2 style="margin:6px 0 0;font-size:18px">${esc(h.floor)}</h2>` : ""}${row(panel, `r:${h.room.id}`)}`).join("")}`;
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
