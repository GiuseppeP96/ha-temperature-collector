"""One temperature sensor per channel that has a probe connected."""
from __future__ import annotations

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import CollectorConfigEntry, CollectorCoordinator

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant, entry: CollectorConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator = entry.runtime_data
    added: set[int] = set()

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


class ChannelSensor(CoordinatorEntity[CollectorCoordinator], SensorEntity):
    _attr_has_entity_name = True
    _attr_translation_key = "channel"
    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_suggested_display_precision = 1

    def __init__(self, coordinator: CollectorCoordinator, channel: int) -> None:
        super().__init__(coordinator)
        self.channel = channel
        entry_id = coordinator.config_entry.entry_id
        self._attr_unique_id = f"{entry_id}_ch{channel}"
        self._attr_translation_placeholders = {"channel": str(channel)}
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry_id)},
            name=coordinator.config_entry.title,
            manufacturer=coordinator.model.manufacturer,
            model=coordinator.model.name,
        )

    @property
    def native_value(self) -> float | None:
        return self.coordinator.data.get(self.channel)

    @property
    def available(self) -> bool:
        # A probe that is unplugged reads 0x8000: the sensor becomes unavailable.
        return super().available and self.native_value is not None
