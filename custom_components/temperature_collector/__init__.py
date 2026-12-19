"""Modbus temperature collectors (N4DSC08, AMDSG08, R4DCB08, NT28B16)."""
from __future__ import annotations

from homeassistant.config_entries import ConfigEntry, ConfigEntryNotReady
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .bus import acquire_bus, release_bus
from .cloud_mqtt import EntityMirror, async_withdraw, settings_from_options
from .const import DOMAIN
from .coordinator import CollectorConfigEntry, CollectorCoordinator
from .number import OFFSET_KEY

PLATFORMS = [Platform.NUMBER, Platform.SENSOR]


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
    if (mqtt_settings := settings_from_options(entry.options)) is not None:
        mirror = EntityMirror(
            hass, entry, DOMAIN, mqtt_settings, excluded_translation_keys=frozenset({OFFSET_KEY})
        )
        await mirror.async_start()
        entry.async_on_unload(mirror.async_stop)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: CollectorConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Delete the mirrored entities from the remote Home Assistant."""
    if (settings := settings_from_options(entry.options)) is not None:
        await async_withdraw(hass, entry.entry_id, DOMAIN, settings)
