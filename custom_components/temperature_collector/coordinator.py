"""Coordinator: one read of all channels per cycle, repair issue when the collector stays silent."""
from __future__ import annotations

from datetime import timedelta
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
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
    OFFSET_REFRESH_EVERY,
    OPT_INTERVAL,
)
from .models import MODELS, CollectorModel, decode_offset, decode_temperature, encode_offset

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
        # Channel -> offset in °C; empty when the collector refuses the offset registers.
        self.offsets: dict[int, float] = {}
        self._cycle = 0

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
        if self._cycle % OFFSET_REFRESH_EVERY == 0:
            await self._async_read_offsets()
        self._cycle += 1
        return data

    async def _async_read_offsets(self) -> None:
        """Offsets are configuration: a failure leaves them unavailable, not the temperatures."""
        try:
            registers = await self.bus.read_registers(
                self.slave, 3, self.model.offset_register, self.model.channels
            )
        except BusError as err:
            _LOGGER.debug("%s: offsets not readable: %s", self.config_entry.title, err)
            self.offsets = {}
            return
        self.offsets = {
            channel: decode_offset(raw) for channel, raw in enumerate(registers, start=1)
        }

    async def async_set_offset(self, channel: int, value: float) -> None:
        """Write the correction of one channel, confirm it by reading it back, refresh."""
        try:
            raw = encode_offset(value)
        except ValueError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="offset_out_of_range",
            ) from err
        address = self.model.offset_register + channel - 1
        try:
            await self.bus.write_register(self.slave, address, raw)
            readback = await self.bus.read_registers(self.slave, 3, address, 1)
        except BusError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="offset_write_failed",
                translation_placeholders={"channel": str(channel), "error": str(err)},
            ) from err
        if readback[0] != raw:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="offset_not_confirmed",
                translation_placeholders={"channel": str(channel)},
            )
        self.offsets[channel] = decode_offset(raw)
        # The temperatures already include the new correction.
        await self.async_request_refresh()
