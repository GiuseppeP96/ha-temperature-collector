"""Diagnostics with connection details redacted."""
from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from .coordinator import CollectorConfigEntry

TO_REDACT = {"host", "serial_port", "unique_id", "title", "name"}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: CollectorConfigEntry
) -> dict[str, Any]:
    coordinator = entry.runtime_data
    return {
        "entry": async_redact_data(dict(entry.data), TO_REDACT),
        "options": dict(entry.options),
        "model": coordinator.model.name,
        "last_update_success": coordinator.last_update_success,
        "temperatures": {str(ch): value for ch, value in coordinator.data.items()},
    }
