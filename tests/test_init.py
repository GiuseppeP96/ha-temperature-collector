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


def _resistance(celsius: float, r25: float, beta: float) -> int:
    """Register value (0.01 kΩ) of an NTC probe at `celsius`."""
    import math
    return round(r25 * math.exp(beta * (1 / (celsius + 273.15) - 1 / 298.15)) * 100)


def test_resistance_and_beta_conversion() -> None:
    from custom_components.temperature_collector.models import Probe, beta_temperature, decode_resistance
    model = MODELS["nt28b16"]
    probe = Probe(20.0, 4230.0)
    assert decode_resistance(0) is None and decode_resistance(0xFFFF) is None
    assert decode_resistance(2548) == 25.48
    with pytest.raises(ValueError):
        decode_resistance(-1)
    for celsius in (-10, 0, 20, 25, 60):
        resistance = decode_resistance(_resistance(celsius, 20, 4230))
        assert resistance is not None
        assert abs(beta_temperature(resistance, probe, model) - celsius) < 0.05
    assert beta_temperature(0.01, probe, model) is None  # far above 150 °C


def test_low_pass_filter() -> None:
    from custom_components.temperature_collector.coordinator import LowPass
    off = LowPass(0)
    assert off.apply({1: 20.0}, 0) == {1: 20.0}
    ema = LowPass(30)
    assert ema.apply({1: 20.0, 2: None}, 0) == {1: 20.0, 2: None}  # seeded by the first reading
    smoothed = ema.apply({1: 21.0, 2: 5.0}, 30)[1]
    assert smoothed is not None and abs(smoothed - (20 + 1 - 0.36788)) < 0.01  # 63 % of the step
    assert ema.apply({1: None, 2: 6.0}, 60)[1] is None  # a missing value resets the channel
    assert ema.apply({1: 30.0, 2: 6.0}, 90)[1] == 30.0


async def test_ntc_channels_converted_from_resistance(hass: HomeAssistant, hass_client, modbus: FakeModbus) -> None:
    probes = {
        "1": {"source": "beta", "r25": 20.0, "beta": 4230.0},
        "2": {"source": "beta", "r25": 20.0, "beta": 4230.0},
        "3": {"source": "beta", "r25": 20.0, "beta": 4230.0},
        "4": {"source": "board", "r25": 10.0, "beta": 3950.0},
    }
    entry = make_entry(hass, model="nt28b16", options={"probes": probes, "filter_time_constant": 60})
    modbus.memory[0x20] = _resistance(20.0, 20, 4230)  # ch1: the board says 21.9
    modbus.memory[0x21] = 0  # ch2: shorted probe
    modbus.memory[0x22] = 2000  # ch3: the board reports no probe, it stays without one
    await hass.config_entries.async_setup(entry.entry_id)
    coordinator = entry.runtime_data
    assert abs(coordinator.data[1] - 20.0) < 0.05
    assert coordinator.data[2] is None and coordinator.data[3] is None
    assert coordinator.data[4] == 0.0  # board reading kept
    assert ("holding", 0x20, 16, 3) in modbus.calls
    modbus.memory[0x20] = _resistance(22.0, 20, 4230)
    with patch("custom_components.temperature_collector.coordinator.monotonic",
               return_value=coordinator.filter._state[1][1] + 30):
        await coordinator.async_refresh()
    assert 20.0 < coordinator.data[1] < 22.0  # smoothed
    assert abs(coordinator.unfiltered[1] - 22.0) < 0.05
    diag = await get_diagnostics_for_config_entry(hass, hass_client, entry)
    assert diag["converted_channels"]["1"]["r25_kohm"] == 20.0
    assert diag["filter_time_constant"] == 60


async def test_resistance_read_failure_fails_the_reading(hass: HomeAssistant, modbus: FakeModbus) -> None:
    entry = make_entry(hass, model="nt28b16", options={"probes": {"1": {"source": "beta", "r25": 20, "beta": 4230}}})
    await hass.config_entries.async_setup(entry.entry_id)
    modbus.refuse_offsets = True  # every register outside the temperature block is refused
    await entry.runtime_data.async_refresh()
    assert not entry.runtime_data.last_update_success


def test_probes_ignored_on_boards_without_resistance() -> None:
    from custom_components.temperature_collector.coordinator import probes_from_options
    options = {"probes": {"1": {"source": "beta", "r25": 20, "beta": 4230}, "99": {"source": "beta", "r25": 1, "beta": 1}}}
    assert probes_from_options(options, MODELS["n4dsc08"]) == {}
    assert list(probes_from_options(options, MODELS["nt28b16"])) == [1]
