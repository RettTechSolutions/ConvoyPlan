# Feste Abfahrtszeit je Wegpunkt

**Wunsch:** Im Wegpunkt-Formular Haltezeit in Minuten *oder* Abfahrtszeit eingeben, an allen Wegpunkten.
Anlass ist die Tagesruhe: geplant wird „weiter um 07:00“, nicht „660 min“.

## Ansätze

1. **Feste Abfahrt (gewählt):** Die Uhrzeit wird gespeichert, die Haltezeit folgt aus der Ankunft. Übersteht jede Umplanung.
2. **Eingabehilfe:** Uhrzeit beim Speichern in Minuten umrechnen. Klein, aber nach der nächsten Umplanung still falsch.

## Verhalten

- Umschalter *Haltezeit | Abfahrtszeit* beim Anlegen und Bearbeiten; darunter Ankunft und abgeleitete Haltezeit.
- Folgende Ankünfte, Ziel, Marschbefehl, Roadbook und Links richten sich nach der festen Abfahrt.
- Ankunft nach der Abfahrt: Haltezeit 0, weiter mit der Ankunft, „zu spät“ in Liste und Zeitplan.
- Tagesruhe unter 11 h zählt nicht mehr; die Halte-Empfehlung schlägt wieder eine vor.
- Anderer Marschtag: Abfahrt wandert um dieselbe Zahl von Tagen mit, die Uhrzeit bleibt.
- Ohne Startzeit oder Route gesperrt, mit Begründung.
- Mit behoben: Eine geänderte Haltezeit steht sofort im Zeitplan, nicht erst nach neuer Routenberechnung.

## Umsetzung

`waypoints.abfahrt_fest` (Migration 0099, Ortszeit, NULL = Haltezeit von Hand). `hold_duration_min` bleibt das eine Feld, das
alle lesen, und wird bei fester Abfahrt von `services/zeitplan.py` geschrieben.

**Nicht enthalten:** feste Ankunftszeit am Wegpunkt oder Ziel (Rückwärtsrechnung).
