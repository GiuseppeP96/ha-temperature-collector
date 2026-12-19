"""Modbus access shared by every collector on the same physical line.

Modbus RTU allows one master and one request at a time. Several collectors on
one RS485 port (or behind one TCP converter) therefore share a single client
and a single lock, whichever config entries they belong to.
"""
from __future__ import annotations

import asyncio
from collections.abc import Mapping
import logging
from typing import Any

from pymodbus.client import AsyncModbusSerialClient, AsyncModbusTcpClient
from pymodbus.framer import FramerType

from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant

from .const import (
    CONF_BAUDRATE,
    CONF_SERIAL_PORT,
    CONF_TRANSPORT,
    DOMAIN,
    TRANSPORT_RTU_TCP,
    TRANSPORT_SERIAL,
)

_LOGGER = logging.getLogger(__name__)

# Idle time between two requests on the line.
_MIN_GAP = 0.05


class BusError(Exception):
    """Communication failure: no connection or no answer."""


class BusResponseError(BusError):
    """The device answered with a Modbus exception (wrong address or model)."""


def bus_key(data: Mapping[str, Any]) -> tuple[str, str, int]:
    if data[CONF_TRANSPORT] == TRANSPORT_SERIAL:
        return (TRANSPORT_SERIAL, str(data[CONF_SERIAL_PORT]), int(data[CONF_BAUDRATE]))
    return (str(data[CONF_TRANSPORT]), str(data[CONF_HOST]).lower(), int(data[CONF_PORT]))


def _make_client(data: Mapping[str, Any]) -> AsyncModbusSerialClient | AsyncModbusTcpClient:
    """Retries are disabled: HA schedules the next poll anyway."""
    if data[CONF_TRANSPORT] == TRANSPORT_SERIAL:
        return AsyncModbusSerialClient(
            port=data[CONF_SERIAL_PORT], baudrate=data[CONF_BAUDRATE],
            bytesize=8, parity="N", stopbits=1, timeout=3, retries=0,
        )
    kwargs: dict[str, Any] = {
        "host": data[CONF_HOST], "port": data[CONF_PORT], "timeout": 3, "retries": 0,
    }
    if data[CONF_TRANSPORT] == TRANSPORT_RTU_TCP:
        kwargs["framer"] = FramerType.RTU
    return AsyncModbusTcpClient(**kwargs)


class ModbusBus:
    """One connection with serialized read access."""

    def __init__(self, data: Mapping[str, Any]) -> None:
        self._data = dict(data)
        self._client: Any = None
        self._lock = asyncio.Lock()
        self._last_end: float | None = None
        self.refs = 0

    async def read_registers(self, slave: int, function: int, address: int, count: int) -> list[int]:
        method = "read_input_registers" if function == 4 else "read_holding_registers"
        loop = asyncio.get_running_loop()
        async with self._lock:
            try:
                if self._last_end is not None:
                    delay = _MIN_GAP - (loop.time() - self._last_end)
                    if delay > 0:
                        await asyncio.sleep(delay)
                if self._client is None:
                    self._client = _make_client(self._data)
                if not self._client.connected and not await self._client.connect():
                    raise BusError("Could not connect")
                response = await getattr(self._client, method)(
                    address, count=count, device_id=slave
                )
            except asyncio.CancelledError:
                self.close()
                raise
            except BusError:
                self.close()
                raise
            except Exception as err:
                self.close()
                raise BusError(f"{method} at {address}: {err}") from err
            finally:
                self._last_end = loop.time()
            if response is None:
                self.close()
                raise BusError(f"{method} at {address}: no response")
            if response.isError():
                raise BusResponseError(f"{method} at {address}: {response}")
            registers: list[int] = list(response.registers)
            if len(registers) < count:
                raise BusResponseError(f"{method} at {address}: short response")
            return registers[:count]

    def close(self) -> None:
        client, self._client = self._client, None
        if client is not None:
            try:
                client.close()
            except Exception:  # noqa: BLE001
                _LOGGER.debug("Error closing Modbus client", exc_info=True)


def acquire_bus(hass: HomeAssistant, data: Mapping[str, Any]) -> ModbusBus:
    """Return the bus for this connection, creating it on first use."""
    buses: dict[tuple[str, str, int], ModbusBus] = hass.data.setdefault(DOMAIN, {})
    bus = buses.setdefault(bus_key(data), ModbusBus(data))
    bus.refs += 1
    return bus


def release_bus(hass: HomeAssistant, data: Mapping[str, Any]) -> None:
    buses: dict[tuple[str, str, int], ModbusBus] = hass.data.get(DOMAIN, {})
    key = bus_key(data)
    bus = buses.get(key)
    if bus is None:
        return
    bus.refs -= 1
    if bus.refs <= 0:
        bus.close()
        del buses[key]
