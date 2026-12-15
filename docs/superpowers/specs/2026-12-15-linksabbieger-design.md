# Linksabbiegen über Gegenverkehr: Hinweis und gezieltes Meiden

Stand: 2026-12-15. Plan: `docs/superpowers/plans/2026-12-15-linksabbieger.md`.

## Anlass

Sammeltour in Fuchstal (Lkr. Landsberg), Richtung B 17 Nord. Die Route führte über die
Römerkesselstraße (St 2055) und bog bei Römerkessel **links über den Gegenverkehr** auf die
B 17. Über Bahnhofstraße/LL 6 und das Kreuz hätte der Verband über eine Rampe einfädeln
können. Gemessen (GraphHopper 10.2, OSM-Ausschnitt): Römerkessel 5,0 km/274 s, Kreuz
6,5 km/350 s. Das Routing hat nicht falsch gerechnet. Es kennt das Linksabbiegen
schlicht nicht als Problem; für einen Verband ist es eins (er reißt an der Kreuzung ab).

## Verworfen: GraphHopper 11 mit `turn_penalty`

Lokal mit 11.0 und 11.1 geprüft. `turn_penalty` nimmt nur Enum-Werte (`road_class_link`
und `prev_road_class_link`: „Currently only EnumEncodedValues are supported“). Eine Rampe
hat dieselbe `road_class` wie ihre Straße. Mit Strafe nahm die Route nach Süden deshalb
Römerkessel statt des Kreuzes (dort ist das Linksabbiegen auf die Rampe), und nach Norden
bog sie rechts auf die B 17 und wendete. Dazu kämen `allow_turn_penalty_in_request`,
`orientation` im Graphen und `RoadAccess` ohne `OTHER`. 12.0 ist nicht freigegeben und
braucht Java 25.

## Entscheidung

Zwei Stufen, beide in 10.2:

1. **Erkennen und zeigen** wie Durchfahrtshöhen und Lkw-Verbote: Nach der Berechnung listet
   das Backend jede Stelle, an der die Route links von einer kleineren Straße auf eine
   B-Straße oder Kraftfahrstraße abbiegt, **nicht** über eine Rampe.
2. **Gezielt meiden, auf Knopfdruck je Stelle.** Wer „Meiden“ drückt, speichert den Punkt am
   Konvoi; jede weitere Berechnung verteuert dort die Zufahrten von kleineren Straßen. Die
   Route gehört dem Menschen (wie Wegpunktreihenfolge und Halte): kein automatisches
   Umplanen, keine Umweggrenze, die still entscheidet.

## Regeln

- **Erkennung** (rein, `services/linksabbieger.py`): eine Anweisung mit `sign` −2 (links) oder
  −3 (scharf links) am Index *i* zählt, wenn die Kante **ab** *i* `road_class` `primary`
  oder `trunk` hat und `road_class_link` falsch ist, und die Kante **bis** *i* weder
  `primary`/`trunk`/`motorway` noch eine Rampe ist. −1 („leicht links“) zählt nicht, das ist
  meist eine Gabelung. Kreisverkehre (`sign` 6) zählen nicht.
- **`None` ist nicht `[]`**: `None` heißt nicht ermittelt (alte Route, Import). Einen Rückfall
  ohne `road_class_link` gibt es nicht: GraphHopper 10.2 legt `road_class_link` in jedem Graphen
  an (geprüft über `/info` eines Graphen ohne Eintrag in `ENCODED_VALUES`). Wer GraphHopper hebt,
  prüft das erneut.
- **Meiden** (in `routing._payload`): je gespeichertem Punkt ein Kreis von `RADIUS_M` = 60 m
  als Fläche im Custom Model, `priority` × `FAKTOR` = 0.01 für Kanten darin, die nicht
  `primary`/`trunk`/`motorway` sind. Gemessen: 0,05 und 0,1 reichten an Römerkessel nicht,
  0,01 schon. Hebt Gewichte nur an (≤ 1), verträgt sich deshalb mit den Landmarks.
  Nie 0: ein Wegpunkt an der Kreuzung bleibt erreichbar.
- **Zufahrt, nicht Abbiegen**: Gemieden wird jede Zufahrt aus der Nebenstraße, auch rechts
  abbiegen und geradeaus kreuzen an dieser Stelle. Das sagt die Oberfläche dazu.
- **Nicht umfahrbar**: führt die Route trotz gespeichertem Punkt dort links ab (Abstand ≤
  `RADIUS_M`), steht der Eintrag mit `stufe: "nicht_umfahrbar"` in der Liste.
- **Ampeln kennt der Graph nicht.** Auch eine Kreuzung mit Ampel wird gemeldet; die
  Oberfläche sagt es.
- **Gespeichert** am Konvoi (`convoys.gemiedene_kreuzungen`, JSON, höchstens `MAX_PUNKTE` =
  50, je Eintrag `lat`, `lon`, `name`), gesetzt über `PUT /api/convoys/{id}`. Doppelte
  (≤ 30 m) werden zusammengelegt. Liste an der Route: `routes.linksabbieger`.
- **Texte stehen zweimal**: `linksabbieger.text()` (PDF, Roadbook, Word-Vorlage) und
  `$lib/route/linksabbieger.ts`.

## Wo es erscheint

Planung (Block „Linksabbiegen“ neben Lkw-Verboten, Knöpfe *Meiden* / *Wieder zulassen*,
Stelle auf der Karte), gesammelte Hinweise (`hinweise.ts`), Marschbefehl (PDF unter 3.
„Besondere Einzelheiten“, Word-Vorlage als Liste `linksabbieger`), Roadbook (Hinweiszeile
mit ↰), MCP-Lesewerkzeug der Route.

## Nicht in diesem Umfang

- Wendekosten (`u_turn_costs: 60`) für Konvois. Ändert die Gewichtung und damit die Landmarks;
  eigenes Thema.
- Automatisches Meiden aller erkannten Stellen.
- Linksabbiegen von der Hauptstraße in eine Nebenstraße (kreuzt ebenfalls Gegenverkehr, aber
  der Verband steht auf der eigenen Spur).
