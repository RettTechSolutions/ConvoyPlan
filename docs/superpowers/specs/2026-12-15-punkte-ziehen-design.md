# Wegpunkte, Start und Ziel auf der Karte ziehen

## Warum
Verschieben ging bisher nur über die Adresssuche oder Neusetzen. Auf der Karte einen Punkt
greifen und an die richtige Stelle ziehen ist der naheliegende Weg.

## Was
- Planungskarte: Wegpunkt-, Start- und Zielmarker sind mit Maus und Finger ziehbar.
- Loslassen speichert über dieselben Aufrufe wie die Adresssuche (`updateWaypoint` mit
  `lat`/`lon`, `update` mit `start_point`/`end_point`); Kartengebiet prüft das Backend.
- Lehnt der Server ab: Marker springt zurück, Fehlermeldung.
- Liegt schon eine Route vor, wird sie danach automatisch neu berechnet.
- Nur, wenn auch die Route gezogen werden darf (`darfRouteZiehen`, kein `loading`).
- Tracking, Fahrer-, Lese- und Share-Link: unverändert fest (kein Callback, kein Ziehen).

## Nicht
Keine neue Backend-Regel. Ein verschobener übernommener Halte-Vorschlag verliert
`vorschlag_art` (bestehende Regel `halte_vorschlag.bleibt_vorschlag`).

## Ansätze
1. **`draggable` der MapLibre-Marker** + Callback `onPunktZiehen` an `MapView` — gewählt:
   Maus und Touch eingebaut, Klick ohne Bewegung öffnet weiter das Popup.
2. Eigene Zieh-Logik per Map-Ereignissen wie beim Routenziehen — mehr Code, kein Gewinn.
3. Modus „Punkt verschieben“ mit anschließendem Kartenklick — zwei Schritte, nicht das Gewünschte.

## Tests
`frontend/e2e/punkte-ziehen.spec.ts`: Ziehen → `PUT` mit neuer Lage → Neuberechnung;
Ablehnung → Marker zurück; Start/Ziel; ohne Callback nicht ziehbar.
