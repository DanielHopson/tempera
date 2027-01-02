/* - tempera-rooms-card : the whole house built from your floors, groups and rooms. Nothing to set up.
 * Plain ES module, no build step. What may be changed is enforced by the backend; this file only draws.
 */
import { TemperaHouseCard, STYLE, advanceLabel, cap, clock, deg, define, esc, nextChange, openRoom } from "./tempera-cards.js?v=0.19.0";
import { headed, pauseControl, typeColour } from "./tempera-lib.js?v=0.19.0";

const ICON = {
  comfort: "M7 10V7a2 2 0 0 1 2-2h6a2 2 0 0 1 2 2v3M3 12a2 2 0 0 1 4 0v2h10v-2a2 2 0 0 1 4 0v5H3zM5 17v2M19 17v2",
  eco: "M5 19c0-9 6-14 14-14 0 9-5 14-13 14M5 19l7-7",
  boost: "M13 3L5 14h6l-1 7 9-12h-6z",
  other: "M12 4v10M12 14a3 3 0 1 0 0.01 0M9 4h6",
  resume: "M4 12a8 8 0 1 0 2.5-5.8M4 4v5h5",
  advance: "M5 6l7 6-7 6zM13 6l7 6-7 6z",
  power: "M12 3v9M7 6a8 8 0 1 0 10 0",
};
const icon = (name) => `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${ICON[name] || ICON.other}"/></svg>`;

const CSS = `
  button:disabled { opacity: .45; cursor: default; }
  ha-card { display:block; padding:12px; container-type:inline-size; }
  .top { display:flex; justify-content:space-between; align-items:center; gap:8px; }
  .pill { display:inline-flex; align-items:center; gap:6px; padding:4px 10px; border-radius:20px; background:var(--divider-color); font-size:12px; font-weight:600; white-space:nowrap; }
  .pill.on { background:#e64a19; color:#fff; }
  .modes { display:flex; gap:6px; overflow-x:auto; margin:10px 0 2px; scrollbar-width:none; }
  .modes button { flex:none; font:inherit; font-size:13px; padding:7px 12px; border-radius:18px; border:1px solid var(--divider-color); background:none; color:inherit; cursor:pointer; }
  .modes button.on { background:var(--primary-color); border-color:var(--primary-color); color:var(--text-primary-color,#fff); }
  .floorhead { display:flex; justify-content:space-between; align-items:baseline; margin:16px 0 2px; }
  .floorhead h3 { margin:0; font-size:17px; font-weight:500; }
  .grouphead { margin:10px 0 0; font-size:12px; font-weight:600; letter-spacing:.06em; text-transform:uppercase; color:var(--secondary-text-color); }
  .grid { display:grid; grid-template-columns:repeat(auto-fill,minmax(160px,1fr)); gap:8px; margin-top:8px; }
  .blocks { display:flex; flex-wrap:wrap; column-gap:20px; align-items:flex-start; }
  .block { flex:var(--n) 1 calc(var(--n) * 168px - 8px); max-width:calc(var(--n) * 228px - 8px); min-width:0; }
  .block .grid { grid-template-columns:repeat(auto-fit,minmax(160px,1fr)); }
  @container (max-width:500px) {
    .block { flex-basis:100%; max-width:none; }
    .block .grid { grid-template-columns:repeat(auto-fill,minmax(160px,1fr)); }
  }
  .tile { border:1px solid var(--divider-color); border-radius:14px; padding:10px; min-width:0; display:flex; flex-direction:column; gap:6px; }
  .tile.heating { border-color:#e64a19; background:rgba(230,74,25,.07); }
  .tile.off { opacity:.65; }
  .title { display:flex; justify-content:space-between; align-items:center; gap:4px; }
  .title button.name { background:none; border:0; padding:0; font:inherit; font-weight:600; font-size:14px; color:inherit; text-align:left; cursor:pointer; min-width:0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
  .temps { display:flex; align-items:baseline; justify-content:space-between; }
  .now { font-size:28px; font-weight:300; line-height:1; }
  .status { font-size:11px; color:var(--secondary-text-color); min-height:28px; line-height:14px; }
  .set { display:flex; align-items:center; justify-content:space-between; background:var(--divider-color); border-radius:12px; padding:2px; }
  .set b { font-size:17px; font-weight:500; }
  .row { display:flex; gap:4px; }
  .i { flex:1; min-width:0; height:36px; display:flex; align-items:center; justify-content:center; border-radius:10px; border:1px solid var(--divider-color); background:none; color:inherit; cursor:pointer; padding:0; }
  .i.on { color:#fff; border-color:transparent; }
  .i:disabled, .step:disabled { opacity:.3; cursor:default; }
  .i svg { width:19px; height:19px; fill:none; stroke:currentColor; stroke-width:1.8; stroke-linecap:round; stroke-linejoin:round; }
  .step { width:44px; height:34px; border:0; border-radius:10px; background:var(--card-background-color,#fff); color:inherit; font-size:20px; cursor:pointer; }
  .i span { display:none; max-width:100%; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; font-size:10px; line-height:12px; }
  .labels .row .i { flex-direction:column; gap:1px; height:46px; }
  .labels .row .i span { display:block; }
  .tag { flex:none; margin-left:auto; font:inherit; font-size:12px; padding:4px 10px; border-radius:20px; border:1px solid var(--divider-color); background:none; color:inherit; cursor:pointer; }
  .tag.on { border-color:var(--primary-color); color:var(--primary-color); }
  .power { flex:none; width:30px; height:30px; border:0; }
`;

