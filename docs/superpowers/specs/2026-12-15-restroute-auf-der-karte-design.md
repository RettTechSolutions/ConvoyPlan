# Restroute auf der Live-Karte — Design (kurz)

**Warum:** Im Einsatz interessiert, was noch zu fahren ist. Die ganze Route verdeckt das, und wo sie
dieselbe Straße doppelt befährt oder sich kreuzt, malt sie sich übereinander.

**Ziel:**
- Tracking-Ansicht, Fahrer-/Lese-Link und Karte der Begleit-App zeigen ab dem ersten Fix nur den Rest
  der Route. Wegpunkt-Marker bleiben alle.
- „Gefahren“ heißt: hinter dem **Schluss des Verbands** (Tracking-Ansicht, Lese-Link, App-Karte) bzw.
  hinter dem **eigenen Fahrzeug** (Fahrer-Link mit gewähltem Fahrzeug und Position). Nie die Spitze —
  das Schlusslicht verlöre sonst seine Linie.
- Fahrer-Link: Kartenknopf **„Nur bis nächsten Wegpunkt“** (nur mit eigenem Fahrzeug, gemerkt in
  `localStorage`): Linie von der eigenen Position bis zum nächsten Wegpunkt, hinter dem letzten bis zum Ziel.
- Tracking-Ansicht: Schalter **„Gefahrene Strecke ausblenden“** im Kontextmenü der Karte, Standard an,
  gemerkt in `localStorage`.

**Nicht:** Die native Karte der Begleit-App (Folge im Companion-Repo). Planungskarte, Share-Link,
Fahrtaufzeichnung bleiben unverändert. Leitstellenwechsel zählen nicht als „nächster Punkt“.

**Ansätze:** (a) Projektion je Fix auf die nächste Stelle der Linie — springt auf doppelt befahrenen
Abschnitten auf die falsche Vorbeifahrt. (b) **Gewählt:** Projektion mit Gedächtnis
(`$lib/tracking/restroute.ts`): unter den nahezu gleich nahen Stellen gewinnt die erste ab dem bisherigen
Stand (minus `RUECKSPRUNG_M`), der Stand wandert nur vorwärts, ein Fix weit neben der Route
(`ABSEITS_M`) ändert nichts. (c) Backend schneidet — unnötig, die Linie liegt schon im Browser.

**Umsetzung:** `MapView` bekommt `routeAnzeige` (gezeichnete Linie, falls gesetzt); `routeGeojson` bleibt
für „Ganze Route zeigen“ und das Einpassen. Wegpunkte werden in Reihenfolge projiziert, jeder ab dem
vorigen (`wegpunktStaende`). Tests: `e2e/restroute.spec.ts` (Rechnung) und `e2e/restroute-auf-der-karte.spec.ts`
(Fahrer-Link).
