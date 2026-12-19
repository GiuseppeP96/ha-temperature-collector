"""Offset (temperature correction) entities."""
from __future__ import annotations

import pytest
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er

from custom_components.temperature_collector.models import decode_offset, encode_offset

from .conftest import FakeModbus, make_entry

ENTITY = "number.coll_offset_channel_1"


async def _set(hass: HomeAssistant, value: float, entity: str = ENTITY) -> None:
    await hass.services.async_call(
        "number", "set_value", {"entity_id": entity, "value": value}, blocking=True
    )


def test_offset_encoding() -> None:
    assert encode_offset(-3.0) == 0xFFE2 and decode_offset(0xFFE2) == -3.0
    assert encode_offset(2.0) == 0x14 and decode_offset(0x14) == 2.0
    with pytest.raises(ValueError):
        encode_offset(10.1)
    with pytest.raises(ValueError):
        decode_offset(-1)


async def test_offsets_per_probe_as_configuration(hass: HomeAssistant, modbus: FakeModbus) -> None:
    modbus.memory[0x00C1] = 0xFFF1  # ch2: -1.5 °C
    entry = make_entry(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    numbers = {s.entity_id: s.state for s in hass.states.async_all("number")}
    assert numbers == {
        "number.coll_offset_channel_1": "0.0",
        "number.coll_offset_channel_2": "-1.5",
        "number.coll_offset_channel_4": "0.0",
        "number.coll_offset_channel_8": "0.0",
    }
    reg = er.async_get(hass).async_get(ENTITY)
    assert reg.entity_category is EntityCategory.CONFIG and reg.translation_key == "offset"
    state = hass.states.get(ENTITY)
    assert state.attributes["min"] == -10 and state.attributes["max"] == 10 and state.attributes["step"] == 0.1


async def test_write_confirms_and_refreshes(hass: HomeAssistant, modbus: FakeModbus) -> None:
    entry = make_entry(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await _set(hass, -2.5)
    await hass.async_block_till_done()
    assert ("write", 0x00C0, 0xFFE7, 3) in modbus.calls
    assert hass.states.get(ENTITY).state == "-2.5"


async def test_registers_follow_the_model(hass: HomeAssistant, modbus: FakeModbus) -> None:
    entry = make_entry(hass, model="nt28b16")
    await hass.config_entries.async_setup(entry.entry_id)
    await _set(hass, 1.0, "number.coll_offset_channel_4")
    assert ("write", 0x0043, 10, 3) in modbus.calls
    assert ("holding", 0x0040, 16, 3) in modbus.calls


async def test_write_errors_are_reported(hass: HomeAssistant, modbus: FakeModbus) -> None:
    entry = make_entry(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    coordinator = entry.runtime_data
    with pytest.raises(HomeAssistantError) as err:
        await coordinator.async_set_offset(1, 12)
    assert err.value.translation_key == "offset_out_of_range"
    modbus.ignore_writes = True
    with pytest.raises(HomeAssistantError) as err:
        await _set(hass, 3)
    assert err.value.translation_key == "offset_not_confirmed"
    modbus.ignore_writes = False
    modbus.mode = "raise"
    with pytest.raises(HomeAssistantError) as err:
        await _set(hass, 3)
    assert err.value.translation_key == "offset_write_failed"


async def test_refused_offsets_leave_temperatures_working(hass: HomeAssistant, modbus: FakeModbus) -> None:
    modbus.refuse_offsets = True
    entry = make_entry(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(ENTITY).state == "unavailable"
    assert hass.states.get("sensor.coll_temperature_channel_1").state == "21.9"
    with pytest.raises(HomeAssistantError) as err:
        await entry.runtime_data.async_set_offset(1, 1)
    assert err.value.translation_key == "offset_write_failed"


async def test_offsets_are_reread_periodically(hass: HomeAssistant, modbus: FakeModbus) -> None:
    entry = make_entry(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    coordinator = entry.runtime_data
    modbus.memory[0x00C0] = 5  # changed on the device by another tool
    for _ in range(9):
        await coordinator.async_refresh()
    assert coordinator.offsets[1] == 0.0
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(ENTITY).state == "0.5"
