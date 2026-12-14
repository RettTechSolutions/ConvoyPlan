# Fahrtaufzeichnung: gefahrene Strecke neben der geplanten

Stand: 2026-12-14, freigegeben

## Wozu

Nach einem Marsch soll sich zeigen lassen, welchen Weg die Fahrzeuge tatsächlich genommen
haben — neben der geplanten Route. Zwei Zwecke, beide **nachträglich**:

- **Nachbereitung und Lernen**: Wo wich der Verband ab, wo stand er, wo war die geplante
  Route unrealistisch? Das soll in die nächste Planung einfließen.
- **Dokumentation**: Die Fahrt soll das System verlassen können, als **GPX** (je Fahrzeug,
  zum Weiterverwenden) und als **Fahrtbericht im PDF** (Karte geplant gegen gefahren, Zeiten,
  Halte, Abweichungen).

Live mitzusehen ist Nebensache; eine zuschaltbare Ebene in der Tracking-Ansicht fällt mit ab.

## Ziele

- Pro Konvoi zuschaltbare Aufzeichnung der gefahrenen Strecke jedes Fahrzeugs.
- Darstellung „geplant gegen gefahren" als zuschaltbare Kartenebene in Planung und Tracking.
- Export als GPX und als PDF-Fahrtbericht.
- Löschfrist je Organisation.

## Nicht-Ziele

- Automatische Rückkopplung in die Routenberechnung (Custom Model aus gefahrenen Strecken).
  „Lernen" heißt hier: der Mensch sieht den Vergleich. Was daraus folgt, plant er.
- Wiedergabe als Animation, Geschwindigkeitsprofile, Lenkzeitnachweis.
- Korrektur der Serverzeit gepufferter Fahrer-Link-Positionen (siehe Einschränkungen).

## Anti-Ziele (wäre ein Fehlschlag, auch wenn es technisch läuft)

- **Stilles Bewegungsprofil.** Die Begründung in `services/positionsverlauf.py` gilt weiter:
  Niemand zeichnet jeden Einsatz mit, ohne es zu wollen, und die Fahrer erfahren es. Keine
  Aufzeichnung ohne ausdrücklich gesetzten Schalter, kein Schalter ohne sichtbaren Hinweis
  beim Fahrer.
- Die Aktionsseite ändert ihr Verhalten. `vehicle_position_trail` bleibt, wie er ist.
- Eine Schreibstelle für `VehiclePosition` zeichnet nicht auf, weil sie beim Einbau
  vergessen wurde.

## Ansätze

| | Weg | Abwägung |
|---|---|---|
| A | `vehicle_position_trail` mitbenutzen, Schalter als zweiter Grund | Wenig Code. Aber 1 Punkt/min (≈ 1,3 km bei 80 km/h) schneidet Kurven ab; zwei Zwecke in einer Tabelle mit einer Frist (Zweckbindung) |
| **B** | **Eigene Tabelle, eigene Ausdünnung, eigene Frist** | Etwas mehr Code, „jede Schreibstelle ruft auf" gilt zweimal. Dafür klarer Zweck, passende Auflösung, Aktionsseite unberührt |
| C | Roh sammeln, nach Abschluss je Fahrzeug zu einer Linie verdichten | Schlankster Endzustand, aber Hintergrundjob, Regeln für nie abgeschlossene oder wieder geöffnete Konvois — Komplexität ohne Mehrwert gegenüber B |

**Gewählt: B** (Entscheidung des Auftraggebers, 2026-12-14).

## Entwurf

### Schalter am Konvoi

- Spalte `convoys.fahrt_aufzeichnen` (bool, Standard `false`), Migration neu.
- Setzen dürfen Rollen `admin` und `planer` der Organisation (wie andere Konvoifelder),
  auch über MCP (`konvoi_aktualisieren`), dort im Audit mit Quelle `mcp`. Jedes Ein- und Ausschalten
  steht im Audit-Log (`convoy.fahrt_aufzeichnen_an` / `…_aus`).
