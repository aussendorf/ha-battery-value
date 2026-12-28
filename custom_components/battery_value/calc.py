"""Pure calculation core (no Home Assistant dependencies) for the stored-energy value.

Model: moving average ("warehouse stock").
* ``stored``  - energy in the battery (kWh, internal side)
* ``value``   - value of that energy in EUR (including charging losses)
Charging raises stock and value, discharging removes energy at the current average price.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date
from math import sqrt

EPS = 1e-6

MEASURES = ("saving", "worth_out", "cost_out", "charged_grid", "charged_pv", "discharged")
PERIODS = ("day", "month", "year")


def period_key(period: str, d: date) -> str:
    return {"day": d.isoformat(), "month": f"{d:%Y-%m}", "year": f"{d:%Y}"}[period]


def period_start(period: str, d: date) -> date:
    if period == "day":
        return d
    if period == "month":
        return d.replace(day=1)
    return d.replace(month=1, day=1)


@dataclass
class Ledger:
    stored: float = 0.0  # kWh in storage (internal)
    value: float = 0.0  # EUR value of the stored energy
    last_avg: float = 0.0  # last known average price EUR/kWh
    charged_grid: float = 0.0  # kWh (AC side) charged from the grid, cumulative
    charged_pv: float = 0.0  # kWh (AC side) charged from PV, cumulative
    discharged: float = 0.0  # kWh (AC side) discharged, cumulative
    cost_in_grid: float = 0.0  # EUR spent on grid charging, cumulative
    cost_in_pv: float = 0.0  # EUR (opportunity cost) for PV charging, cumulative
    cost_out: float = 0.0  # EUR cost of the discharged energy, cumulative
    worth_out: float = 0.0  # EUR value (avoided grid import), cumulative
    initialized: bool = field(default=False)
    periods: dict = field(default_factory=dict)  # day/month/year: baseline values
    snapshots: list = field(default_factory=list)  # daily snapshots for the measured efficiency

    @property
    def avg_price(self) -> float:
        """Average price of the stored energy in EUR/kWh."""
        if self.stored > EPS:
            return self.value / self.stored
        return self.last_avg

    @property
    def saving(self) -> float:
        return self.worth_out - self.cost_out

    def cumulative(self) -> dict:
        return {
            "saving": self.saving,
            "worth_out": self.worth_out,
            "cost_out": self.cost_out,
            "charged_grid": self.charged_grid,
            "charged_pv": self.charged_pv,
            "discharged": self.discharged,
        }

    def roll(self, today: date, soc_kwh: float | None = None) -> None:
        """Start a new period (day, month, year) when the period changes."""
        cum = self.cumulative()
        self._snapshot(today, soc_kwh)
        for per in PERIODS:
            key = period_key(per, today)
            entry = self.periods.get(per)
            if entry is None:
                self.periods[per] = {
                    "key": key,
                    "start": period_start(per, today).isoformat(),
                    "base": dict(cum),
                    "prev": None,
                }
            elif entry["key"] != key:
                entry["prev"] = {m: cum[m] - entry["base"].get(m, 0.0) for m in MEASURES}
                entry.update(
                    key=key, start=period_start(per, today).isoformat(), base=dict(cum)
                )

    def _snapshot(self, today: date, soc_kwh: float | None) -> None:
        """Keep one snapshot per day (cumulative AC energy in/out and the SOC energy)."""
        iso = today.isoformat()
        snap = {
            "date": iso,
            "in": self.charged_grid + self.charged_pv,
            "out": self.discharged,
            "soc": soc_kwh,
        }
        if self.snapshots and self.snapshots[-1]["date"] == iso:
            if self.snapshots[-1].get("soc") is None and soc_kwh is not None:
                self.snapshots[-1]["soc"] = soc_kwh
            return
        self.snapshots.append(snap)
        del self.snapshots[:-70]

    def measured_efficiency(
        self,
        today: date,
        soc_kwh: float | None,
        window_days: int = 30,
        min_in_kwh: float = 15.0,
    ) -> dict | None:
        """Round-trip efficiency from real data, or None if there is not enough data.

        Energy balance on the internal side (one-way efficiency eta for charge and discharge):
        eta * E_in - E_out / eta = dS  ->  eta = (dS + sqrt(dS^2 + 4 E_in E_out)) / (2 E_in)
        with E_in / E_out the AC energy charged / discharged and dS the change of the stored
        energy (SOC x capacity) in the window.
        """
        if soc_kwh is None:
            return None
        oldest = None
        for snap in self.snapshots:
            age = (today - date.fromisoformat(snap["date"])).days
            if age <= window_days and snap.get("soc") is not None:
                oldest = snap
                break
        if oldest is None:
            return None
        e_in = (self.charged_grid + self.charged_pv) - oldest["in"]
        e_out = self.discharged - oldest["out"]
        if e_in < min_in_kwh or e_out <= 0:
            return None
        d_s = soc_kwh - oldest["soc"]
        eta = (d_s + sqrt(d_s * d_s + 4 * e_in * e_out)) / (2 * e_in)
        return {
            "round_trip": eta * eta,
            "charged_kwh": e_in,
            "discharged_kwh": e_out,
            "days": (today - date.fromisoformat(oldest["date"])).days,
        }

    def period_value(self, per: str, measure: str) -> float:
        entry = self.periods.get(per)
        if entry is None:
            return 0.0
        return self.cumulative()[measure] - entry["base"].get(measure, 0.0)

    def period_previous(self, per: str, measure: str) -> float | None:
        entry = self.periods.get(per)
        if not entry or not entry.get("prev"):
            return None
        return entry["prev"].get(measure)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict | None) -> "Ledger":
        led = cls()
        for key, val in (data or {}).items():
            if hasattr(led, key):
                setattr(led, key, val)
        return led

    # ------------------------------------------------------------------
    def _remember_avg(self) -> None:
        if self.stored > EPS:
            self.last_avg = self.value / self.stored

    def charge(
        self,
        kwh: float,
        grid_kwh: float,
        price: float,
        feed_in: float,
        eta: float,
    ) -> None:
        """kwh = AC energy into the battery, grid_kwh = grid import in the same interval."""
        if kwh <= 0:
            return
        grid = min(kwh, max(0.0, grid_kwh))
        pv = kwh - grid
        cost_grid = grid * price
        cost_pv = pv * feed_in
        self.charged_grid += grid
        self.charged_pv += pv
        self.cost_in_grid += cost_grid
        self.cost_in_pv += cost_pv
        self.stored += kwh * eta
        self.value += cost_grid + cost_pv
        self._remember_avg()

    def discharge(self, kwh: float, price: float, eta: float) -> None:
        """kwh = AC energy out of the battery, price = current import price."""
        if kwh <= 0:
            return
        needed = kwh / eta  # energy taken out on the internal side
        avg = self.avg_price
        take = min(needed, max(self.stored, 0.0))
        self.value -= take * avg
        self.stored -= take
        if self.stored <= EPS:
            self.stored = 0.0
            self.value = 0.0
        self.discharged += kwh
        self.cost_out += needed * avg
        self.worth_out += kwh * price
        self._remember_avg()

    def clamp(self, max_kwh: float) -> None:
        """Limit the stock to the battery capacity; the average price is preserved."""
        if self.stored > max_kwh > 0:
            self.value *= max_kwh / self.stored
            self.stored = max_kwh

    def sync(self, target: float, fallback_price: float, tolerance: float) -> None:
        """Align the stock with a measured value (e.g. SOC x capacity).

        The average price is preserved.
        """
        target = max(0.0, target)
        if abs(target - self.stored) <= tolerance:
            return
        avg = self.avg_price if self.avg_price != 0 or self.stored > EPS else 0.0
        if self.stored <= EPS and self.last_avg == 0:
            avg = fallback_price
        elif self.stored <= EPS:
            avg = self.last_avg
        self.stored = target
        self.value = target * avg
        self._remember_avg()


def efficiency_split(round_trip: float) -> float:
    """One-way efficiency (charge = discharge) from the round-trip efficiency."""
    return sqrt(min(max(round_trip, 0.05), 1.0))
