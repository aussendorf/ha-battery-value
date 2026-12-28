# Battery Value – Wert der gespeicherten Batterieenergie

🇬🇧 [English version](README.md)

Home-Assistant-Integration (HACS-Custom-Integration, Einrichtung komplett per Dialog).
Sie führt für einen Heimspeicher Buch wie ein Lager mit gleitendem Durchschnittspreis:

* **Laden aus dem Netz** erhöht den Speicherwert um *kWh × aktueller Strompreis*.
* **Laden aus PV** wird mit der **Einspeisevergütung** bewertet (entgangener Erlös).
* **Entladen** entnimmt Energie zum aktuellen Durchschnittspreis (= Kosten) und bewertet sie
  mit dem **aktuellen Bezugspreis** (= Gegenwert, vermiedener Netzbezug). Die Differenz ist die **Ersparnis**.
* Verluste werden über den Wirkungsgrad eingerechnet; sie erhöhen den Preis je gespeicherter kWh.

## Installation

1. HACS → ⋮ → Benutzerdefinierte Repositories → `https://github.com/aussendorf/ha-battery-value`, Kategorie *Integration*.
   Danach „Battery Value“ in HACS suchen und herunterladen
   (oder den Ordner `custom_components/battery_value` manuell nach `<config>/custom_components/` kopieren).
2. Home Assistant neu starten.
3. Einstellungen → Geräte & Dienste → Integration hinzufügen → **Battery Value**.

## Einrichtung

| Schritt | Angabe |
|---|---|
| Strompreis | Sensor mit dem aktuellen Bezugspreis (EUR/kWh oder ct/kWh, z. B. Tibber, Tibber-Prices, Awattar) |
| Netz | **ein kombinierter Sensor** mit Vorzeichen (W/kW) und Angabe, ob positiv = Bezug ist, **oder** ein Netzbezug-Sensor (Leistung W/kW oder Zähler kWh) |
| Batterie | **ein kombinierter Leistungssensor** mit Vorzeichen (positiv = Laden oder umgekehrt), **oder** getrennte Lade-/Entlade-Sensoren (Leistung W/kW oder Zähler kWh) |
| Einspeisevergütung | fester Wert in EUR/kWh, optional ein Sensor (überschreibt den festen Wert) |
| Wirkungsgrad | Round-Trip (Laden + Entladen), Standard 92 % |
| PV-Erzeugung | optional: PV-Leistung (W/kW) oder Erzeugungszähler (kWh). Die PV-Ladung kann dann nie größer sein als die PV-Erzeugung im selben Zeitraum (nachts keine PV-Ladung, auch bei ungenauem Netz-Sensor) |
| Kapazität + SOC-Sensor | optional; gleicht den berechneten Speicherinhalt laufend an den SOC an, der Durchschnittspreis bleibt erhalten |
| Gemessenen Wirkungsgrad verwenden | optional; ersetzt die Wirkungsgrad-Einstellung durch den aus den eigenen Daten gemessenen Wert (siehe unten) |
| Startpreis | optional; Preis des anfangs vorhandenen Speicherinhalts (sonst aktueller Preis) |

Alle Angaben lassen sich später über *Konfigurieren* ändern.

## Sensoren

| Sensor | Bedeutung |
|---|---|
| Durchschnittspreis Speicherinhalt | ct/kWh der aktuell gespeicherten Energie |
| Gespeicherte Energie (berechnet) | kWh intern |
| Wert Speicherinhalt | EUR |
| Gegenwert Entladung | EUR, kumuliert |
| Kosten Entladung | EUR, kumuliert |
| Ersparnis durch Batterie | EUR, kumuliert (Gegenwert − Kosten) |
| Geladen aus Netz / aus PV / Entladen | kWh, kumuliert |
| Durchschnittlicher Netzladepreis / Entladewert | ct/kWh, kumuliert |
| Gemessener Wirkungsgrad (Round-Trip) | % über die letzten 30 Tage, braucht Kapazität + SOC-Sensor |
| … (heute / Monat / Jahr) | Zeitraumwerte, siehe unten |

### Tages-, Monats- und Jahreswerte

