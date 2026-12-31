/* The Modes page: add, copy, change and delete house modes. */
import { clone, esc, houseControl, menuRow, modeNames, slugify, tip } from "./tempera-lib.js?v=0.14.1";

const CONTEXT_LABEL = [["home", "At home"], ["away", "Away"], ["holiday", "On holiday"]];
const WHO_LABEL = [["rooms", "Anyone who can change every room"], ["everyone", "Everyone"], ["admins", "Admins only"], ["people", "Chosen people"]];

const options = (list, current) => list.map(([v, l]) => `<option value="${esc(v)}" ${String(v) === String(current) ? "selected" : ""}>${esc(l)}</option>`).join("");
const floorsOf = (panel) => (panel.cfg.floors?.length ? panel.cfg.floors : panel.layout?.ha_floors || []);

/** The first mode up the chain that sets this, for showing what is inherited. */
function fromBase(modes, mode, key, fallback) {
  const seen = new Set();
  for (let m = mode; m && !seen.has(m.id); m = modes.find((x) => x.id === m.base)) {
    seen.add(m.id);
    if (m[key] !== undefined && m[key] !== null) return m[key];
  }
  return fallback;
}

export const read = (mode, scope, key) => (scope === "house" ? mode.house : mode[scope]?.[key]) || null;

export function write(mode, scope, key, setting) {
  if (scope === "house") {
    if (setting) mode.house = setting; else delete mode.house;
    return;
  }
  const table = (mode[scope] ||= {});
  if (setting) table[key] = setting; else delete table[key];
  if (!Object.keys(table).length) delete mode[scope];
}

const kindOf = (s) => (!s ? "" : s.follow ? "follow" : s.week ? "week" : s.ranges ? "ranges" : typeof s.target === "number" ? "temp" : `type:${s.target}`);

function setting(panel, i, mode, scope, key, label, hint = "") {
  const s = read(mode, scope, key);
  const types = modeNames(panel.cfg).filter((t) => t !== "boost");
  const data = `data-pick="mode" data-i="${i}" data-scope="${scope}" data-key="${esc(key)}"`;
  const based = mode.base && mode.base !== "schedule";
  const unset = scope !== "house" && (mode.house || !based) ? "Same as whole house" : based ? "Same as the mode it starts from" : "Normal schedule";
  // without a base, leaving the whole house unset already means the normal schedule
  const choices = [["", unset], ...(unset === "Normal schedule" && s?.follow !== "schedule" ? [] : [["follow", "Normal schedule"]]), ...types.map((t) => [`type:${t}`, `${t} all day`]), ["temp", "A set temperature"], ["ranges", "Its own times"], ...(s?.week ? [["week", "Times set on the Schedule tab"]] : [])];
  let extra = "";
  if (s && typeof s.target === "number") {
    extra = `<label class="f"><span>Temperature (°C)</span><input type="number" step="0.5" value="${s.target}" ${data} data-what="temp"></label>`;
  } else if (s?.week) {
    const place = scope === "house" ? "house" : scope === "rooms" ? `r:${key}` : scope === "groups" ? `g:${key}` : "";
    if (place) extra = `<button class="link" data-action="to" data-path="schedule/${esc(`m:${mode.id}:${place}`)}">Edit these times ›</button>`;
  } else if (s?.ranges) {
    const pickType = (what, value, row) => `<select ${data} data-what="${what}" data-row="${row}" aria-label="Temperature type">${options(types.map((t) => [t, t]), value)}</select>`;
    extra = s.ranges.map(([from, to, target], row) => `<div style="display:grid;grid-template-columns:1fr 1fr;gap:6px;margin-bottom:6px">
        <input type="time" value="${esc(from)}" ${data} data-what="from" data-row="${row}" aria-label="From">
        <input type="time" value="${esc(to)}" ${data} data-what="to" data-row="${row}" aria-label="To">
        ${pickType("type", target, row)}
        <button class="round" data-action="delrow" data-i="${i}" data-scope="${scope}" data-key="${esc(key)}" data-row="${row}" aria-label="Remove this time" ${s.ranges.length > 1 ? "" : "disabled"}>×</button></div>`).join("")
      + `<button class="link" data-action="addrow" data-i="${i}" data-scope="${scope}" data-key="${esc(key)}">+ Add a time</button>
        <label class="f"><span>Rest of the day</span>${pickType("base", s.base, -1)}</label>`;
  }
  return `<label class="f"><span>${esc(label)}</span><select ${data} data-what="kind">${options(choices, kindOf(s))}</select>${hint ? `<small>${esc(hint)}</small>` : ""}</label>${extra}`;
}

