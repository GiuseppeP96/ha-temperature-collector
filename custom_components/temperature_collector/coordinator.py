"""Coordinator: one read of all channels per cycle."""
from __future__ import annotations

from datetime import timedelta
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .bus import BusError, ModbusBus
from .const import CONF_MODEL, CONF_SLAVE, DEFAULT_INTERVAL, OPT_INTERVAL
from .models import MODELS, CollectorModel, decode_temperature

_LOGGER = logging.getLogger(__name__)

type CollectorConfigEntry = ConfigEntry[CollectorCoordinator]


async def async_read_temperatures(
    bus: ModbusBus, slave: int, model: CollectorModel
) -> dict[int, float | None]:
    """Read every channel; None means no sensor on that channel."""
    registers = await bus.read_registers(
        slave, model.function, model.first_register, model.channels
    )
    return {
        channel: decode_temperature(raw, model)
        for channel, raw in enumerate(registers, start=1)
    }


class CollectorCoordinator(DataUpdateCoordinator[dict[int, float | None]]):
    """Channel number (1-based) to temperature in °C, or None without a sensor."""

    config_entry: CollectorConfigEntry

    def __init__(
        self, hass: HomeAssistant, entry: CollectorConfigEntry, bus: ModbusBus
    ) -> None:
        super().__init__(
            hass, _LOGGER, name=entry.title, config_entry=entry,
            update_interval=timedelta(seconds=entry.options.get(OPT_INTERVAL, DEFAULT_INTERVAL)),
        )
        self.bus = bus
        self.model = MODELS[entry.data[CONF_MODEL]]
        self.slave = int(entry.data[CONF_SLAVE])

    async def _async_update_data(self) -> dict[int, float | None]:
        try:
            return await async_read_temperatures(self.bus, self.slave, self.model)
        except BusError as err:
            raise UpdateFailed(f"{self.model.name} @ {self.slave}: {err}") from err
