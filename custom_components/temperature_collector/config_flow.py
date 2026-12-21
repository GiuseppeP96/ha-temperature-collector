"""Config flow: pick the model and the address, then the connection."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import probatio as vol
from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntry, ConfigFlowResult
from homeassistant.const import CONF_HOST, CONF_NAME, CONF_PORT
from homeassistant.core import callback
from homeassistant.data_entry_flow import section
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
)

from .bus import BusError, BusResponseError, ModbusBus
from .cloud_mqtt import MqttOptionsFlow
from .const import (
    BAUDRATES,
    CONF_BAUDRATE,
    CONF_MODEL,
    CONF_SERIAL_PORT,
    CONF_SLAVE,
    CONF_TRANSPORT,
    DEFAULT_BAUDRATE,
    DEFAULT_BETA,
    DEFAULT_INTERVAL,
    DEFAULT_PORT,
    DEFAULT_R25,
    DOMAIN,
    FILTER_MAX,
    OPT_FILTER,
    OPT_INTERVAL,
    OPT_PROBES,
    PROBE_BETA,
    PROBE_R25,
    PROBE_SOURCE,
    TRANSPORT_SERIAL,
    TRANSPORTS,
)
from .coordinator import async_read_temperatures
from .modbus_line import line_key
from .models import MODELS, SOURCE_BETA, SOURCE_BOARD, CollectorModel, model_label


def _select(options: list[SelectOptionDict]) -> SelectSelector:
    return SelectSelector(SelectSelectorConfig(options=options))


def _device_schema(defaults: Mapping[str, Any]) -> vol.Schema:
    return vol.Schema({
        vol.Required(CONF_NAME, default=defaults.get(CONF_NAME, "Temperature collector")): str,
        vol.Required(CONF_MODEL, default=defaults.get(CONF_MODEL, "n4dsc08")): _select(
            [SelectOptionDict(value=key, label=model_label(m)) for key, m in MODELS.items()]
        ),
        vol.Required(CONF_SLAVE, default=defaults.get(CONF_SLAVE, 1)): NumberSelector(
            NumberSelectorConfig(min=1, max=247, step=1, mode=NumberSelectorMode.BOX)
        ),
        vol.Required(CONF_TRANSPORT, default=defaults.get(CONF_TRANSPORT, TRANSPORT_SERIAL)): _select(
            [SelectOptionDict(value=t, label=t) for t in TRANSPORTS]
        ),
    })


def _connection_schema(transport: str, defaults: Mapping[str, Any]) -> vol.Schema:
    if transport == TRANSPORT_SERIAL:
        return vol.Schema({
            vol.Required(CONF_SERIAL_PORT, default=defaults.get(CONF_SERIAL_PORT, "")): vol.All(
                str, vol.Length(min=1)
            ),
            vol.Required(CONF_BAUDRATE, default=defaults.get(CONF_BAUDRATE, DEFAULT_BAUDRATE)): vol.In(
                list(BAUDRATES)
            ),
        })
    return vol.Schema({
        vol.Required(CONF_HOST, default=defaults.get(CONF_HOST, "")): vol.All(str, vol.Length(min=1)),
        vol.Required(CONF_PORT, default=defaults.get(CONF_PORT, DEFAULT_PORT)): vol.All(
            vol.Coerce(int), vol.Range(min=1, max=65535)
        ),
    })


def _unique_id(data: Mapping[str, Any]) -> str:
    transport, address, extra = line_key(data)
    target = address if transport == TRANSPORT_SERIAL else f"{address}:{extra}"
    return f"{transport}:{target}:{data[CONF_SLAVE]}"


async def async_test_connection(data: Mapping[str, Any]) -> str | None:
    """Read the temperatures once; return None on success or an error key."""
    bus = ModbusBus.standalone(data)
    try:
        await async_read_temperatures(bus, int(data[CONF_SLAVE]), MODELS[data[CONF_MODEL]])
    except BusResponseError:
        return "wrong_device"
    except (BusError, OSError, TimeoutError, ValueError):
        return "cannot_connect"
    finally:
        bus.close()
    return None


def _probes_schema(model: CollectorModel, stored: Mapping[str, Any]) -> vol.Schema:
    """One section per channel: where the temperature comes from, and the probe."""
    fields: dict[Any, Any] = {}
    for channel in range(1, model.channels + 1):
        conf = stored.get(str(channel), {})
        source = conf.get(PROBE_SOURCE, SOURCE_BOARD)
        fields[vol.Required(f"channel_{channel}")] = section(
            vol.Schema({
                vol.Required(PROBE_SOURCE, default=source): SelectSelector(
                    SelectSelectorConfig(options=[SOURCE_BOARD, SOURCE_BETA], translation_key=PROBE_SOURCE)
                ),
                vol.Required(PROBE_R25, default=conf.get(PROBE_R25, DEFAULT_R25)): NumberSelector(
                    NumberSelectorConfig(min=0.1, max=1000, step=0.01, mode=NumberSelectorMode.BOX,
                                         unit_of_measurement="kΩ")
                ),
                vol.Required(PROBE_BETA, default=conf.get(PROBE_BETA, DEFAULT_BETA)): NumberSelector(
                    NumberSelectorConfig(min=1000, max=10000, step=1, mode=NumberSelectorMode.BOX,
                                         unit_of_measurement="K")
                ),
            }),
            # Channels already converted stay open, the others collapsed.
            {"collapsed": source != SOURCE_BETA},
        )
    return vol.Schema(fields)


class CollectorOptionsFlow(MqttOptionsFlow):
    @property
    def _model(self) -> CollectorModel:
        return MODELS[self.config_entry.data[CONF_MODEL]]

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if self._model.resistance_register is None:
            return await super().async_step_init(user_input)
        return self.async_show_menu(step_id="init", menu_options=["polling", "probes", "mqtt"])

    async def async_step_polling(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        options = self.config_entry.options
        if user_input is not None:
            return self.async_create_entry(data={
                **options,
                OPT_INTERVAL: int(user_input[OPT_INTERVAL]),
                OPT_FILTER: int(user_input[OPT_FILTER]),
            })
        schema = vol.Schema({
            vol.Required(
                OPT_INTERVAL, default=options.get(OPT_INTERVAL, DEFAULT_INTERVAL)
            ): vol.All(vol.Coerce(int), vol.Range(min=5, max=3600)),
            vol.Required(OPT_FILTER, default=options.get(OPT_FILTER, 0)): NumberSelector(
                NumberSelectorConfig(min=0, max=FILTER_MAX, step=1, mode=NumberSelectorMode.BOX,
                                     unit_of_measurement="s")
            ),
        })
        return self.async_show_form(step_id="polling", data_schema=schema)

    async def async_step_probes(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        model = self._model
        if user_input is not None:
            probes: dict[str, dict[str, Any]] = {}
            for channel in range(1, model.channels + 1):
                conf = user_input[f"channel_{channel}"]
                probes[str(channel)] = {
                    PROBE_SOURCE: conf[PROBE_SOURCE],
                    PROBE_R25: float(conf[PROBE_R25]),
                    PROBE_BETA: float(conf[PROBE_BETA]),
                }
            return self.async_create_entry(data={**self.config_entry.options, OPT_PROBES: probes})
        return self.async_show_form(
            step_id="probes",
            data_schema=_probes_schema(model, self.config_entry.options.get(OPT_PROBES) or {}),
        )


class CollectorConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1
    _device: dict[str, Any]

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> CollectorOptionsFlow:
        return CollectorOptionsFlow()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return await self._device_step("user", user_input, {})

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return await self._device_step(
            "reconfigure", user_input, self._get_reconfigure_entry().data
        )

    async def _device_step(
        self, step_id: str, user_input: dict[str, Any] | None, stored: Mapping[str, Any]
    ) -> ConfigFlowResult:
        if user_input is not None:
            # The selector already limits the address to 1-247; it arrives as a float.
            self._device = {**user_input, CONF_SLAVE: int(user_input[CONF_SLAVE])}
            return await self.async_step_connection()
        return self.async_show_form(
            step_id=step_id,
            data_schema=_device_schema(user_input if user_input is not None else stored),
        )

    async def async_step_connection(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        reconfiguring = self.source == config_entries.SOURCE_RECONFIGURE
        entry = self._get_reconfigure_entry() if reconfiguring else None
        transport = self._device[CONF_TRANSPORT]
        if user_input is None:
            same_transport = entry is not None and entry.data[CONF_TRANSPORT] == transport
            return self.async_show_form(
                step_id="connection",
                data_schema=_connection_schema(transport, entry.data if same_transport and entry else {}),
            )
        data = {**self._device, **user_input}
        unique_id = _unique_id(data)
        if entry is None:
            await self.async_set_unique_id(unique_id)
            self._abort_if_unique_id_configured()
        elif any(
            other.entry_id != entry.entry_id and other.unique_id == unique_id
            for other in self._async_current_entries()
        ):
            return self.async_abort(reason="already_configured")
        if error := await async_test_connection(data):
            return self.async_show_form(
                step_id="connection", errors={"base": error},
                data_schema=_connection_schema(transport, user_input),
            )
        if entry is not None:
            return self.async_update_reload_and_abort(
                entry, data=data, unique_id=unique_id, title=data[CONF_NAME]
            )
        return self.async_create_entry(title=data[CONF_NAME], data=data)