function modeCard(panel, mode, i) {
  const modes = panel.cfg.house_modes;
  const data = (what) => `data-pick="mode" data-i="${i}" data-what="${what}"`;
  const bases = [["schedule", "The normal schedule"], ...modes.filter((m) => m !== mode).map((m) => [m.id, m.name])];
  const note = (text) => `<span class="muted">${esc(text)}</span>`;
  const check = (what, on, text, hint) => `<div class="f"><label class="f check"><input type="checkbox" ${data(what)} ${on ? "checked" : ""}><span>${esc(text)}</span></label><small>${esc(hint)}</small></div>`;
  const who = Array.isArray(mode.who) ? "people" : mode.who || "rooms";
  const people = who !== "people" ? "" : (panel.users
    ? panel.users.filter((u) => !u.is_admin).map((u) => `<label class="f check"><input type="checkbox" ${data("person")} data-user="${esc(u.id)}" ${mode.who.includes(u.id) ? "checked" : ""}><span>${esc(u.name)}</span></label>`).join("")
    : `<span class="muted">Only a Home Assistant administrator can choose people.</span>`);
  const set = (scope, key, label, hint) => setting(panel, i, mode, scope, key, label, hint);
  const places = [
    ["floors", "Floors", floorsOf(panel)], ["groups", "Groups", panel.cfg.groups], ["rooms", "Rooms", panel.cfg.rooms],
  ].filter(([, , list]) => list.length).map(([scope, title, list]) => {
    const count = Object.keys(mode[scope] || {}).length;
    return panel._details(`mode:${mode.id}:${scope}`, `${title}${count ? ` (${count} set)` : ""}`, list.map((x) => set(scope, x.id, x.name)).join(""));
  }).join("");
  return `<div class="card">
    <label class="f"><span>Name</span><input type="text" value="${esc(mode.name)}" ${data("name")}></label>
    <label class="f"><span>Starts from</span><select ${data("base")}>${options(bases, mode.base || "schedule")}</select><small>Anything this mode does not set comes from here</small></label>
    <button class="btn secondary" data-action="modeschedule" data-id="${esc(mode.id)}">See this mode's schedule ›</button>
    ${set("house", "", "Whole house", "What every room does, unless its floor, group or room is set below")}
    ${places ? note("A room beats its group, and a group beats its floor.") : ""}
    ${places}
    <label class="f"><span>Temperature types use the values for</span><select ${data("context")}>${options(CONTEXT_LABEL, fromBase(modes, mode, "context", "home"))}</select><small>Each type has a home, away and holiday temperature. This picks which one.</small></label>
    ${check("ignore_presence", fromBase(modes, mode, "ignore_presence", false), "Ignore who is home", "Rooms follow this mode even when no one is detected in them")}
    ${check("ready_for_end", mode.ready_for_end !== false, "Warm the house ready for the end time", "If you set an end time, rooms start early so they are warm by then")}
    ${check("nobody_home", mode.nobody_home, "Start when nobody is home", "Only one mode can have this. It ends when someone is back.")}
    ${panel._pick("Linked switch", `house_modes.${i}.entity`, ["input_boolean", "switch", "binary_sensor"], { hint: "Optional. On starts the mode, off ends it. Tempera only flips it when Active." })}
    <label class="f"><span>Who can switch it</span><select ${data("who")}>${options(WHO_LABEL, who)}</select><small>Only admins can change what a mode does</small></label>
    ${people}
    <div class="between">
      <button class="link" data-action="movemode" data-i="${i}" data-by="-1" ${i ? "" : "disabled"}>Move up</button>
      <button class="link" data-action="copymode" data-i="${i}">Copy</button>
      <button class="link" data-action="delmode" data-i="${i}">Delete</button></div></div>`;
}

const summary = (modes, mode) => {
  const parts = [mode.house ? "Changes the whole house" : "Follows the schedule"];
  const n = ["floors", "groups", "rooms"].reduce((a, k) => a + Object.keys(mode[k] || {}).length, 0);
  if (n) parts.push(`${n} exception${n === 1 ? "" : "s"}`);
  if (mode.nobody_home) parts.push("starts when nobody is home");
  return parts.join(" · ");
};

