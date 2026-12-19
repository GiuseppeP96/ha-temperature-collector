"""Base entity: every sensor belongs to the device of its collector."""
from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import CollectorCoordinator


class CollectorEntity(CoordinatorEntity[CollectorCoordinator]):
    _attr_has_entity_name = True

    def __init__(self, coordinator: CollectorCoordinator) -> None:
        super().__init__(coordinator)
        entry = coordinator.config_entry
        model = coordinator.model
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer=model.manufacturer,
            model=f"{model.name} ({model.channels} × {model.sensor_type})",
            model_id=model.name,
            serial_number=f"Modbus {coordinator.slave}",
        )
