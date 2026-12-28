"""Reads the sensors, maintains the ledger and notifies the entities."""
from __future__ import annotations

import logging
from collections import deque
from datetime import datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .calc import EPS, MEASURES, PERIODS, Ledger, efficiency_split, period_start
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
    EFF_MIN_THROUGHPUT_KWH,
    EFF_WINDOW_DAYS,
    GRID_SHARE_TOLERANCE,
    GRID_SHARE_WINDOW_TICKS,
    MAX_GAP_SECONDS,
    MODE_COMBINED,
    TICK_SECONDS,
)

_LOGGER = logging.getLogger(__name__)

POWER_KW = {"W": 0.001, "kW": 1.0, "MW": 1000.0}
ENERGY_KWH = {"Wh": 0.001, "kWh": 1.0, "MWh": 1000.0}


def signal(entry_id: str) -> str:
    return f"{DOMAIN}_update_{entry_id}"


def _state_float(hass: HomeAssistant, entity_id: str | None) -> tuple[float, str | None] | None:
    if not entity_id:
        return None
    st = hass.states.get(entity_id)
    if st is None or st.state in ("unknown", "unavailable", ""):
        return None
    try:
        return float(st.state), st.attributes.get("unit_of_measurement")
    except ValueError:
        return None


def _price_eur(hass: HomeAssistant, entity_id: str | None) -> float | None:
    """Price sensor in EUR/kWh; cent units are converted."""
    res = _state_float(hass, entity_id)
    if res is None:
        return None
    val, unit = res
    if unit and ("ct" in unit.lower() or "cent" in unit.lower()):
        return val / 100
    return val


class FlowReader:
    """Converts a power or energy sensor into kWh per interval.

    Returns (positive, negative), both as non-negative kWh. ``sign`` flips
    the sign of a combined sensor.
    """

    def __init__(self, entity_id: str, sign: float = 1.0) -> None:
        self.entity_id = entity_id
        self.sign = sign
        self._prev_t: datetime | None = None
        self._prev_p: float | None = None  # kW (signiert)
        self._prev_e: float | None = None  # kWh counter reading

    def read(self, hass: HomeAssistant, now: datetime) -> tuple[float, float] | None:
        res = _state_float(hass, self.entity_id)
        if res is None:
            return None
        val, unit = res
        if unit in POWER_KW:
            p = val * POWER_KW[unit] * self.sign
            out: tuple[float, float] | None = (0.0, 0.0)
            if self._prev_t is not None and self._prev_p is not None:
                dt = (now - self._prev_t).total_seconds()
                if 0 < dt <= MAX_GAP_SECONDS:
                    h = dt / 3600
                    pos = (max(self._prev_p, 0) + max(p, 0)) / 2 * h
                    neg = (max(-self._prev_p, 0) + max(-p, 0)) / 2 * h
                    out = (pos, neg)
            self._prev_t, self._prev_p = now, p
            return out
        if unit in ENERGY_KWH:
            e = val * ENERGY_KWH[unit]
            out = (0.0, 0.0)
            if self._prev_e is not None and e >= self._prev_e:
                out = (e - self._prev_e, 0.0)
            self._prev_e = e
            return out
        _LOGGER.warning(
            "%s: unit %s is not supported (W, kW, MW, Wh, kWh, MWh)",
            self.entity_id,
            unit,
        )
        return None


