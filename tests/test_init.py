"""Setup, entities, coordinator, repair issues, diagnostics and the shared bus."""
from __future__ import annotations

import asyncio
from unittest.mock import patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import issue_registry as ir
from pytest_homeassistant_custom_component.components.diagnostics import (
    get_diagnostics_for_config_entry,
)

from custom_components.temperature_collector import bus as bus_module
from custom_components.temperature_collector.bus import BusError, BusResponseError, ModbusBus
from custom_components.temperature_collector.const import DOMAIN
from custom_components.temperature_collector.modbus_line import (
    REGISTRY_KEY,
    ModbusLine,
    line_key,
    release_line,
)
from custom_components.temperature_collector.models import MODELS, decode_temperature, model_label

from .conftest import MQTT_OPTIONS, Broker, FakeModbus, make_entry, settle


def test_decode_temperature() -> None:
    model = MODELS["n4dsc08"]
    assert decode_temperature(219, model) == 21.9
    assert decode_temperature(0xFF90, model) == -11.2
    assert decode_temperature(0x8000, model) is None
    assert decode_temperature(1251, model) is None
    with pytest.raises(ValueError):
        decode_temperature(70000, model)
    assert model_label(MODELS["nt28b16"]) == "NT28B16 (16 × NTC)"


async def test_setup_creates_device_and_probe_sensors(hass: HomeAssistant, modbus: FakeModbus) -> None:
    entry = make_entry(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    states = {s.entity_id: s.state for s in hass.states.async_all("sensor")}
    assert states == {
        "sensor.coll_temperature_channel_1": "21.9",
        "sensor.coll_temperature_channel_2": "-11.2",
        "sensor.coll_temperature_channel_4": "0.0",
        "sensor.coll_temperature_channel_8": "125.0",
    }
    device = dr.async_get(hass).async_get_device_by_identifier((DOMAIN, entry.entry_id), entry.entry_id)
    assert device is not None and device.model_id == "N4DSC08" and device.manufacturer == "eletechsup"


async def test_new_probe_added_and_removed_probe_unavailable(hass: HomeAssistant, modbus: FakeModbus) -> None:
    entry = make_entry(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    modbus.registers[2] = 250
    modbus.registers[7] = 0x8000
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get("sensor.coll_temperature_channel_3").state == "25.0"
    assert hass.states.get("sensor.coll_temperature_channel_8").state == "unavailable"


async def test_setup_retry_when_collector_is_silent(hass: HomeAssistant, modbus: FakeModbus) -> None:
    modbus.mode = "down"
    entry = make_entry(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert not hass.data[REGISTRY_KEY]


async def test_repair_issues_follow_failures(hass: HomeAssistant, modbus: FakeModbus) -> None:
    entry = make_entry(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    coordinator = entry.runtime_data
    issues = ir.async_get(hass)
    modbus.mode = "raise"
    for _ in range(5):
        await coordinator.async_refresh()
    assert issues.async_get_issue(DOMAIN, f"not_responding_{entry.entry_id}") is not None
    assert hass.states.get("sensor.coll_temperature_channel_1").state == "unavailable"
    modbus.mode = "refuse"
    await coordinator.async_refresh()
    assert issues.async_get_issue(DOMAIN, f"not_responding_{entry.entry_id}") is None
    assert issues.async_get_issue(DOMAIN, f"read_refused_{entry.entry_id}") is not None
    modbus.mode = "ok"
    await coordinator.async_refresh()
    assert issues.async_get_issue(DOMAIN, f"read_refused_{entry.entry_id}") is None
    assert coordinator.failures == 0
    assert hass.states.get("sensor.coll_temperature_channel_1").state == "21.9"


async def test_unload_and_shared_line(hass: HomeAssistant, modbus: FakeModbus) -> None:
    first = make_entry(hass, slave=1, name="A")
    second = make_entry(hass, slave=2, name="B")
    await hass.config_entries.async_setup(first.entry_id)
    await hass.async_block_till_done()
    assert second.state is ConfigEntryState.LOADED
    lines = hass.data[REGISTRY_KEY]
    assert len(lines) == 1 and next(iter(lines.values())).refs == 2
    assert await hass.config_entries.async_unload(first.entry_id)
    assert next(iter(lines.values())).refs == 1
    assert await hass.config_entries.async_unload(second.entry_id)
    assert not lines and modbus.closed


async def test_diagnostics_redacts_connection_and_mqtt(hass: HomeAssistant, hass_client, modbus: FakeModbus, broker: Broker) -> None:
    entry = make_entry(hass, options={**MQTT_OPTIONS, "mqtt_password": "secret"})
    await hass.config_entries.async_setup(entry.entry_id)
    await settle(hass)
    diag = await get_diagnostics_for_config_entry(hass, hass_client, entry)
    assert diag["entry"]["host"] == "**REDACTED**"
    assert diag["options"]["mqtt_password"] == "**REDACTED**"
    assert diag["options"]["mqtt_host"] == "**REDACTED**"
    assert diag["temperatures"]["1"] == 21.9 and diag["model"] == "N4DSC08"


async def test_remove_entry_removes_remote_entities(hass: HomeAssistant, modbus: FakeModbus, broker: Broker) -> None:
    entry = make_entry(hass, options=MQTT_OPTIONS)
    await hass.config_entries.async_setup(entry.entry_id)
    await settle(hass)
    assert broker.config("/sensor/")
    await hass.config_entries.async_remove(entry.entry_id)
    await settle(hass)
    assert broker.retained == {}


async def test_remove_entry_without_mqtt(hass: HomeAssistant, modbus: FakeModbus) -> None:
    entry = make_entry(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.config_entries.async_remove(entry.entry_id)
    assert not hass.config_entries.async_entries(DOMAIN)


# --- bus and shared line -----------------------------------------------------------


async def test_bus_errors_discard_the_client(modbus: FakeModbus) -> None:
    bus = ModbusBus.standalone({"transport": "rtu_tcp", "host": "h", "port": 4196})
    assert await bus.read_registers(1, 3, 0, 2) == [219, 0xFF90]
    for mode, error in (("raise", BusError), ("none", BusError), ("down", BusError),
                        ("refuse", BusResponseError), ("short", BusResponseError)):
        modbus.mode = mode
        with pytest.raises(error):
            await bus.read_registers(1, 4, 0, 8)
    assert modbus.closed >= 3
    bus.close()


async def test_bus_serial_client_parameters() -> None:
    with patch.object(bus_module, "AsyncModbusSerialClient") as serial:
        bus_module._make_client({"transport": "serial", "serial_port": "/dev/ttyUSB0", "baudrate": 19200})
    assert serial.call_args.kwargs["baudrate"] == 19200 and serial.call_args.kwargs["retries"] == 0
    with patch.object(bus_module, "AsyncModbusTcpClient") as tcp:
        bus_module._make_client({"transport": "rtu_tcp", "host": "h", "port": 1})
    assert "framer" in tcp.call_args.kwargs


async def test_cancelled_request_discards_client(modbus: FakeModbus) -> None:
    started = asyncio.Event()

    async def hang(*args: object, **kwargs: object) -> None:
        started.set()
        await asyncio.Event().wait()

    modbus.read_input_registers = hang  # type: ignore[method-assign]
    bus = ModbusBus.standalone({"transport": "tcp", "host": "h", "port": 502})
    task = asyncio.create_task(bus.read_registers(1, 4, 0, 8))
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert bus.line.client is None


async def test_line_helpers(hass: HomeAssistant) -> None:
    assert line_key({"transport": "serial", "serial_port": "/dev/x"}) == ("serial", "/dev/x", 0)
    assert line_key({"transport": "tcp", "host": "H", "port": 5}) == ("tcp", "h", 5)
    release_line(hass, DOMAIN, {"transport": "tcp", "host": "nowhere", "port": 1})  # unknown: no error

    class Broken:
        def close(self) -> None:
            raise OSError("boom")

    line = ModbusLine(Broken())
    assert line.get_client() is not None
    line.discard()  # logged, not raised
    assert line.client is not None  # a fixed client is kept
    ModbusLine(lambda: None).discard()  # nothing to close


def test_apply_timeout() -> None:
    from custom_components.temperature_collector.modbus_line import apply_timeout

    class Params:
        timeout_connect = 1.0

    class Ctx:
        comm_params = Params()

    class Client:
        ctx = Ctx()

    client = Client()
    apply_timeout(client, 3.0)
    assert client.ctx.comm_params.timeout_connect == 3.0
    apply_timeout(object(), 3.0)  # clients without those attributes are left alone
