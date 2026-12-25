"""Reiner Rechenkern (ohne Home-Assistant-Abhängigkeiten) für den Speicherwert.

Modell: gleitender Durchschnitt ("Lagerbestand").
* ``stored``  – Energie im Speicher (kWh, interne Seite)
* ``value``   – Wert dieser Energie in EUR (inkl. Ladeverluste)
Laden erhöht Bestand und Wert, Entladen entnimmt zum aktuellen Durchschnittspreis.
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
    stored: float = 0.0  # kWh im Speicher (intern)
    value: float = 0.0  # EUR Wert des Speicherinhalts
    last_avg: float = 0.0  # letzter bekannter Durchschnittspreis EUR/kWh
    charged_grid: float = 0.0  # kWh (AC-Seite) aus dem Netz geladen, kumuliert
    charged_pv: float = 0.0  # kWh (AC-Seite) aus PV geladen, kumuliert
    discharged: float = 0.0  # kWh (AC-Seite) entladen, kumuliert
    cost_in_grid: float = 0.0  # EUR für Netzladung, kumuliert
    cost_in_pv: float = 0.0  # EUR (Opportunitätskosten) für PV-Ladung, kumuliert
    cost_out: float = 0.0  # EUR Kosten der entladenen Energie, kumuliert
    worth_out: float = 0.0  # EUR Gegenwert (vermiedener Netzbezug), kumuliert
    initialized: bool = field(default=False)
    periods: dict = field(default_factory=dict)  # Tag/Monat/Jahr: Basiswerte

    @property
    def avg_price(self) -> float:
        """Durchschnittspreis der gespeicherten Energie in EUR/kWh."""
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

    def roll(self, today: date) -> None:
        """Zeiträume (Tag, Monat, Jahr) bei Wechsel neu beginnen lassen."""
        cum = self.cumulative()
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
        """kwh = AC-Energie in den Speicher, grid_kwh = Netzbezug im selben Intervall."""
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
        """kwh = AC-Energie aus dem Speicher, price = aktueller Bezugspreis."""
        if kwh <= 0:
            return
        needed = kwh / eta  # intern entnommene Energie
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

    def sync(self, target: float, fallback_price: float, tolerance: float) -> None:
        """Bestand an einen gemessenen Wert (z. B. SOC x Kapazität) angleichen.

        Der Durchschnittspreis bleibt dabei erhalten.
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
    """Einseitiger Wirkungsgrad (Laden = Entladen) aus dem Round-Trip-Wirkungsgrad."""
    return sqrt(min(max(round_trip, 0.05), 1.0))