class Tracker:
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.cfg: dict[str, Any] = {**entry.data, **entry.options}
        self.ledger = Ledger()
        self._store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}")
        self._unsub = None
        self.price: float | None = None  # last known import price EUR/kWh
        self.feed_in: float = float(self.cfg.get(CONF_FEED_IN_FIXED, DEFAULT_FEED_IN))
        # Rolling window of (charge kWh, grid kWh) per tick. Grid and battery sensors rarely
        # update at the same instant, so the grid share is judged over a few minutes.
        self._window: deque[tuple[float, float, float | None]] = deque(maxlen=GRID_SHARE_WINDOW_TICKS)
        self.eta = efficiency_split(float(self.cfg.get(CONF_EFFICIENCY, DEFAULT_EFFICIENCY)) / 100)

        self._eff: dict | None = None  # latest measured efficiency
        c = self.cfg
        self.pv = FlowReader(c[CONF_PV_ENTITY]) if c.get(CONF_PV_ENTITY) else None
        if c.get(CONF_GRID_MODE) == MODE_COMBINED:
            sign = 1.0 if c.get(CONF_GRID_POSITIVE_IS_IMPORT, True) else -1.0
            self.grid = FlowReader(c[CONF_GRID_ENTITY], sign)
        else:
            self.grid = FlowReader(c[CONF_GRID_IMPORT_ENTITY])
        if c.get(CONF_BATT_MODE) == MODE_COMBINED:
            sign = 1.0 if c.get(CONF_BATT_POSITIVE_IS_CHARGE, True) else -1.0
            self.batt = FlowReader(c[CONF_BATT_ENTITY], sign)
            self.batt_charge = self.batt_discharge = None
        else:
            self.batt = None
            self.batt_charge = FlowReader(c[CONF_BATT_CHARGE_ENTITY])
            self.batt_discharge = FlowReader(c[CONF_BATT_DISCHARGE_ENTITY])

    # ---------------------------------------------------------------- Lifecycle
    async def async_load(self) -> None:
        data = await self._store.async_load()
        self.ledger = Ledger.from_dict(data)

    def start(self) -> None:
        self._unsub = async_track_time_interval(
            self.hass, self._tick, timedelta(seconds=TICK_SECONDS)
        )

    async def async_stop(self) -> None:
        if self._unsub:
            self._unsub()
            self._unsub = None
        await self._store.async_save(self.ledger.to_dict())

    # ---------------------------------------------------------------- Tick
    def _refresh_prices(self) -> None:
        price = _price_eur(self.hass, self.cfg.get(CONF_PRICE_ENTITY))
        if price is not None:
            self.price = price
        fi = _price_eur(self.hass, self.cfg.get(CONF_FEED_IN_ENTITY))
        self.feed_in = fi if fi is not None else float(
            self.cfg.get(CONF_FEED_IN_FIXED, DEFAULT_FEED_IN)
        )

    async def _tick(self, now: datetime | None = None) -> None:
        now = now or dt_util.utcnow()
        self._refresh_prices()
        today = dt_util.as_local(now).date()
        soc_kwh = self._soc_kwh()
        self.ledger.roll(today, soc_kwh)
        self._eff = self.ledger.measured_efficiency(
            today, soc_kwh, EFF_WINDOW_DAYS, EFF_MIN_THROUGHPUT_KWH
        )
        if self._eff and self.cfg.get(CONF_USE_MEASURED_EFF):
            self.eta = efficiency_split(min(max(self._eff["round_trip"], 0.6), 1.0))

        grid = self.grid.read(self.hass, now)
        pv = self.pv.read(self.hass, now) if self.pv else None
        if self.batt is not None:
            b = self.batt.read(self.hass, now)
            charge, discharge = (b if b else (None, None))
        else:
            c = self.batt_charge.read(self.hass, now)
            d = self.batt_discharge.read(self.hass, now)
            charge = c[0] if c else None
            discharge = d[0] if d else None

        if self.price is None:
            return  # without a price nothing can be valued
        led = self.ledger
        if not led.initialized:
            ini = self.cfg.get(CONF_INITIAL_PRICE)
            led.last_avg = (float(ini) / 100) if ini not in (None, "") else self.price
            led.initialized = True

        grid_kwh = grid[0] if grid else 0.0
        self._window.append((charge or 0.0, grid_kwh, pv[0] if pv else None))
        if charge and charge > EPS:
            led.charge(charge, charge * self._grid_share(), self.price, self.feed_in, self.eta)
        if discharge and discharge > EPS:
            led.discharge(discharge, self.price, self.eta)

        self._sync_with_soc()
        self._store.async_delay_save(lambda: self.ledger.to_dict(), 30)
        async_dispatcher_send(self.hass, signal(self.entry.entry_id))

    def _grid_share(self) -> float:
        """Share of the charge energy that came from the grid (0..1).

        Judged over a rolling window; a grid import of at least GRID_SHARE_TOLERANCE of the
        charge energy counts as full grid charging (measurement tolerance of the two sensors).
        """
        charged = sum(c for c, _, _ in self._window)
        if charged <= EPS:
            return 1.0
        ratio = sum(g for _, g, _ in self._window) / charged
        share = 1.0 if ratio >= GRID_SHARE_TOLERANCE else ratio
        # With a PV sensor: charging from PV can never exceed what the PV system produced.
        if self.pv and all(p is not None for _, _, p in self._window):
            pv_cap = min(1.0, sum(p for _, _, p in self._window) / charged)
            share = max(share, 1.0 - pv_cap)
        return share

    def _soc_kwh(self) -> float | None:
        cap = self.cfg.get(CONF_CAPACITY)
        soc = _state_float(self.hass, self.cfg.get(CONF_SOC_ENTITY))
        if not cap or soc is None:
            return None
        return min(max(soc[0], 0.0), 100.0) / 100 * float(cap)

    def _sync_with_soc(self) -> None:
        cap = self.cfg.get(CONF_CAPACITY)
        if not cap:
            return
        cap = float(cap)
        soc = _state_float(self.hass, self.cfg.get(CONF_SOC_ENTITY))
        if soc is not None:
            target = min(max(soc[0], 0.0), 100.0) / 100 * cap
            # tolerance: 1 % of the capacity (= resolution of an SOC sensor)
            self.ledger.sync(target, self.ledger.last_avg or (self.price or 0.0), 0.01 * cap)
        # the battery can never hold more than its capacity
        self.ledger.clamp(cap)

    # ---------------------------------------------------------------- Values
    def period_start(self, per: str):
        entry = self.ledger.periods.get(per)
        if entry:
            from datetime import date as _date

            return dt_util.start_of_local_day(_date.fromisoformat(entry["start"]))
        return dt_util.start_of_local_day(period_start(per, dt_util.now().date()))

    def values(self) -> dict[str, float]:
        led = self.ledger
        out = self._base_values()
        digits = {"saving": 4, "worth_out": 4, "cost_out": 4}
        for per in PERIODS:
            for m in MEASURES:
                out[f"{m}_{per}"] = round(led.period_value(per, m), digits.get(m, 3))
        return out

    def _base_values(self) -> dict[str, float]:
        led = self.ledger
        return {
            "avg_price": round(led.avg_price * 100, 2),
            "stored": round(led.stored, 3),
            "value": round(led.value, 4),
            "cost_out": round(led.cost_out, 4),
            "worth_out": round(led.worth_out, 4),
            "saving": round(led.saving, 4),
            "charged_grid": round(led.charged_grid, 3),
            "charged_pv": round(led.charged_pv, 3),
            "discharged": round(led.discharged, 3),
            "avg_in_grid": round(
                (led.cost_in_grid / led.charged_grid * 100) if led.charged_grid > EPS else 0.0, 2
            ),
            "measured_efficiency": (
                round(self._eff["round_trip"] * 100, 1) if self._eff else None
            ),
            "avg_out": round(
                (led.worth_out / led.discharged * 100) if led.discharged > EPS else 0.0, 2
            ),
        }
