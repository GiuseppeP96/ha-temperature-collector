"""Diagnostics with connection details redacted."""
from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from .coordinator import CollectorConfigEntry

TO_REDACT = {
    "host", "serial_port", "unique_id", "title", "name",
    "mqtt_host", "mqtt_username", "mqtt_password", "mqtt_ca", "mqtt_cert", "mqtt_key",
}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: CollectorConfigEntry
) -> dict[str, Any]:
    coordinator = entry.runtime_data
    return {
        "entry": async_redact_data(dict(entry.data), TO_REDACT),
        "options": async_redact_data(dict(entry.options), TO_REDACT),
        "model": coordinator.model.name,
        "last_update_success": coordinator.last_update_success,
        "consecutive_failures": coordinator.failures,
        "temperatures": {str(ch): value for ch, value in coordinator.data.items()},
        "offsets": {str(ch): value for ch, value in coordinator.offsets.items()},
        "filter_time_constant": coordinator.filter.time_constant,
        "unfiltered": {str(ch): value for ch, value in coordinator.unfiltered.items()},
        "converted_channels": {
            str(ch): {"r25_kohm": p.r25_kohm, "beta": p.beta, "resistance_kohm": coordinator.resistances.get(ch)}
            for ch, p in coordinator.probes.items()
        },
    }
