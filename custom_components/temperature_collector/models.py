"""Supported temperature collector models and temperature decoding.

All models answer with one signed 16-bit register per channel, in tenths of a
degree Celsius. The value 0x8000 means "no sensor connected or sensor error".
NTC boards also report each probe's resistance, so a probe with a Beta other
than the one the board is calibrated for can be converted here.
"""
from __future__ import annotations

from dataclasses import dataclass
import math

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
    # NTC boards also report the resistance of each probe (FC03, unsigned, 0.01 kΩ).
    resistance_register: int | None = None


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
            min_c=-55, max_c=150, offset_register=0x0040, resistance_register=0x0020,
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


SOURCE_BOARD = "board"  # temperature computed by the board (its own NTC curve)
SOURCE_BETA = "beta"  # resistance converted here with the Beta of the probe
T25_KELVIN = 298.15


@dataclass(frozen=True)
class Probe:
    """NTC probe read through its resistance: nominal resistance at 25 °C and Beta."""

    r25_kohm: float
    beta: float


def decode_resistance(raw: int) -> float | None:
    """kΩ, or None for a short (0) or an open circuit (0xFFFF)."""
    if not 0 <= raw <= 0xFFFF:
        raise ValueError("Register value out of range")
    return None if raw in (0, 0xFFFF) else raw / 100


def beta_temperature(r_kohm: float, probe: Probe, model: CollectorModel) -> float | None:
    """°C from the Beta equation 1/T = 1/T25 + ln(R/R25)/B, or None when implausible."""
    kelvin = 1 / (1 / T25_KELVIN + math.log(r_kohm / probe.r25_kohm) / probe.beta)
    value = round(kelvin - 273.15, 2)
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
