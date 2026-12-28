"""Sensors for Battery Value."""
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

from .calc import MEASURES, PERIODS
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
    _d("measured_efficiency", "%", None, MEAS, "mdi:percent-circle-outline", 1),
]

# Period sensors (day/month/year). Grid/PV charging is disabled by default.
_UNITS = {
    "saving": (EUR, MON, "mdi:piggy-bank", 2),
    "worth_out": (EUR, MON, "mdi:cash-plus", 2),
    "cost_out": (EUR, MON, "mdi:cash-minus", 2),
    "charged_grid": (KWH, ENE, None, 2),
    "charged_pv": (KWH, ENE, None, 2),
    "discharged": (KWH, ENE, None, 2),
}
for _m in MEASURES:
    for _p in PERIODS:
        _u, _dev, _icon, _prec = _UNITS[_m]
        _desc = SensorEntityDescription(
            key=f"{_m}_{_p}",
            translation_key=f"{_m}_{_p}",
            native_unit_of_measurement=_u,
            device_class=_dev,
            state_class=SensorStateClass.TOTAL,
            icon=_icon,
            suggested_display_precision=_prec,
            entity_registry_enabled_default=_m not in ("charged_grid", "charged_pv"),
        )
        DESCRIPTIONS.append(_desc)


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
    def _period(self) -> str | None:
        key = self.entity_description.key
        for per in PERIODS:
            if key.endswith(f"_{per}"):
                return per
        return None

    @property
    def last_reset(self):
        per = self._period
        return self._tracker.period_start(per) if per else None

    @property
    def extra_state_attributes(self):
        if self.entity_description.key == "measured_efficiency":
            eff = self._tracker._eff
            if not eff:
                return None
            return {
                "window_days": eff["days"],
                "charged_kwh": round(eff["charged_kwh"], 2),
                "discharged_kwh": round(eff["discharged_kwh"], 2),
                "used_for_calculation": bool(self._tracker.cfg.get("use_measured_efficiency")),
            }
        per = self._period
        if not per:
            return None
        measure = self.entity_description.key[: -len(per) - 1]
        prev = self._tracker.ledger.period_previous(per, measure)
        return {"previous_period": None if prev is None else round(prev, 4)}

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
