import importlib.util
import pathlib
import sys

p = pathlib.Path(__file__).parent.parent / "custom_components" / "battery_value" / "calc.py"
spec = importlib.util.spec_from_file_location("calc", p)
calc = importlib.util.module_from_spec(spec)
sys.modules["calc"] = calc  # dataclass needs the module in sys.modules
spec.loader.exec_module(calc)
Ledger, eff = calc.Ledger, calc.efficiency_split


def near(a, b, tol=1e-9):
    assert abs(a - b) < tol, (a, b)


def test_grid_charge_then_discharge():
    e = eff(0.92)
    led = Ledger()
    led.charge(1.0, 1.0, 0.15, 0.117, e)
    near(led.stored, e)
    near(led.value, 0.15)
    near(led.avg_price, 0.15 / e)
    led.discharge(0.92, 0.32, e)  # whole charge out again
    near(led.stored, 0.0, 1e-9)
    near(led.cost_out, 0.15)
    near(led.worth_out, 0.92 * 0.32)
    near(led.saving, 0.92 * 0.32 - 0.15)


def test_mixed_pv_and_grid_share():
    led = Ledger()
    led.charge(2.0, 0.5, 0.30, 0.117, 1.0)  # 0.5 kWh grid, 1.5 kWh PV
    near(led.charged_grid, 0.5)
    near(led.charged_pv, 1.5)
    near(led.value, 0.5 * 0.30 + 1.5 * 0.117)


def test_grid_share_capped_by_charge():
    led = Ledger()
    led.charge(1.0, 5.0, 0.20, 0.10, 1.0)  # house load on the grid does not count
    near(led.charged_grid, 1.0)
    near(led.charged_pv, 0.0)


def test_negative_price_reduces_value():
    led = Ledger()
    led.charge(1.0, 1.0, 0.20, 0.10, 1.0)
    led.charge(1.0, 1.0, -0.05, 0.10, 1.0)
    near(led.avg_price, (0.20 - 0.05) / 2)


def test_discharge_on_empty_uses_last_avg():
    led = Ledger()
    led.charge(1.0, 1.0, 0.20, 0.10, 1.0)
    led.discharge(1.0, 0.30, 1.0)
    led.discharge(0.5, 0.30, 1.0)  # model is empty, but the measurement says energy still flowed
    near(led.cost_out, 0.20 + 0.5 * 0.20)
    near(led.stored, 0.0)


def test_sync_keeps_average():
    led = Ledger()
    led.charge(2.0, 2.0, 0.20, 0.10, 1.0)
    led.sync(4.0, 0.25, 0.1)
    near(led.stored, 4.0)
    near(led.avg_price, 0.20)  # average price is preserved


def test_sync_from_zero_uses_fallback():
    led = Ledger()
    led.sync(3.0, 0.25, 0.1)
    near(led.value, 0.75)
    near(led.avg_price, 0.25)


def test_roundtrip():
    led = Ledger.from_dict(Ledger(stored=1, value=0.2, last_avg=0.2).to_dict())
    near(led.value, 0.2)


def test_period_roll():
    from datetime import date

    led = Ledger()
    led.roll(date(2026, 12, 30))  # start: everything at 0
    led.charge(1.0, 1.0, 0.10, 0.1, 1.0)
    led.discharge(1.0, 0.30, 1.0)  # savings 0.20
    near(led.period_value("day", "saving"), 0.20)
    near(led.period_value("year", "discharged"), 1.0)
    led.roll(date(2026, 12, 31))  # new day, same month/year
    near(led.period_value("day", "saving"), 0.0)
    near(led.period_previous("day", "saving"), 0.20)
    near(led.period_value("month", "saving"), 0.20)
    led.charge(1.0, 1.0, 0.10, 0.1, 1.0)
    led.discharge(1.0, 0.40, 1.0)  # savings 0.30
    led.roll(date(2027, 1, 1))  # new day, month, year
    near(led.period_value("month", "saving"), 0.0)
    near(led.period_previous("month", "saving"), 0.50)
    near(led.period_previous("year", "saving"), 0.50)
    near(led.period_previous("day", "saving"), 0.30)
    led2 = Ledger.from_dict(led.to_dict())  # restart-safe
    near(led2.period_previous("month", "saving"), 0.50)


def test_clamp_keeps_average_price():
    led = Ledger()
    led.charge(5.2, 5.2, 0.20, 0.10, 1.0)
    led.clamp(5.12)
    near(led.stored, 5.12)
    near(led.avg_price, 0.20)
    led.clamp(10.0)  # no effect below capacity
    near(led.stored, 5.12)


def test_measured_efficiency_balanced():
    from datetime import date

    led = Ledger()
    led.roll(date(2026, 1, 1), 2.0)  # first snapshot: SOC 2 kWh
    led.charged_grid, led.discharged = 100.0, 82.0  # 82 % round trip, SOC unchanged
    est = led.measured_efficiency(date(2026, 1, 20), 2.0)
    near(est["round_trip"], 0.82, 1e-9)
    near(est["days"], 19)


def test_measured_efficiency_accounts_for_soc_change():
    from datetime import date

    led = Ledger()
    led.roll(date(2026, 1, 1), 0.5)
    # 100 kWh in, 80 kWh out, battery now holds 4 kWh more than at the start:
    # eta*100 - 80/eta = 4  ->  eta ~ 0.9318 (round trip ~ 0.868)
    led.charged_grid, led.discharged = 100.0, 80.0
    est = led.measured_efficiency(date(2026, 1, 10), 4.5)
    eta = est["round_trip"] ** 0.5
    near(eta * 100 - 80 / eta, 4.0, 1e-9)


def test_measured_efficiency_needs_data():
    from datetime import date

    led = Ledger()
    led.roll(date(2026, 1, 1), 1.0)
    led.charged_grid, led.discharged = 5.0, 4.0  # too little throughput
    assert led.measured_efficiency(date(2026, 1, 5), 1.0) is None
    assert led.measured_efficiency(date(2026, 1, 5), None) is None  # SOC unknown
