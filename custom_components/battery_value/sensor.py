"""Sensoren für Battery Value."""
from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfEnergy
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .tracker import Tracker, signal

CT = "ct/kWh"
EUR = "EUR"
KWH = UnitOfEnergy.KILO_WATT_HOUR


def _d(key, unit, dev=None, cls=SensorStateClass.TOTAL, icon=None, prec=2):
    return SensorEntityDescription(
        key=key,
        translation_key=key,
        native_unit_of_measurement=unit,
        device_class=dev,
        state_class=cls,
        icon=icon,
        suggested_display_precision=prec,
    )


MEAS = SensorStateClass.MEASUREMENT
INC = SensorStateClass.TOTAL_INCREASING
MON = SensorDeviceClass.MONETARY
ENE = SensorDeviceClass.ENERGY

DESCRIPTIONS = [
    _d("avg_price", CT, None, MEAS, "mdi:battery-charging-wireless"),
    _d("stored", KWH, SensorDeviceClass.ENERGY_STORAGE, MEAS, None, 2),
    _d("value", EUR, MON, SensorStateClass.TOTAL, None, 3),
    _d("worth_out", EUR, MON, SensorStateClass.TOTAL, "mdi:cash-plus", 3),
    _d("cost_out", EUR, MON, SensorStateClass.TOTAL, "mdi:cash-minus", 3),
    _d("saving", EUR, MON, SensorStateClass.TOTAL, "mdi:piggy-bank", 3),
    _d("charged_grid", KWH, ENE, INC, None, 2),
    _d("charged_pv", KWH, ENE, INC, None, 2),
    _d("discharged", KWH, ENE, INC, None, 2),
    _d("avg_in_grid", CT, None, MEAS, "mdi:transmission-tower-import"),
    _d("avg_out", CT, None, MEAS, "mdi:transmission-tower-export"),
]


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    tracker: Tracker = entry.runtime_data
    async_add_entities(BatteryValueSensor(tracker, entry, d) for d in DESCRIPTIONS)


class BatteryValueSensor(SensorEntity):
    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, tracker: Tracker, entry: ConfigEntry, description) -> None:
        self.entity_description = description
        self._tracker = tracker
        self._attr_unique_id = f"{entry.entry_id}_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name="Battery Value",
            manufacturer="Battery Value",
        )

    @property
    def native_value(self):
        return self._tracker.values()[self.entity_description.key]

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, signal(self._tracker.entry.entry_id), self._handle_update
            )
        )

    @callback
    def _handle_update(self) -> None:
        self.async_write_ha_state()