Für **Ersparnis, Gegenwert, Kosten, Netzladung, PV-Ladung und Entladung** gibt es zusätzlich Sensoren für
*heute*, *Monat* und *Jahr* (z. B. „Ersparnis (heute)“). Sie zählen vom Beginn des Zeitraums (lokale Zeit) und
beginnen danach bei 0. Der Wert des Vorzeitraums steht im Attribut `previous_period`. Die Sensoren für
Netz- und PV-Ladung je Zeitraum sind standardmäßig deaktiviert (in den Entitätseinstellungen aktivierbar).

Alle Summen-Sensoren haben `state_class` und `last_reset`, werden also dauerhaft in die Langzeitstatistik
übernommen. Der Recorder löscht nach ca. 10 Tagen nur die Einzelwerte, die Statistik bleibt. Mit der
Statistik-Karte lassen sich beliebige Zeiträume darstellen:

```yaml
type: statistics-graph
entities:
  - sensor.battery_value_ersparnis_durch_batterie
stat_types: [change]
period: month
chart_type: bar
days_to_show: 365
```

### Was bedeuten Gegenwert und Kosten?

* **Gegenwert Entladung**: entladene kWh × aktueller Bezugspreis, also der vermiedene Netzbezug.
* **Kosten Entladung**: entladene kWh × Durchschnittspreis des Speicherinhalts, also das, was diese Energie beim Laden gekostet hat (inkl. Verluste).
* **Ersparnis** = Gegenwert − Kosten. Sie kann in einzelnen Phasen negativ sein, wenn bei niedrigerem Preis entladen wird, als die Energie gekostet hat.

Beispiel: 1 kWh wird für 15 ct geladen (≈ 0,96 kWh kommen im Speicher an) und abends bei 32 ct mit 0,92 kWh entladen →
Gegenwert ≈ 0,29 €, Kosten 0,15 €, Ersparnis ≈ 0,14 €.

### Gemessener Wirkungsgrad

Sind **Kapazität und SOC-Sensor** eingetragen, berechnet die Integration den tatsächlichen Round-Trip-Wirkungsgrad
deiner Batterie aus der Energiebilanz der letzten 30 Tage: geladene Energie (AC), entladene Energie (AC) und die
Änderung der gespeicherten Energie (SOC × Kapazität) zwischen Beginn und Ende des Fensters. Der Sensor
*Gemessener Wirkungsgrad (Round-Trip)* erscheint, sobald im Fenster mindestens 15 kWh geladen wurden (Attribute zeigen
Fenster und Energiemengen). Ist *Gemessenen Wirkungsgrad verwenden* aktiv, ersetzt dieser Wert in allen Berechnungen den
eingestellten Wirkungsgrad. Er wird auf 60 – 100 % begrenzt, bis genug Daten vorliegen gilt der eingestellte Wert.

Der gemessene Wert enthält alles zwischen den beiden Sensoren: Wandlungsverluste, Standby-Verbrauch des Wechselrichters
sowie die Ungenauigkeit der Sensoren und des SOC. Er liegt deshalb meist einige Prozent unter der Herstellerangabe, und
genau das ist für deine Ersparnis maßgeblich.

## Genauigkeit und Grenzen

* Netz- und PV-Anteil des Ladens werden aus dem Netzbezug im selben Intervall abgeleitet:
  Netzanteil = min(Ladeenergie, Netzbezug). Hausverbrauch am Netz zählt nicht mit, solange die Batterie
  nicht weniger lädt als bezogen wird. Bei gleichzeitigem Hausverbrauch und PV-Teilladung ist das eine Näherung.
* Da Netz- und Batterie-Sensor selten im selben Moment aktualisieren, wird die Aufteilung über ein gleitendes 5-Minuten-Fenster beurteilt; ein Netzbezug von mindestens 90 % der Ladeenergie zählt als Netzladung. Ein Wechsel zwischen Netz- und PV-Ladung erscheint daher mit einigen Minuten Verzögerung.
* Kombinierte Sensoren müssen **Leistungssensoren** sein (Zähler haben kein Vorzeichen). Bei Zählern bitte
  getrennte Sensoren wählen.
* Die Berechnung läuft alle 30 s. Lücken von mehr als 10 min bei Leistungssensoren werden nicht integriert.
* Bei negativen Preisen sinkt der Speicherwert (man wird fürs Laden bezahlt).
* Der Gegenwert nutzt den Bezugspreis zum Zeitpunkt der Entladung; Netzentgelte und Steuern müssen im
  Preis-Sensor enthalten sein, wenn sie mitzählen sollen.

## Lizenz

MIT, siehe [LICENSE](LICENSE).
