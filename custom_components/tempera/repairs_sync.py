"""Shows what is wrong under Settings > Repairs, as one warning that lists every current problem."""
from __future__ import annotations

from typing import TYPE_CHECKING

from .const import DOMAIN

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

ISSUE = "problems"


def sync_problems(hass: "HomeAssistant", problems: list[str]) -> None:
    from homeassistant.helpers import issue_registry as ir

    if not problems:
        ir.async_delete_issue(hass, DOMAIN, ISSUE)
        return
    ir.async_create_issue(
        hass, DOMAIN, ISSUE, is_fixable=False, severity=ir.IssueSeverity.WARNING,
        translation_key=ISSUE, translation_placeholders={"list": "\n".join(f"- {p}" for p in problems)},
    )