const LABELS_KEY = "tempera-rooms-labels";

export class TemperaRoomsCard extends TemperaHouseCard {
  /** This screen's last choice, or the card's "labels" setting until someone has chosen. */
  get labels() {
    if (this._labels == null) {
      try { const kept = localStorage.getItem(LABELS_KEY); if (kept != null) this._labels = kept === "1"; } catch (_e) { /* not kept */ }
    }
    return this._labels ?? this.config.labels === true;
  }
  static getStubConfig() { return {}; }
  getGridOptions() { return { columns: "full", min_columns: 6 }; }
  _style() { return STYLE + CSS; }

  _click(e) {
    const b = e.target.closest("[data-action]");
    if (!b || b.disabled) return;
    const { action, room, off } = b.dataset;
    if (action === "labels") {
      this._labels = !this.labels;
      try { localStorage.setItem(LABELS_KEY, this._labels ? "1" : "0"); } catch (_e) { /* not kept */ }
      this._render();
    } else if (action === "power") {
      clearTimeout(this.sending[room]);
      delete this.pending[room];
      this._send({ type: "tempera/room_off", room_id: room, off: off !== "true" });
    } else if (action === "boost" || action === "unboost") {
      this._send({ type: "tempera/boost", room_id: room, cancel: action === "unboost" });
    } else if (action === "open") {
      if (!this.inPanel) return openRoom(this._hass, room); // on a dashboard, stay on it
      history.pushState(null, "", `/tempera/room/${room}`);
      window.dispatchEvent(new CustomEvent("location-changed"));
    } else super._click(e);
  }

  _tile(r) {
    const id = `data-room="${esc(r.id)}"`;
    const can = (r.can || []).includes("temporary");
    const value = this._value(r);
    const held = r.override_until || r.boost_until;
    const status = r.reason === "paused" ? "Heating off · frost protection" : r.off ? "Off · frost protection" : r.boost_until ? `Boost until ${clock(r.boost_until)}`
      : r.override_until ? `${r.advanced ? "Advanced" : "Set"} until ${clock(r.override_until)}`
      : `Next: ${nextChange(r.next_step)}`;
    const button = (action, name, label, on, extra = "", short = label) => `<button class="i ${on ? "on" : ""}" ${on ? `style="background:${typeColour(name)}"` : ""} data-action="${action}" ${id} ${extra} aria-label="${esc(label)}" title="${esc(label)}" aria-pressed="${!!on}">${icon(name)}<span>${esc(short)}</span></button>`;
    // light the temperature actually in force: an empty room sits at Eco inside a Comfort time
    const lit = r.off || r.boost_until ? null : r.override_until ? r.override_mode : (r.types || []).find((t) => t.temp === value)?.name;
    const types = (r.types || []).map((t) => button("type", t.name, `${cap(t.name)} ${deg(t.temp)}`, lit === t.name, `data-mode="${esc(t.name)}"`, cap(t.name))).join("");
    const boost = (r.can || []).includes("boost")
      ? button(r.boost_until ? "unboost" : "boost", "boost", r.boost_until ? "Cancel boost" : "Boost", r.boost_until, "", "Boost") : "";
    return `<div class="tile ${r.demand ? "heating" : ""} ${r.off ? "off" : ""}">
      <div class="title"><button class="name" data-action="open" ${id}>${esc(r.name)}</button>
        ${can ? `<button class="i power" data-action="power" data-off="${!!r.off}" ${id} aria-label="${r.off ? "Turn on" : "Turn off"}">${icon("power")}</button>` : ""}</div>
      <div class="temps"><span class="now">${deg(r.current)}</span>${r.demand ? `<span class="flame">Heating</span>` : ""}</div>
      <div class="status">${esc(status)}${r.safety ? `<div class="err">⚠ ${esc(r.safety)}</div>` : ""}${this.note?.room === r.id ? `<div class="err">${esc(this.note.text)}</div>` : ""}</div>
      ${can ? `<div class="set"><button class="step" data-action="nudge" data-by="-0.5" ${id} aria-label="Cooler" ${r.off || value <= (r.min_temp ?? 4) ? "disabled" : ""}>−</button><b>${deg(value)}</b><button class="step" data-action="nudge" data-by="0.5" ${id} aria-label="Warmer" ${r.off || value >= (r.max_temp ?? 30) ? "disabled" : ""}>+</button></div>
      <div class="row">${types}${boost}</div>
      <div class="row">${advanceLabel(r) ? button("advance", "advance", advanceLabel(r), r.advanced, "", r.advanced ? "Cancel" : "Advance") : ""}${button("resume", "resume", "Return to schedule", false, held ? "" : "disabled", "Resume")}</div>`
      : `<div class="status">Target ${deg(value)}</div>`}
    </div>`;
  }

