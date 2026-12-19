"""Coordinator: one read of all channels per cycle, repair issue when the collector stays silent."""
from __future__ import annotations

from datetime import timedelta
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .bus import BusError, BusResponseError, ModbusBus
from .const import (
    CONF_MODEL,
    CONF_SLAVE,
    DEFAULT_INTERVAL,
    DOMAIN,
    FAILURES_BEFORE_ISSUE,
    ISSUE_NOT_RESPONDING,
    ISSUE_REFUSED,
    OPT_INTERVAL,
)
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
        self.failures = 0

    def _issue_id(self, kind: str) -> str:
        return f"{kind}_{self.config_entry.entry_id}"

    def _set_issue(self, kind: str | None) -> None:
        """Keep at most one repair issue for this collector: `kind`, or none."""
        for other in (ISSUE_NOT_RESPONDING, ISSUE_REFUSED):
            if other != kind:
                ir.async_delete_issue(self.hass, DOMAIN, self._issue_id(other))
        if kind is not None:
            ir.async_create_issue(
                self.hass, DOMAIN, self._issue_id(kind),
                is_fixable=False, severity=ir.IssueSeverity.WARNING,
                translation_key=kind,
                translation_placeholders={
                    "name": self.config_entry.title,
                    "model": self.model.name,
                    "slave": str(self.slave),
                },
            )

    async def _async_update_data(self) -> dict[int, float | None]:
        try:
            data = await async_read_temperatures(self.bus, self.slave, self.model)
        except BusError as err:
            self.failures += 1
            if self.failures >= FAILURES_BEFORE_ISSUE:
                refused = isinstance(err, BusResponseError)
                self._set_issue(ISSUE_REFUSED if refused else ISSUE_NOT_RESPONDING)
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="read_failed",
                translation_placeholders={"error": str(err)},
            ) from err
        if self.failures:
            self.failures = 0
            self._set_issue(None)
        return data
