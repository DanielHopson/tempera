/* What both panels share: the shadow root, the header, the tabs and moving between pages. */
import { esc } from "./tempera-lib.js?v=0.19.0";

export const TABS = [["home", "Rooms"], ["schedule", "Schedule"], ["modes", "Modes"], ["insights", "Insights"], ["setup", "Setup"]];

export class Base extends HTMLElement {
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
  _header(title, help = false) {
    return `<header><ha-menu-button></ha-menu-button><h1>${esc(title)}</h1><button class="helpbtn ${help ? "on" : ""}" data-action="help" aria-label="Help for this page" aria-pressed="${help}" title="Help for this page">?</button></header>`;
  }
  _nav(active) {
    return `<nav>${TABS.map(([k, l]) => `<button data-action="nav" data-tab="${k}" class="${k === active ? "active" : ""}">${l}</button>`).join("")}</nav>`;
  }
  _go(path) {
    history.pushState(null, "", path);
    window.dispatchEvent(new CustomEvent("location-changed"));
  }
}
