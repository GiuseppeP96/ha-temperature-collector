"""Supported temperature collector models and temperature decoding.

All models answer with one signed 16-bit register per channel, in tenths of a
degree Celsius. The value 0x8000 means "no sensor connected or sensor error".
"""
from __future__ import annotations

from dataclasses import dataclass

NO_SENSOR = 0x8000


@dataclass(frozen=True)
class CollectorModel:
    """Register layout of one collector model."""

    key: str
    name: str
    channels: int
    sensor_type: str
    function: int  # Modbus function code used to read the temperatures (3 or 4)
    first_register: int
    min_c: float
    max_c: float
    # First offset (correction) register: read with FC03, written with FC06, signed tenths.
    offset_register: int
    manufacturer: str | None = None


MODELS: dict[str, CollectorModel] = {
    model.key: model
    for model in (
        CollectorModel(
            "n4dsc08", "N4DSC08", 8, "DS18B20", function=4, first_register=0x0000,
            min_c=-55, max_c=125, offset_register=0x00C0, manufacturer="eletechsup",
        ),
        CollectorModel(
            "amdsg08", "AMDSG08", 8, "DS18B20", function=4, first_register=0x0000,
            min_c=-55, max_c=125, offset_register=0x00C0,
        ),
        CollectorModel(
            "r4dcb08", "R4DCB08", 8, "DS18B20", function=3, first_register=0x0000,
            min_c=-55, max_c=125, offset_register=0x0008,
        ),
        CollectorModel(
            "nt28b16", "NT28B16", 16, "NTC", function=3, first_register=0x0000,
            min_c=-55, max_c=150, offset_register=0x0040,
        ),
    )
}


def model_label(model: CollectorModel) -> str:
    return f"{model.name} ({model.channels} × {model.sensor_type})"


def decode_temperature(raw: int, model: CollectorModel) -> float | None:
    """Return °C, or None when the channel has no sensor or an implausible value."""
    if not 0 <= raw <= 0xFFFF:
        raise ValueError("Register value out of range")
    if raw == NO_SENSOR:
        return None
    value = (raw - 0x10000 if raw > 0x7FFF else raw) / 10
    return value if model.min_c <= value <= model.max_c else None


# Offset accepted by the entity, in °C. The datasheets give no range; ±10 °C covers
# any sensible calibration and keeps typing mistakes from producing absurd readings.
OFFSET_MIN = -10.0
OFFSET_MAX = 10.0


def decode_offset(raw: int) -> float:
    if not 0 <= raw <= 0xFFFF:
        raise ValueError("Register value out of range")
    return (raw - 0x10000 if raw > 0x7FFF else raw) / 10


def encode_offset(value: float) -> int:
    """Signed tenths as a 16-bit register value."""
    if not OFFSET_MIN <= value <= OFFSET_MAX:
        raise ValueError("Offset out of range")
    return round(value * 10) & 0xFFFF
