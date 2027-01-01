"""Registers the Tempera sidebar entry, and the unlisted page behind its admin tabs."""
from __future__ import annotations

import pathlib
from typing import TYPE_CHECKING

from .const import DOMAIN

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

PANEL_DIR = pathlib.Path(__file__).parent / "panel"
STATIC_URL = f"/{DOMAIN}_static"
JS_FILE = "tempera-panel.js"
CARDS_FILE = "tempera-cards.js"
MORE_CARDS_FILE = "tempera-cards-more.js"
ROOMS_CARD_FILE = "tempera-cards-home.js"
VERSION = "0.18.0"  # bump to bust the browser cache when the panel JS changes


async def async_register(hass: "HomeAssistant") -> None:
    from homeassistant.components import panel_custom
    from homeassistant.components.frontend import add_extra_js_url
    from homeassistant.components.http import StaticPathConfig

    if hass.data.get(f"{DOMAIN}_panels"):
        return
    if not hass.data.get(f"{DOMAIN}_static"):  # a route can only be registered once per HA run
        await hass.http.async_register_static_paths([StaticPathConfig(STATIC_URL, str(PANEL_DIR), cache_headers=False)])
        hass.data[f"{DOMAIN}_static"] = True
    module_url = f"{STATIC_URL}/{JS_FILE}?v={VERSION}"
    # One sidebar entry. The admin tabs live at their own address, which has no title so that it stays
    # out of the sidebar. Its data is gated by the backend (websocket).
    await panel_custom.async_register_panel(
        hass, webcomponent_name="tempera-home-panel", frontend_url_path="tempera",
        module_url=module_url, sidebar_title="Tempera", sidebar_icon="mdi:radiator", require_admin=False,
    )
    await panel_custom.async_register_panel(
        hass, webcomponent_name="tempera-admin-panel", frontend_url_path="tempera-admin",
        module_url=module_url, require_admin=False,
    )
    for file in (CARDS_FILE, MORE_CARDS_FILE, ROOMS_CARD_FILE):  # the dashboard cards
        add_extra_js_url(hass, f"{STATIC_URL}/{file}?v={VERSION}")
    hass.data[f"{DOMAIN}_panels"] = True


def async_unregister(hass: "HomeAssistant") -> None:
    from homeassistant.components import frontend

    if hass.data.pop(f"{DOMAIN}_panels", None):
        for file in (CARDS_FILE, MORE_CARDS_FILE, ROOMS_CARD_FILE):
            frontend.remove_extra_js_url(hass, f"{STATIC_URL}/{file}?v={VERSION}")
        frontend.async_remove_panel(hass, "tempera")
        frontend.async_remove_panel(hass, "tempera-admin")
