from datetime import timedelta

from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

DOMAIN = "battery_value"


async def _setup(hass: HomeAssistant, batt_mode="combined", grid_mode="combined"):
    hass.states.async_set("sensor.price", "0.30", {"unit_of_measurement": "EUR/kWh"})
    hass.states.async_set("sensor.grid", "0", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.batt", "0", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.charge", "0", {"unit_of_measurement": "kWh"})
    hass.states.async_set("sensor.discharge", "0", {"unit_of_measurement": "kWh"})
    r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    assert r["type"] == FlowResultType.FORM and r["step_id"] == "sensors"
    r = await hass.config_entries.flow.async_configure(
        r["flow_id"],
        {"price_entity": "sensor.price", "grid_mode": grid_mode, "batt_mode": batt_mode},
    )
    assert r["step_id"].startswith("grid")
    if grid_mode == "combined":
        r = await hass.config_entries.flow.async_configure(
            r["flow_id"], {"grid_entity": "sensor.grid", "grid_positive_is_import": True}
        )
    else:
        r = await hass.config_entries.flow.async_configure(
            r["flow_id"], {"grid_import_entity": "sensor.grid"}
        )
    assert r["step_id"].startswith("battery")
    if batt_mode == "combined":
        r = await hass.config_entries.flow.async_configure(
            r["flow_id"], {"batt_entity": "sensor.batt", "batt_positive_is_charge": True}
        )
    else:
        r = await hass.config_entries.flow.async_configure(
            r["flow_id"],
            {"batt_charge_entity": "sensor.charge", "batt_discharge_entity": "sensor.discharge"},
        )
    assert r["step_id"] == "settings"
    r = await hass.config_entries.flow.async_configure(
        r["flow_id"], {"feed_in_fixed": 0.117, "efficiency": 100.0}
    )
    assert r["type"] == FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    return hass.config_entries.async_entries(DOMAIN)[0]


async def _advance(hass, seconds):
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=seconds))
    await hass.async_block_till_done()


