# Autobahnbaustellen gegen die Fahrzeugbreite prüfen

Stand: 2026-12-22

## Anlass

Gesucht waren bundesweite Daten, die OpenStreetMap bei Höhen, Gewichten und Lkw-Verboten ergänzen. In der Mobilithek
gibt es dafür nichts Bundesweites. Die Autobahn-API, die ConvoyPlan für Sperrungen schon abruft, nennt aber an rund
1.770 Baustellen die maximale Durchfahrtsbreite. Ein Lkw mit Spiegeln ist rund 3 m breit, viele Baustellen lassen 3 m
oder weniger.

## Entscheidungen

| Frage | Entscheidung |
|---|---|
| Umfahren oder warnen | Warnen. Eine Umfahrung müsste Baustellen je Zeitpunkt ins Routing geben. |
| Fahrzeugbreite | Neues Feld „Breite mit Spiegeln", nicht die Breite aus dem Fahrzeugschein. |
| Fehlende Angaben | „Fahrzeugmaß fehlt" bzw. „Zeitraum unklar", nie „frei". |
| Zeitraum | Geplante Durchfahrt mit 1 h davor und 3 h danach; ohne Startzeit alles, was nicht vorbei ist. |
| Straßen | Nur Bundesautobahnen. Die Anzeige sagt das. |

## Messung an echten Daten (Abruf vom 2026-12-22, 1.964 Meldungen)

- Zeiträume: alle gelesen. Breite: 1.767 Meldungen, Gewicht: 13.
- Lage gegen OSM (16 Ausschnitte, 258 Segmente): gleiche Fahrbahn im Median 0,0 m, 99 % unter 5,3 m; Gegenfahrbahn ab
  8,9 m. Deshalb 15 m Abstand **und** Richtungsvergleich.
- Jede Meldung auf ihrer eigenen Linie: 1.769 von 1.769 gefunden, in Gegenrichtung 0.

Nicht gemessen: die Ausschnitte lagen nicht in Bayern.

## Nicht enthalten

- Vollsperrungen auf der Route gegen die Durchfahrtszeit. Daten liegen vor, wäre die naheliegende Fortsetzung.
- Bundes- und Landesstraßen. Brauchbar ist bisher nur SEVAS (Nordrhein-Westfalen), als eigenes Vorhaben.
