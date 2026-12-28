"""Config and options flow for Battery Value."""
from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers import selector as sel

from .const import (
    CONF_BATT_CHARGE_ENTITY,
    CONF_BATT_DISCHARGE_ENTITY,
    CONF_BATT_ENTITY,
    CONF_BATT_MODE,
    CONF_BATT_POSITIVE_IS_CHARGE,
    CONF_CAPACITY,
    CONF_EFFICIENCY,
    CONF_FEED_IN_ENTITY,
    CONF_FEED_IN_FIXED,
    CONF_GRID_ENTITY,
    CONF_GRID_IMPORT_ENTITY,
    CONF_GRID_MODE,
    CONF_GRID_POSITIVE_IS_IMPORT,
    CONF_INITIAL_PRICE,
    CONF_PRICE_ENTITY,
    CONF_PV_ENTITY,
    CONF_SOC_ENTITY,
    CONF_USE_MEASURED_EFF,
    DEFAULT_EFFICIENCY,
    DEFAULT_FEED_IN,
    DOMAIN,
    MODE_COMBINED,
    MODE_SEPARATE,
)

SENSOR = sel.EntitySelector(sel.EntitySelectorConfig(domain=["sensor", "input_number"]))
MODE = sel.SelectSelector(
    sel.SelectSelectorConfig(
        options=[MODE_COMBINED, MODE_SEPARATE],
        translation_key="mode",
        mode=sel.SelectSelectorMode.LIST,
    )
)


def _opt(key: str, defaults: dict[str, Any]) -> vol.Optional:
    """Optional field; the stored value is only suggested (so it can be cleared)."""
    if defaults.get(key) not in (None, ""):
        return vol.Optional(key, description={"suggested_value": defaults[key]})
    return vol.Optional(key)


def _req(key: str, defaults: dict[str, Any], default: Any = None) -> vol.Required:
    if defaults.get(key) is not None:
        return vol.Required(key, default=defaults[key])
    if default is not None:
        return vol.Required(key, default=default)
    return vol.Required(key)


class _Steps:
    """Steps shared by the config flow and the options flow."""

    _data: dict[str, Any]

    def _defaults(self) -> dict[str, Any]:
        return {}

    def _finish(self) -> ConfigFlowResult:
        raise NotImplementedError

    async def async_step_sensors(self, user_input=None) -> ConfigFlowResult:
        d = {**self._defaults(), **self._data}
        if user_input is not None:
            self._data.update(user_input)
            return await self.async_step_grid()
        schema = vol.Schema(
            {
                _req(CONF_PRICE_ENTITY, d): SENSOR,
                _req(CONF_GRID_MODE, d, MODE_COMBINED): MODE,
                _req(CONF_BATT_MODE, d, MODE_COMBINED): MODE,
            }
        )
        return self.async_show_form(step_id="sensors", data_schema=schema)

    async def async_step_grid(self, user_input=None) -> ConfigFlowResult:
        d = {**self._defaults(), **self._data}
        combined = self._data[CONF_GRID_MODE] == MODE_COMBINED
        if user_input is not None:
            self._data.update(user_input)
            return await self.async_step_battery()
        if combined:
            schema = vol.Schema(
                {
                    _req(CONF_GRID_ENTITY, d): SENSOR,
                    vol.Required(
                        CONF_GRID_POSITIVE_IS_IMPORT,
                        default=d.get(CONF_GRID_POSITIVE_IS_IMPORT, True),
                    ): sel.BooleanSelector(),
                }
            )
        else:
            schema = vol.Schema({_req(CONF_GRID_IMPORT_ENTITY, d): SENSOR})
        return self.async_show_form(
            step_id="grid_combined" if combined else "grid_separate", data_schema=schema
        )

    async def async_step_battery(self, user_input=None) -> ConfigFlowResult:
        d = {**self._defaults(), **self._data}
        combined = self._data[CONF_BATT_MODE] == MODE_COMBINED
        if user_input is not None:
            self._data.update(user_input)
            return await self.async_step_settings()
        if combined:
            schema = vol.Schema(
                {
                    _req(CONF_BATT_ENTITY, d): SENSOR,
                    vol.Required(
                        CONF_BATT_POSITIVE_IS_CHARGE,
                        default=d.get(CONF_BATT_POSITIVE_IS_CHARGE, True),
                    ): sel.BooleanSelector(),
                }
            )
        else:
            schema = vol.Schema(
                {
                    _req(CONF_BATT_CHARGE_ENTITY, d): SENSOR,
                    _req(CONF_BATT_DISCHARGE_ENTITY, d): SENSOR,
                }
            )
        return self.async_show_form(
            step_id="battery_combined" if combined else "battery_separate", data_schema=schema
        )

    async def async_step_settings(self, user_input=None) -> ConfigFlowResult:
        d = {**self._defaults(), **self._data}
        if user_input is not None:
            for key in (
                CONF_FEED_IN_ENTITY,
                CONF_SOC_ENTITY,
                CONF_CAPACITY,
                CONF_INITIAL_PRICE,
                CONF_PV_ENTITY,
            ):
                if key not in user_input:
                    self._data.pop(key, None)
            self._data.update(user_input)
            return self._finish()
        number = lambda lo, hi, step, unit: sel.NumberSelector(  # noqa: E731
            sel.NumberSelectorConfig(
                min=lo, max=hi, step=step, unit_of_measurement=unit, mode=sel.NumberSelectorMode.BOX
            )
        )
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_FEED_IN_FIXED, default=d.get(CONF_FEED_IN_FIXED, DEFAULT_FEED_IN)
                ): number(-1, 1, 0.001, "EUR/kWh"),
                _opt(CONF_FEED_IN_ENTITY, d): SENSOR,
                vol.Required(
                    CONF_EFFICIENCY, default=d.get(CONF_EFFICIENCY, DEFAULT_EFFICIENCY)
                ): number(50, 100, 0.5, "%"),
                _opt(CONF_CAPACITY, d): number(0.1, 1000, 0.01, "kWh"),
                _opt(CONF_SOC_ENTITY, d): SENSOR,
                _opt(CONF_PV_ENTITY, d): SENSOR,
                vol.Required(
                    CONF_USE_MEASURED_EFF, default=d.get(CONF_USE_MEASURED_EFF, False)
                ): sel.BooleanSelector(),
                _opt(CONF_INITIAL_PRICE, d): number(-100, 100, 0.1, "ct/kWh"),
            }
        )
        return self.async_show_form(step_id="settings", data_schema=schema)


_Steps.async_step_grid_combined = _Steps.async_step_grid
_Steps.async_step_grid_separate = _Steps.async_step_grid
_Steps.async_step_battery_combined = _Steps.async_step_battery
_Steps.async_step_battery_separate = _Steps.async_step_battery


class BatteryValueConfigFlow(_Steps, ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._data: dict[str, Any] = {}

    async def async_step_user(self, user_input=None) -> ConfigFlowResult:
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        return await self.async_step_sensors(user_input)

    def _finish(self) -> ConfigFlowResult:
        return self.async_create_entry(title="Battery Value", data=self._data)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return BatteryValueOptionsFlow()


class BatteryValueOptionsFlow(_Steps, OptionsFlow):
    def __init__(self) -> None:
        self._data: dict[str, Any] = {}

    def _defaults(self) -> dict[str, Any]:
        return {**self.config_entry.data, **self.config_entry.options}

    async def async_step_init(self, user_input=None) -> ConfigFlowResult:
        return await self.async_step_sensors(user_input)

    def _finish(self) -> ConfigFlowResult:
        return self.async_create_entry(title="", data=self._data)