async def test_combined_power_sensors(hass: HomeAssistant, freezer):
    entry = await _setup(hass)
    tr = entry.runtime_data
    # Grid charging: battery charges 3 kW, grid import 3 kW, over 1 h in ticks
    hass.states.async_set("sensor.batt", "3000", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.grid", "3000", {"unit_of_measurement": "W"})
    now = dt_util.utcnow()
    for i in range(1, 121):  # 120 x 30 s = 1 h
        await tr._tick(now + timedelta(seconds=30 * i))
    await tr._tick(now + timedelta(seconds=30 * 121))
    v = tr.values()
    assert 2.9 < v["charged_grid"] < 3.1
    assert v["charged_pv"] < 0.05
    assert abs(v["avg_price"] - 30.0) < 0.5  # Wirkungsgrad 100 % -> 30 ct
    # PV charging: no grid import
    hass.states.async_set("sensor.grid", "0", {"unit_of_measurement": "W"})
    t0 = now + timedelta(seconds=30 * 122)
    for i in range(0, 61):
        await tr._tick(t0 + timedelta(seconds=30 * i))
    assert tr.values()["charged_pv"] > 1.2  # window lags a few minutes
    # Discharging -3 kW at a price of 0.40
    hass.states.async_set("sensor.price", "0.40", {"unit_of_measurement": "EUR/kWh"})
    hass.states.async_set("sensor.batt", "-3000", {"unit_of_measurement": "W"})
    t1 = t0 + timedelta(seconds=30 * 70)
    for i in range(0, 61):
        await tr._tick(t1 + timedelta(seconds=30 * i))
    v = tr.values()
    assert v["discharged"] > 1.4
    assert v["saving"] > 0
    st = hass.states.get("sensor.battery_value_average_price_of_stored_energy")
    assert st is not None, [s.entity_id for s in hass.states.async_all("sensor")]


async def test_separate_energy_counters(hass: HomeAssistant):
    entry = await _setup(hass, batt_mode="separate", grid_mode="separate")
    tr = entry.runtime_data
    now = dt_util.utcnow()
    hass.states.async_set("sensor.grid", "0", {"unit_of_measurement": "kWh"})
    await tr._tick(now)
    hass.states.async_set("sensor.grid", "1.0", {"unit_of_measurement": "kWh"})  # counter
    hass.states.async_set("sensor.charge", "1.0", {"unit_of_measurement": "kWh"})
    await tr._tick(now + timedelta(seconds=30))
    hass.states.async_set("sensor.discharge", "0.5", {"unit_of_measurement": "kWh"})
    await tr._tick(now + timedelta(seconds=60))
    v = tr.values()
    assert abs(v["charged_grid"] - 1.0) < 1e-6
    assert abs(v["discharged"] - 0.5) < 1e-6


async def test_options_flow_and_reload(hass: HomeAssistant):
    entry = await _setup(hass)
    r = await hass.config_entries.options.async_init(entry.entry_id)
    assert r["step_id"] == "sensors"
    r = await hass.config_entries.options.async_configure(
        r["flow_id"], {"price_entity": "sensor.price", "grid_mode": "combined", "batt_mode": "combined"}
    )
    r = await hass.config_entries.options.async_configure(
        r["flow_id"], {"grid_entity": "sensor.grid", "grid_positive_is_import": False}
    )
    r = await hass.config_entries.options.async_configure(
        r["flow_id"], {"batt_entity": "sensor.batt", "batt_positive_is_charge": True}
    )
    r = await hass.config_entries.options.async_configure(
        r["flow_id"], {"feed_in_fixed": 0.1, "efficiency": 92.0}
    )
    assert r["type"] == FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.options["grid_positive_is_import"] is False


async def test_period_sensors_exist_and_count(hass: HomeAssistant):
    entry = await _setup(hass, batt_mode="separate", grid_mode="separate")
    tr = entry.runtime_data
    now = dt_util.utcnow()
    hass.states.async_set("sensor.grid", "0", {"unit_of_measurement": "kWh"})
    await tr._tick(now)
    hass.states.async_set("sensor.grid", "1.0", {"unit_of_measurement": "kWh"})
    hass.states.async_set("sensor.charge", "1.0", {"unit_of_measurement": "kWh"})
    await tr._tick(now + timedelta(seconds=30))
    hass.states.async_set("sensor.price", "0.40", {"unit_of_measurement": "EUR/kWh"})
    hass.states.async_set("sensor.discharge", "1.0", {"unit_of_measurement": "kWh"})
    await tr._tick(now + timedelta(seconds=60))
    await hass.async_block_till_done()
    v = tr.values()
    assert v["discharged_day"] == v["discharged_month"] == v["discharged_year"] == 1.0
    assert v["saving_day"] > 0.09
    st = hass.states.get("sensor.battery_value_savings_today")
    assert st is not None and float(st.state) > 0.09
    assert st.attributes["last_reset"]
    assert hass.states.get("sensor.battery_value_value_of_discharged_energy_this_year") is not None


async def test_sensor_timing_noise_is_not_pv_charging(hass: HomeAssistant):
    """Grid sensor that lags / reads slightly lower must not create PV charging."""
    entry = await _setup(hass)
    tr = entry.runtime_data
    now = dt_util.utcnow()
    hass.states.async_set("sensor.batt", "3000", {"unit_of_measurement": "W"})
    for i in range(1, 121):
        # grid sensor is stale (0 W) in every 16th tick, otherwise 3100 W
        grid = "0" if i % 16 == 0 else "3100"
        hass.states.async_set("sensor.grid", grid, {"unit_of_measurement": "W"})
        await tr._tick(now + timedelta(seconds=30 * i))
    v = tr.values()
    assert v["charged_grid"] > 2.5
    assert v["charged_pv"] < 0.02, v


async def test_real_pv_charging_still_detected(hass: HomeAssistant):
    entry = await _setup(hass)
    tr = entry.runtime_data
    now = dt_util.utcnow()
    hass.states.async_set("sensor.batt", "3000", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.grid", "-200", {"unit_of_measurement": "W"})
    for i in range(1, 121):
        await tr._tick(now + timedelta(seconds=30 * i))
    v = tr.values()
    assert v["charged_pv"] > 2.5 and v["charged_grid"] < 0.1, v


async def test_stored_energy_never_exceeds_capacity(hass: HomeAssistant):
    entry = await _setup(hass)
    entry.runtime_data.cfg["capacity_kwh"] = 5.12  # no SOC sensor, capacity only
    tr = entry.runtime_data
    hass.states.async_set("sensor.batt", "3000", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.grid", "3100", {"unit_of_measurement": "W"})
    now = dt_util.utcnow()
    for i in range(1, 241):  # 2 h at 3 kW = 6 kWh > capacity
        await tr._tick(now + timedelta(seconds=30 * i))
    assert tr.values()["stored"] <= 5.12 + 1e-9


async def test_pv_sensor_caps_pv_charging(hass: HomeAssistant):
    """With a PV sensor reading 0 W (night) there can be no PV charging, even if the grid sensor is wrong."""
    hass.states.async_set("sensor.pv", "0", {"unit_of_measurement": "W"})
    entry = await _setup(hass)
    # add the PV sensor to the running tracker (config path is tested via the options flow below)
    from custom_components.battery_value.tracker import FlowReader

    tr = entry.runtime_data
    tr.pv = FlowReader("sensor.pv")
    hass.states.async_set("sensor.batt", "3000", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.grid", "0", {"unit_of_measurement": "W"})  # broken/stale grid sensor
    now = dt_util.utcnow()
    for i in range(1, 121):
        await tr._tick(now + timedelta(seconds=30 * i))
    v = tr.values()
    assert v["charged_pv"] < 0.01 and v["charged_grid"] > 2.5, v
    # daytime: PV produces 3 kW, no grid import -> PV charging
    hass.states.async_set("sensor.pv", "3000", {"unit_of_measurement": "W"})
    t0 = now + timedelta(seconds=30 * 121)
    for i in range(0, 121):
        await tr._tick(t0 + timedelta(seconds=30 * i))
    assert tr.values()["charged_pv"] > 2.0


async def test_pv_sensor_in_flow_and_measured_efficiency(hass: HomeAssistant):
    from datetime import date

    entry = await _setup(hass)
    r = await hass.config_entries.options.async_init(entry.entry_id)
    r = await hass.config_entries.options.async_configure(
        r["flow_id"], {"price_entity": "sensor.price", "grid_mode": "combined", "batt_mode": "combined"}
    )
    r = await hass.config_entries.options.async_configure(
        r["flow_id"], {"grid_entity": "sensor.grid", "grid_positive_is_import": True}
    )
    r = await hass.config_entries.options.async_configure(
        r["flow_id"], {"batt_entity": "sensor.batt", "batt_positive_is_charge": True}
    )
    hass.states.async_set("sensor.pv", "0", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.soc", "50", {"unit_of_measurement": "%"})
    r = await hass.config_entries.options.async_configure(
        r["flow_id"],
        {
            "feed_in_fixed": 0.117,
            "efficiency": 92.0,
            "capacity_kwh": 5.12,
            "soc_entity": "sensor.soc",
            "pv_entity": "sensor.pv",
            "use_measured_efficiency": True,
        },
    )
    assert r["type"] == FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    tr = entry.runtime_data  # reloaded entry
    assert tr.pv is not None and tr.cfg["use_measured_efficiency"] is True
    # fake a month of data: 100 kWh in, 82 kWh out, SOC unchanged -> round trip 82 %
    led = tr.ledger
    today = dt_util.as_local(dt_util.utcnow()).date()
    led.snapshots = [{"date": (today - timedelta(days=20)).isoformat(), "in": 0.0, "out": 0.0, "soc": 2.56}]
    led.charged_grid, led.discharged = 100.0, 82.0
    await tr._tick(dt_util.utcnow())
    assert abs(tr.values()["measured_efficiency"] - 82.0) < 0.5
    assert abs(tr.eta - 0.82**0.5) < 0.01  # measured value is used for the calculation