- Ausschalten beendet das Aufzeichnen, löscht aber nichts. Löschen ist ein eigener Knopf
  („Aufzeichnung löschen", nur `admin`, Audit).
- Aufgezeichnet wird nur, solange der Schalter an ist **und** der Konvoi `active` oder
  `running` ist (dieselbe Menge wie `ortungsgeraet.LAUFEND`). Ein Konvoi in `planning` oder
  `completed` zeichnet nichts auf, auch wenn noch jemand sendet.

### Hinweis beim Fahrer

*Eigene Entscheidung, Weg zu offenen Clients:* Beim Umschalten geht ein Frame
`fahrt_aufzeichnung` (`an`/`aus`) über den Live-Kanal — nach CLAUDE.md nur an Verbindungen
mit Gerätekennung. Clients ohne Kennung (alte App-Fassungen) sehen den Hinweis erst beim
nächsten Laden. Aufgezeichnet wird trotzdem ab dem Umschalten; eine Bestätigung durch jeden
Fahrer ist nicht vorgesehen (sie hielte die Dokumentation an einem Telefon fest).

- Fahrer-Link und angemeldete Tracking-Ansicht zeigen, solange aufgezeichnet wird, eine
  dauerhafte Zeile „Fahrt wird aufgezeichnet" (nicht wegklickbar).
- Begleit-App: Das Feld kommt über die Konvoi-Daten, die sie ohnehin abruft
  (`fahrt_aufzeichnen`). Die App wird in einem eigenen PR im Repo Convoyplan-Companion
  nachgezogen; bis dahin sieht der Nutzer der App den Hinweis nicht. Das ist eine bewusste
  Lücke und steht im Wiki.

### Speicherung (`services/fahrtaufzeichnung.py`, Tabelle `fahrt_punkte`)

- Spalten: `id`, `convoy_id` (FK, `ON DELETE CASCADE`), `vehicle_id` (FK, **`SET NULL`**),
  `fahrzeug_name`, `fahrzeug_farbe` (beim Schreiben kopiert), `recorded_at` (timestamptz),
  `lat`, `lon` (float), `quelle` (`tracker` oder `NULL` = Telefon, wie
  `vehicle_positions.quelle`). Index `(convoy_id, vehicle_id, recorded_at)`.
  *Eigene Entscheidung:* Wird ein Fahrzeug nach dem Marsch aus dem Pool gelöscht, bleibt die
  Dokumentation bis zum Ablauf der Frist; Name und Farbe kommen dann aus der Zeile.
- `aufzeichnen(db, convoy_id, vehicle_id, lat, lon, *, jetzt=None, quelle=…)` wird an
  **jeder** Stelle gerufen, die `VehiclePosition` schreibt — heute vier: `track.py`,
  `tracking.py` (REST und WebSocket), `geraete.py` (mit GNSS-Zeit je Fix). Wie beim
  Positionsverlauf prüft ein Quelltext-Test, dass jede Schreibstelle beide Aufrufe hat;
  `tests/test_positionsverlauf.py` wird dafür verallgemeinert oder ein eigener Test daneben.
- **Ausdünnung beim Schreiben** (`noetig`, rein, ohne Datenbank testbar): Ein Punkt kommt
  hinzu, wenn seit dem letzten gespeicherten mindestens `MIN_ABSTAND_M` (50 m) gefahren
  wurden **oder** der Kurs sich um mehr als `KURS_GRAD` (25°) gedreht hat (bei ≥ 15 m),
  oder — im Stand — alle `STAND_S` (300 s) ein Punkt. Nie häufiger als `MIN_S` (5 s).
  Die Werte sind Vorschläge des Entwurfs; der Plan legt sie fest, die Tests halten sie.
- Den letzten gespeicherten Punkt liest `aufzeichnen` aus der Datenbank (`ORDER BY
  recorded_at DESC LIMIT 1`), wie `positionsverlauf.aufzeichnen`. Kein neuer Zustand im
  Prozess.
- *Eigene Entscheidung:* **Verspätete Punkte** (Zeit vor dem zuletzt gespeicherten, typisch:
  Tracker-Bündel aus dem Funkloch nach Telefonpunkten mit Serverzeit) werden ohne Ausdünnung
  gespeichert — sie sind selten und gerade die Lückendaten. Die Ausdünnung gilt nur nach vorn.
- *Eigene Entscheidung:* **Status zählt zur Zeit des Punktes, mit Nachlauf.** Ist der Konvoi
  inzwischen `completed`, wird ein Punkt noch angenommen, wenn seine Zeit vor dem Wechsel
  auf `completed` liegt und der Wechsel höchstens 24 h zurückliegt (braucht den Zeitpunkt des
  Abschlusses; fehlt er im Schema, kommt `convoys.abgeschlossen_at` dazu). Sonst fiele bei
  einem spät ankommenden Bündel das Ende der Fahrt weg.
- Welche Konvois aufzeichnen, wird wie `aktive_konvois` kurz zwischengespeichert und beim
  Umschalten geleert.
- Org-Modul-Sperre, Plansperre und gesperrte Organisation: Es wird aufgezeichnet, was
  geschrieben wird — an den Schreibstellen ändert sich nichts an diesen Regeln.

### Löschfrist

- Je Organisation einstellbar im Org-Admin (Spalte an der Organisation, z. B.
  `fahrt_aufbewahrung_tage`), Vorgabe **90 Tage**, wählbar 7–730. Gilt ab Ende der Fahrt
  (letzter Punkt des Konvois), nicht ab jedem Punkt — sonst wäre der Anfang einer langen
  Fahrt weg, bevor sie endet.
- Gelöscht in `retention.run_all` — neu dort ist eine Frist je Organisation, gezählt ab dem
  letzten Punkt des Konvois (eine Abfrage je Organisation bzw. ein Join, keine Instanzfrist).
- Org-Export: enthalten (als eigene Liste), wie Konvois und Positionsverlauf.

### Ansehen: Kartenebene „Gefahrene Strecke"

- `GET /api/convoys/{id}/fahrt` → Plan-Fassungen und je Fahrzeug Name, Farbe, Punkte
  (`[lon, lat, t]`, Zeit als ISO), Anfang, Ende, Anzahl; nur `admin`/`planer`.
- Planung (Konvoi geöffnet) und Tracking-Ansicht: Knopf „Gefahrene Strecke" (in der
  Tracking-Ansicht im Kartenmenü „⋯", am Telefon dort). Aus = nichts geladen. An = je
  Fahrzeug eine Linie in Fahrzeugfarbe, gestrichelt oder schmaler als die geplante Route,
  darüber gezeichnet. In der Tracking-Ansicht wächst die Linie mit den Live-Positionen weiter,
  ohne erneuten Abruf.
- Der Knopf erscheint nur, wenn es Punkte gibt oder die Aufzeichnung an ist.

### Plan zur Fahrt (eingefrorene Route)

Entscheidung des Auftraggebers (2026-12-14): Verglichen wird mit der Route, die **zur Fahrt**
galt, nicht mit der jeweils aktuellen. `routes` hat eine Zeile je Konvoi, und jede
Neuberechnung überschreibt sie.

- Tabelle `fahrt_plaene`: `id`, `convoy_id` (`CASCADE`), `gueltig_ab` (timestamptz),
  `geometrie` (GeoJSON-LineString wie `routes.geojson`), `distance_m`, `duration_s`,
  Wegpunkte als JSON (Name, Typ, Lage, Reihenfolge — Kopie, keine FK).
- Angelegt beim **ersten aufgezeichneten Punkt** eines Konvois (in `aufzeichnen`, in derselben
  Transaktion), falls es eine Route gibt.
- **Umplanung im laufenden Marsch**: Wird die Route neu berechnet, während der Schalter an ist
  und es schon einen Plan gibt, kommt eine weitere Zeile mit `gueltig_ab` = Zeit der
  Neuberechnung dazu (Aufruf in `calculate_route` nach dem Speichern). Nach `completed`
  entsteht keine neue Fassung mehr.
- Ohne Route beim ersten Punkt: kein Plan; die nächste Berechnung legt den ersten an.
- Karte, Abweichungen, GPX („Geplant", je Fassung ein Track) und PDF benutzen die Fassungen,
  ein Punkt wird mit der Fassung verglichen, die zu seiner Zeit galt. Der Bericht nennt jede
  Umplanung mit Zeitpunkt. Gibt es keinen Plan, steht die gefahrene Strecke allein da, mit
  Hinweis „keine geplante Route zur Fahrt".
- Gelöscht mit derselben Frist wie die Punkte, Org-Export enthält sie.

### Wer sieht die Aufzeichnung

Entscheidung des Auftraggebers (2026-12-14): **nur Rollen `admin` und `planer`** der
Organisation (`require="write"` in `get_convoy_access`). Das gilt für `GET …/fahrt`, beide
Exporte, die Kartenebene in Planung und Tracking und für MCP (kein Werkzeug liest die
Aufzeichnung in diesem Schritt). Beobachter, Fahrer, Fahrer-Links, Lese-Links und Share-Links
sehen sie nicht; für sie bleibt die Tracking-Ansicht wie heute. Beobachter sehen den
Schalterzustand (der Hinweis gilt auch für sie), nicht die Daten.

### Abweichungen (für Bericht und Karte)

- Rein, in `services/fahrtaufzeichnung.py`: Abschnitte, in denen ein Fahrzeug weiter als
  `ABWEICHUNG_M` (300 m) und länger als `ABWEICHUNG_MIN_M` (1 km) von der geplanten Route
  entfernt war — mit Anfang, Ende, größtem Abstand, Kilometer auf der geplanten Route.
- **Halte**: Stillstand ≥ 5 min innerhalb von 150 m (die Regel des Positionsverlaufs der
  Aktionsseite nicht wiederverwenden, ihre Zwecke unterscheiden sich), mit Beginn, Dauer und
  dem nächsten geplanten Wegpunkt, falls ≤ 500 m.
- Beides wird beim Abruf berechnet, nicht gespeichert.

### GPX

- `GET /api/convoys/{id}/export/fahrt.gpx`: ein `<trk>` je Fahrzeug mit Zeitstempeln, dazu die
  geplante Route als eigener `<trk>` („Geplant") und die Wegpunkte als `<wpt>`. Baut auf
  `services/export.py` (`gpxpy`) auf.

### PDF-Fahrtbericht

- `GET /api/convoys/{id}/export/fahrtbericht.pdf`, gesetzt mit fpdf2 wie Roadbook und
  Marschbefehl (`_PDF`, Schrift DejaVu).
- Inhalt: Kopf (Konvoi, Organisation, Zeitraum, Exportzeit); **Karte** mit geplanter Route und
  gefahrenen Linien — `static_map.render_route_map` wird dafür um weitere Linien mit eigener
  Farbe erweitert (heute eine Route); je Fahrzeug eine Zeile: erste und letzte Position,
  Strecke gefahren gegen geplant, Dauer (erste bis letzte Position, Lücken eingeschlossen); Liste der Halte; Liste der Abweichungen;
  Hinweise (unten).
- Fällt der Kachelserver aus, entsteht der Bericht trotzdem (wie beim Roadbook).

### Hinweise im Bericht

- „Positionen vom Fahrer-Link tragen die Zeit ihres Eingangs am Server. Im Funkloch
  gepufferte Positionen erscheinen zeitlich gestaucht am Ende der Lücke." Nur gedruckt, wenn
  Telefonpunkte im Bericht stehen.
- Lücken über 10 min ohne Punkt werden als „keine Daten" genannt, nicht überbrückt
  (auf der Karte: Linie unterbrochen).

## Einschränkungen

- Serverzeit am Fahrer-Link (siehe oben). Tracker senden GNSS-Zeit.
- Es wird nur aufgezeichnet, was gesendet wird: Ein Fahrzeug ohne Sender hat keine Linie.
- Begleit-App zeigt den Hinweis erst nach ihrem eigenen PR.

## Tests (Zusagen)

- `backend/tests/test_fahrtaufzeichnung.py`: Ausdünnung, Abweichungen, Halte ohne Datenbank;
  danach durch die App: aus = nichts gespeichert; an + `planning` = nichts; an + `running` =
  Punkte an allen vier Schreibstellen; Tracker mit GNSS-Zeit; Löschfrist ab letztem Punkt;
  Rechte (Lesen, Schalten, Löschen); Audit.
- Quelltext-Test: jede Schreibstelle von `VehiclePosition` ruft `fahrtaufzeichnung.aufzeichnen`.
- GPX parst wieder mit `gpxpy`, enthält je Fahrzeug einen Track mit Zeiten und den Track
  „Geplant". PDF entsteht mit und ohne Kachelserver, nennt den Funkloch-Hinweis nur bei
  Telefonpunkten.
- `frontend/e2e/fahrtaufzeichnung.spec.ts`: Schalter in der Planung, Hinweis im Fahrer-Link
  nur bei Aufzeichnung, Ebene an/aus in Planung und Tracking, Export-Knöpfe.

## Doku

- `wiki/Live-Tracking.md` (Hinweis, Ebene) und `wiki/Konvoi-Planung.md` (Schalter, Export),
  `wiki/Sicherheit-und-Datenschutz.md` (was gespeichert wird, wie lange, wer es sieht).
- Abschnitt in `CLAUDE.md` (vierte bzw. zweite „jede Schreibstelle"-Regel, Löschfrist).

## Dem Umsetzenden überlassen

- Name und genaue Lage der Knöpfe in der Planungsansicht, Linienstil der Ebene.
- Ob der Quelltext-Test den bestehenden verallgemeinert oder daneben steht.
- Aufbau der Antwort von `GET …/fahrt` im Detail (Punktformat), solange Zeiten mitkommen.
