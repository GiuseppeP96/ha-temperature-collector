"""Modbus temperature collectors (N4DSC08, AMDSG08, R4DCB08, NT28B16)."""
from __future__ import annotations

from homeassistant.config_entries import ConfigEntryNotReady
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .bus import acquire_bus, release_bus
from .coordinator import CollectorConfigEntry, CollectorCoordinator

PLATFORMS = [Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: CollectorConfigEntry) -> bool:
    data = dict(entry.data)
    bus = acquire_bus(hass, data)
    coordinator = CollectorCoordinator(hass, entry, bus)
    try:
        await coordinator.async_config_entry_first_refresh()
    except ConfigEntryNotReady:
        release_bus(hass, data)
        raise
    entry.async_on_unload(lambda: release_bus(hass, data))
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: CollectorConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
