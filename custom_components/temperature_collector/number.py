"""Temperature correction (offset) of each channel, stored in the collector."""
from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import EntityCategory, UnitOfTemperature
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import CollectorConfigEntry, CollectorCoordinator
from .entity import CollectorEntity
from .models import OFFSET_MAX, OFFSET_MIN

# Writes go one at a time on the RS485 line.
PARALLEL_UPDATES = 1

# Translation key of the offset entities; the MQTT mirror leaves them local.
OFFSET_KEY = "offset"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: CollectorConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    added: set[int] = set()

    @callback
    def discover() -> None:
        """One offset per channel with a probe, like the temperature sensors."""
        new = [
            ChannelOffset(coordinator, channel)
            for channel, value in sorted(coordinator.data.items())
            if value is not None and channel not in added
        ]
        added.update(number.channel for number in new)
        if new:
            async_add_entities(new)

    discover()
    entry.async_on_unload(coordinator.async_add_listener(discover))


class ChannelOffset(CollectorEntity, NumberEntity):
    _attr_translation_key = OFFSET_KEY
    _attr_entity_category = EntityCategory.CONFIG
    _attr_mode = NumberMode.BOX
    _attr_native_min_value = OFFSET_MIN
    _attr_native_max_value = OFFSET_MAX
    _attr_native_step = 0.1
    # A difference of temperatures: no device class, so no °C/°F conversion is applied.
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS

    def __init__(self, coordinator: CollectorCoordinator, channel: int) -> None:
        super().__init__(coordinator)
        self.channel = channel
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_ch{channel}_offset"
        self._attr_translation_placeholders = {"channel": str(channel)}

    @property
    def available(self) -> bool:
        return super().available and self.channel in self.coordinator.offsets

    @property
    def native_value(self) -> float | None:
        return self.coordinator.offsets.get(self.channel)

    async def async_set_native_value(self, value: float) -> None:
        await self.coordinator.async_set_offset(self.channel, value)