  _head() {
    const h = this.state.hub;
    const firing = h.actual_boiler_on ?? h.boiler_would_fire;
    const total = (h.boiler_runs || []).reduce((sum, [a, z]) => sum + z - a, 0);
    const modes = !h.house_mode || this.config.show_modes === false ? "" : `<div class="modes">${(h.house_modes || []).map((m) =>
      `<button class="${h.house_mode === m.id ? "on" : ""}" data-action="house" data-mode="${esc(m.id)}" aria-pressed="${h.house_mode === m.id}" ${m.can ? "" : "disabled"}>${esc(m.name)}</button>`).join("")}</div>`;
    return `<div class="top"><h2 style="margin:0">${esc(this.config.title ?? "Heating")}</h2>
        <button class="tag ${this.labels ? "on" : ""}" data-action="labels" aria-pressed="${this.labels}">Labels</button>
        <span class="pill ${firing ? "on" : ""}">Boiler ${firing ? "on" : "off"}${h.actual_boiler_on == null ? "" : ` · ${Math.floor(total / 60)}h ${total % 60}m today`}</span></div>
      ${h.card_lock ? `<div role="status"><b>Locked: changes from cards are off.</b></div>` : ""}${modes}${pauseControl(h)}${h.mode === "active" ? "" : `<div class="muted">Watching only: these buttons do not change the heating yet.</div>`}`;
  }

  _render() {
    let body;
    if (this._loadError) body = `<div class="err">${esc(this._loadError)}</div>`;
    else if (!this.state) body = `<div class="muted">Loading…</div>`;
    else {
      const rows = headed(this._rooms(), this.state.groups, this.config.group_by || "both");
      // one block per group, so that groups sit side by side where the screen is wide enough
      const floors = [];
      for (const h of rows) {
        if (h.floor || !floors.length) floors.push({ name: h.floor, blocks: [] });
        const blocks = floors.at(-1).blocks;
        if (h.floor || h.group || !blocks.length) blocks.push({ name: h.group, rooms: [] });
        blocks.at(-1).rooms.push(h.room);
      }
      const block = (b) => `<div class="block" style="--n:${b.rooms.length}">${b.name ? `<div class="grouphead">${esc(b.name)}</div>` : ""}
        <div class="grid">${b.rooms.map((r) => this._tile(r)).join("")}</div></div>`;
      const out = floors.map((f) => `${f.name ? `<div class="floorhead"><h3>${esc(f.name)}</h3></div>` : ""}
        <div class="blocks">${f.blocks.map(block).join("")}</div>`).join("");
      body = this._head() + out;
    }
    this._paint(`<ha-card class="${this.labels ? "labels" : ""}">${body}</ha-card>`);
  }
}

define("tempera-rooms-card", TemperaRoomsCard);
window.customCards = window.customCards || [];
if (!window.customCards.some((c) => c.type === "tempera-rooms-card")) window.customCards.push({ type: "tempera-rooms-card", name: "Tempera rooms", description: "Your floors, groups and rooms, built for you" });
