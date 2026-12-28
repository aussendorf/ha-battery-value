# Battery Value – what is the energy in your home battery worth?

🇩🇪 [Deutsche Version](README.de.md)

A Home Assistant integration (HACS custom integration, set up entirely through the UI) that keeps the books
for a home battery like a warehouse with a moving average price:

* **Charging from the grid** raises the stored value by *kWh × current electricity price*.
* **Charging from PV** is valued at the **feed-in tariff** (the revenue you gave up by not exporting).
* **Discharging** takes energy out at the current average price (= cost) and values it at the
  **current import price** (= value, i.e. avoided grid import). The difference is the **savings**.
* Losses are included via the efficiency setting; they raise the price per stored kWh.

## Installation

1. HACS → ⋮ → Custom repositories → `https://github.com/aussendorf/ha-battery-value`, category *Integration*.
   Then search for "Battery Value" in HACS and download it
   (or copy the folder `custom_components/battery_value` to `<config>/custom_components/` manually).
2. Restart Home Assistant.
3. Settings → Devices & services → Add integration → **Battery Value**.

## Setup

| Step | What to enter |
|---|---|
| Electricity price | Sensor with the current import price (EUR/kWh or ct/kWh, e.g. Tibber, Tibber Prices, aWATTar) |
| Grid | **one combined sensor** with sign (W/kW) and whether positive means import, **or** a grid import sensor (power W/kW or energy counter kWh) |
| Battery | **one combined power sensor** with sign (positive = charging or the reverse), **or** separate charge / discharge sensors (power W/kW or energy counters kWh) |
| Feed-in tariff | fixed value in EUR/kWh, optionally a sensor (overrides the fixed value) |
| Efficiency | round trip (charge + discharge), default 92 % |
| PV generation | optional PV power (W/kW) or generation counter (kWh). Charging from PV can then never exceed what the PV system produced in the same period (no PV charging at night, even if the grid sensor is noisy) |
| Capacity + SOC sensor | optional; keeps the calculated stored energy in sync with the SOC, the average price is preserved |
| Use measured efficiency | optional; replaces the efficiency setting with the efficiency measured from your own data (see below) |
| Initial price | optional; price of the energy already in the battery at start (otherwise the current price) |

Everything can be changed later with *Configure*.

## Sensors

| Sensor | Meaning |
|---|---|
| Average price of stored energy | ct/kWh of the energy currently stored |
| Stored energy (calculated) | kWh, internal side |
| Value of stored energy | EUR |
| Value of discharged energy | EUR, cumulative |
| Cost of discharged energy | EUR, cumulative |
| Savings from battery | EUR, cumulative (value − cost) |
| Charged from grid / from PV / Discharged | kWh, cumulative |
| Average grid charging price / Average discharge value | ct/kWh, cumulative |
| Measured efficiency (round trip) | % over the last 30 days, needs capacity + SOC sensor |
| … (today / this month / this year) | period values, see below |

### Daily, monthly and yearly values

For **savings, value, cost, grid charging, PV charging and discharging** there are additional sensors for
*today*, *this month* and *this year* (e.g. "Savings (today)"). They count from the start of the period
(local time) and start at 0 afterwards. The value of the previous period is available in the attribute
`previous_period`. The per-period sensors for grid and PV charging are disabled by default
(enable them in the entity settings).

All cumulative sensors have a `state_class` and `last_reset`, so they go into the long-term statistics.
The recorder only purges the individual states after about 10 days, the statistics are kept. Use the
statistics graph card to show any period:

```yaml
type: statistics-graph
entities:
  - sensor.battery_value_savings_from_battery
stat_types: [change]
period: month
chart_type: bar
days_to_show: 365
```

### What do "value" and "cost" of discharged energy mean?

* **Value of discharged energy**: discharged kWh × current import price, i.e. the grid import you avoided.
* **Cost of discharged energy**: discharged kWh × average price of the stored energy, i.e. what that energy cost when it was charged (including losses).
* **Savings** = value − cost. It can be negative in individual phases if the battery discharges at a lower price than the energy cost.

Example: 1 kWh is charged for 15 ct (≈ 0.96 kWh arrive in storage) and 0.92 kWh are discharged in the evening at
32 ct → value ≈ €0.29, cost €0.15, savings ≈ €0.14.

### Measured efficiency

With **capacity and SOC sensor** configured, the integration computes the real round-trip efficiency of your battery
from the energy balance of the last 30 days: charged energy (AC), discharged energy (AC) and the change of the stored
energy (SOC × capacity) between the start and the end of the window. The sensor *Measured efficiency (round trip)*
appears as soon as at least 15 kWh were charged in the window (attributes show the window and the energy). If
*Use measured efficiency* is enabled, this value replaces the configured efficiency in all calculations; it is limited
to 60 – 100 % and the configured value is used until enough data exists.

The measured value includes everything between the two sensors: conversion losses, standby consumption of the
inverter, and the inaccuracy of the sensors and of the SOC. It is therefore usually a few percent below the
manufacturer's figure, which is exactly what matters for your savings.

## Accuracy and limitations

* The grid and PV share of charging is derived from the grid import in the same interval:
  grid share = min(charge energy, grid import). House consumption from the grid does not count as long as the
  battery does not charge less than what is imported. With simultaneous house load and partial PV charging this is an approximation.
* Because grid and battery sensors rarely update at the same instant, the split is judged over a rolling 5-minute window, and a grid import of at least 90 % of the charge energy counts as grid charging. Switching between grid and PV charging therefore shows up with a delay of a few minutes.
* Combined sensors must be **power sensors** (energy counters have no sign). For counters choose separate sensors.
* The calculation runs every 30 s. Gaps longer than 10 min in power sensors are not integrated.
* With negative prices the stored value goes down (you are paid for charging).
* The value uses the import price at the time of discharge; grid fees and taxes must be part of the price sensor if they should count.

## Development

Tests: `pip install pytest-homeassistant-custom-component && pytest`.
New releases: raise `version` in `custom_components/battery_value/manifest.json` and push to `main`;
a GitHub Action creates the tag and release.

## License

MIT, see [LICENSE](LICENSE).