export function modesPage(panel) {
  const modes = (panel.cfg.house_modes ||= []);
  const now = panel.live?.hub ? `<div class="card"><h2>Now ${tip("modenow", "Tap a mode to switch to it. Then you can give it an end time, or book one for later.")}</h2>${houseControl(panel.live.hub)}</div>` : "";
  return `${now}<h2 style="margin:4px 0 0;font-size:18px">Your modes</h2>
    ${modes.map((m) => menuRow(m.name, summary(modes, m), `data-action="openmode" data-id="${esc(m.id)}"`)).join("")}
    <button class="btn secondary" data-action="addmode">+ New mode</button>`;
}

export function modePage(panel, id) {
  const modes = (panel.cfg.house_modes ||= []);
  const i = modes.findIndex((m) => m.id === id);
  const back = `<button class="link" data-action="to" data-path="modes">‹ All modes</button>`;
  return i < 0 ? `${back}<p class="muted">That mode no longer exists.</p>` : `${back}<h2 style="margin:0">${esc(modes[i].name)}</h2>${modeCard(panel, modes[i], i)}`;
}

function freshId(modes, name) {
  const taken = new Set(["schedule", ...modes.map((m) => m.id)]);
  const stem = slugify(name) || "mode";
  let id = stem;
  for (let n = 2; taken.has(id); n++) id = `${stem}_${n}`;
  return id;
}

/** A two hour time after the latest one, so it starts out without overlapping. */
function nextTime(rows) {
  const last = rows.map((r) => r[1]).sort().at(-1) || "15:00";
  const [h, m] = last.split(":").map(Number);
  const start = h >= 23 || h < 1 ? "12:00" : last;
  const end = `${String(Math.min(Number(start.split(":")[0]) + 2, 23)).padStart(2, "0")}:${String(h >= 23 || h < 1 ? 0 : m).padStart(2, "0")}`;
  return [start, end, rows.at(-1)?.[2] || "comfort"];
}

export function modeAction(panel, d) {
  const modes = panel.cfg.house_modes;
  const i = Number(d.i), mode = modes[i];
  if (d.action === "addmode" || d.action === "copymode") {
    const name = (prompt("Name of the new mode?", mode ? `${mode.name} copy` : "") || "").trim();
    if (!name) return;
    if ([...modes.map((m) => m.name), "schedule"].some((n) => n.toLowerCase() === name.toLowerCase())) {
      panel.msg = { kind: "err", text: `There is already a mode called ${name}.` };
      return;
    }
    const id = freshId(modes, name);
    const made = mode ? { ...clone(mode), id, name, nobody_home: false } : { id, name, base: "schedule", who: "rooms", ready_for_end: true };
    if (mode) delete made.entity;
    modes.push(made);
    panel.to(`modes/${id}`);
  } else if (d.action === "delmode") {
    const built = modes.filter((m) => m.base === mode.id).map((m) => m.name);
    if (built.length) panel.msg = { kind: "err", text: `${built.join(", ")} starts from ${mode.name}. Change that first.` };
    else if (confirm(`Delete the ${mode.name} mode?`)) { modes.splice(i, 1); panel.to("modes"); }
  } else if (d.action === "movemode") {
    modes.splice(i + Number(d.by), 0, ...modes.splice(i, 1));
  } else {
    const s = read(mode, d.scope, d.key);
    if (d.action === "addrow") s.ranges.push(nextTime(s.ranges));
    else s.ranges.splice(Number(d.row), 1);
  }
}

export function modeValue(panel, d, value) {
  const modes = panel.cfg.house_modes;
  const mode = modes[Number(d.i)];
  const s = d.scope ? read(mode, d.scope, d.key) : null;
  switch (d.what) {
    case "kind": {
      const made = value === "follow" ? { follow: "schedule" }
        : value === "temp" ? { target: 12 }
        : value === "ranges" ? { ranges: [["07:00", "09:00", "comfort"]], base: "eco" }
        : value ? { target: value.slice(5) } : null;
      write(mode, d.scope, d.key, made);
      break;
    }
    case "temp": s.target = Number(value); break;
    case "from": s.ranges[Number(d.row)][0] = value; break;
    case "to": s.ranges[Number(d.row)][1] = value; break;
    case "type": s.ranges[Number(d.row)][2] = value; break;
    case "base": if (d.scope) s.base = value; else mode.base = value; break;
    case "who": mode.who = value === "people" ? [] : value; break;
    case "person": mode.who = value ? [...mode.who, d.user] : mode.who.filter((u) => u !== d.user); break;
    case "nobody_home": if (value) modes.forEach((m) => { m.nobody_home = false; }); mode.nobody_home = value; break;
    default: mode[d.what] = value;
  }
}
