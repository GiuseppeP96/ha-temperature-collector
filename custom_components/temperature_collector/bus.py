"""Collector reads on a Modbus line shared with the other collectors."""
from __future__ import annotations

import asyncio
from collections.abc import Mapping
import logging
from typing import Any

from pymodbus.client import AsyncModbusSerialClient, AsyncModbusTcpClient
from pymodbus.framer import FramerType

from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant

from .modbus_line import ModbusLine, acquire_line, release_line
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
    """Read access to one collector line; requests are serialized by the shared line."""

    def __init__(self, line: ModbusLine) -> None:
        self.line = line

    @classmethod
    def standalone(cls, data: Mapping[str, Any]) -> ModbusBus:
        """A bus that is not shared, for the connection test of the config flow."""
        return cls(ModbusLine(lambda: _make_client(data)))

    async def _call(self, method: str, slave: int, address: int, **kwargs: Any) -> Any:
        """One request on the shared line; transport failures discard the client."""
        loop = asyncio.get_running_loop()
        line = self.line
        async with line.lock:
            try:
                if line.last_end is not None:
                    delay = _MIN_GAP - (loop.time() - line.last_end)
                    if delay > 0:
                        await asyncio.sleep(delay)
                client = line.get_client()
                if not client.connected and not await client.connect():
                    raise BusError("Could not connect")
                response = await getattr(client, method)(address, device_id=slave, **kwargs)
                if response is None:
                    raise BusError("no response")
            except asyncio.CancelledError:
                line.discard()
                raise
            except Exception as err:
                line.discard()
                raise BusError(f"{method} at {address}: {err}") from err
            finally:
                line.last_end = loop.time()
        return response

    async def read_registers(self, slave: int, function: int, address: int, count: int) -> list[int]:
        method = "read_input_registers" if function == 4 else "read_holding_registers"
        response = await self._call(method, slave, address, count=count)
        if response.isError():
            raise BusResponseError(f"{method} at {address}: {response}")
        registers: list[int] = list(response.registers)
        if len(registers) < count:
            raise BusResponseError(f"{method} at {address}: short response")
        return registers[:count]

    async def write_register(self, slave: int, address: int, value: int) -> None:
        """Write one holding register with FC06."""
        response = await self._call("write_register", slave, address, value=value)
        if response.isError():
            raise BusResponseError(f"write_register at {address}: {response}")

    def close(self) -> None:
        self.line.discard()


def acquire_bus(hass: HomeAssistant, data: Mapping[str, Any]) -> ModbusBus:
    return ModbusBus(acquire_line(hass, DOMAIN, data, lambda: _make_client(data)))


def release_bus(hass: HomeAssistant, data: Mapping[str, Any]) -> None:
    release_line(hass, DOMAIN, data)
