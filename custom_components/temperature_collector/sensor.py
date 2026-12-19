"""One temperature sensor per channel that has a probe connected."""
from __future__ import annotations

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import UnitOfTemperature
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import CollectorConfigEntry, CollectorCoordinator
from .entity import CollectorEntity

# All channels are read by the coordinator with one request.
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: CollectorConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    added: set[int] = set()

    @callback
    def discover() -> None:
        """Add sensors for channels with a probe, including probes connected later."""
        new = [
            ChannelSensor(coordinator, channel)
            for channel, value in sorted(coordinator.data.items())
            if value is not None and channel not in added
        ]
        added.update(sensor.channel for sensor in new)
        if new:
            async_add_entities(new)

    discover()
    entry.async_on_unload(coordinator.async_add_listener(discover))


class ChannelSensor(CollectorEntity, SensorEntity):
    _attr_translation_key = "channel"
    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_suggested_display_precision = 1

    def __init__(self, coordinator: CollectorCoordinator, channel: int) -> None:
        super().__init__(coordinator)
        self.channel = channel
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_ch{channel}"
        self._attr_translation_placeholders = {"channel": str(channel)}

    @property
    def native_value(self) -> float | None:
        return self.coordinator.data.get(self.channel)

    @property
    def available(self) -> bool:
        # An unplugged probe reads 0x8000: the sensor becomes unavailable.
        return super().available and self.native_value is not None
