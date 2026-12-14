# Fahrtaufzeichnung Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Pro Konvoi zuschaltbar die gefahrene Strecke jedes Fahrzeugs aufzeichnen, neben der zur Fahrt eingefrorenen geplanten Route zeigen und als GPX und PDF-Fahrtbericht exportieren.

**Architecture:** Neue Tabellen `fahrt_punkte` und `fahrt_plaene`, gefüllt von `services/fahrtaufzeichnung.py` an denselben vier Schreibstellen wie der Positionsverlauf. Reine Regeln (Ausdünnung, Annahme, Abweichungen, Halte) ohne Datenbank, Ausführung daneben. Eine Route `GET/DELETE /api/convoys/{id}/fahrt` plus zwei Exporte, nur `admin`/`planer`. Frontend: Schalter und Exporte in der Planung, Hinweis bei Fahrern, Kartenebene in `MapView`.

**Tech Stack:** FastAPI, SQLAlchemy 2 async, Alembic, PostGIS, gpxpy, fpdf2, Pillow (static_map), SvelteKit/Svelte 5, MapLibre, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-14-fahrtaufzeichnung-design.md`

## Global Constraints

- Keine Aufzeichnung ohne `convoys.fahrt_aufzeichnen = true`; Standard `false`.
- Aufgezeichnet nur bei Status in `ortungsgeraet.LAUFEND` (`active`, `running`), oder Punktzeit < `abgeschlossen_at` und `jetzt − abgeschlossen_at ≤ 24 h`.
- Ausdünnung: `MIN_ABSTAND_M = 50`, `KURS_GRAD = 25` (ab `KURS_AB_M = 15`), `STAND_S = 300`, `MIN_S = 5`. Verspätete Punkte (Zeit ≤ letzter gespeicherter) ohne Ausdünnung.
- Abweichung: `ABWEICHUNG_M = 300`, `ABWEICHUNG_MIN_M = 1000`. Halt: ≥ 300 s innerhalb `HALT_RADIUS_M = 150`, Wegpunkt-Zuordnung ≤ `HALT_WEGPUNKT_M = 500`. Lücke: > `LUECKE_S = 600`.
- Löschfrist je Organisation `organizations.fahrt_aufbewahrung_tage`, Vorgabe 90, erlaubt 7–730, gezählt ab dem letzten Punkt des Konvois.
- Lesen, Exportieren: nur `admin`/`planer` (`get_convoy_access(..., require="write")`). Löschen: nur `admin` (`require="delete"`). Kein MCP-Werkzeug liest die Aufzeichnung.
- `vehicle_position_trail` und `services/positionsverlauf.py` bleiben im Verhalten unverändert.
- `quelle`: `"tracker"` oder `NULL` (Telefon), wie `vehicle_positions.quelle`.
- Neue WebSocket-Nachricht nur über `tracking_manager.broadcast_neu` (nur Verbindungen mit Gerätekennung).
- Fahrer-Hinweistext wörtlich: „Fahrt wird aufgezeichnet". Bericht-Hinweis wörtlich: „Positionen vom Fahrer-Link tragen die Zeit ihres Eingangs am Server. Im Funkloch gepufferte Positionen erscheinen zeitlich gestaucht am Ende der Lücke."
- Audit-Konstanten: `convoy.fahrt_aufzeichnen_an`, `convoy.fahrt_aufzeichnen_aus`, `convoy.fahrt_geloescht`.
- Migration `0092` (falls `main` inzwischen weiter ist: nächste freie Nummer, `down_revision` anpassen).

## Review Focus

- Ein Tracker-Bündel kommt nach „Konvoi abgeschlossen" an, mit Fix-Zeiten davor → die Punkte werden noch gespeichert (Test in Task 2 und 3).
- Fahrer-Link-Telefon schreibt während einer Tracker-Pause, danach kommen ältere Tracker-Fixes → sie werden alle gespeichert, nicht weggedünnt (Task 2, Task 3).
- Ein Fahrzeug wird nach dem Marsch aus dem Pool gelöscht → GET `…/fahrt`, GPX und PDF liefern es weiter mit Name und Farbe (Task 6).
- Die Route wird nach `completed` neu berechnet → keine neue Plan-Fassung, der Vergleich bleibt beim Plan zur Fahrt (Task 4).
- Ein Beobachter oder ein Share-/Fahrer-Link fragt `…/fahrt` oder die Exporte → 403/404, nie Daten (Task 6, Task 9).

---

### Task 1: Schema — Tabellen, Spalten, Schalter am Konvoi

**Files:**
- Create: `backend/alembic/versions/0092_fahrtaufzeichnung.py`
- Create: `backend/app/models/fahrtaufzeichnung.py`
- Modify: `backend/app/models/__init__.py`, `backend/app/models/convoy.py`, `backend/app/models/organization.py`
- Modify: `backend/app/schemas/convoy.py` (`ConvoyUpdate.fahrt_aufzeichnen: bool | None`), `backend/app/api/routes/convoys.py` (`update_convoy`, `_serialize_convoy`)
- Modify: `backend/app/services/audit.py`, `backend/app/services/org_export.py` (beide Tabellen in `EXPORTIERT`, Zeilen der Konvois der Org exportieren wie `vehicle_position_trail`)
- Test: `backend/tests/test_fahrtaufzeichnung_api.py`

**Interfaces:**
- Produces: Modelle `FahrtPunkt` (`id` uuid, `convoy_id` FK CASCADE, `vehicle_id` FK SET NULL nullable, `fahrzeug_name` str(100), `fahrzeug_farbe` str(20) nullable, `recorded_at` tz, `lat`, `lon` float, `quelle` str(20) nullable; Index `ix_fahrt_punkte_cv_t (convoy_id, vehicle_id, recorded_at)`) und `FahrtPlan` (`id`, `convoy_id` FK CASCADE, `gueltig_ab` tz, `geojson` JSON LineString, `distance_m` int nullable, `duration_s` int nullable, `wegpunkte` JSON `[{name,type,lat,lon,order_index}]`; Index `(convoy_id, gueltig_ab)`).
- Produces: `Convoy.fahrt_aufzeichnen: bool` (server_default false), `Convoy.abgeschlossen_at: datetime|None` (tz), `Organization.fahrt_aufbewahrung_tage: int` (server_default 90, CHECK 7–730).
- Produces: `_serialize_convoy` liefert `fahrt_aufzeichnen`.
- Produces: `audit.CONVOY_FAHRT_AN = "convoy.fahrt_aufzeichnen_an"`, `CONVOY_FAHRT_AUS = "convoy.fahrt_aufzeichnen_aus"`, `CONVOY_FAHRT_GELOESCHT = "convoy.fahrt_geloescht"`.

- [ ] **Step 1: Failing tests** in `test_fahrtaufzeichnung_api.py` (Fixtures wie `tests/aktionsseite_fixtures.py`: Org, Admin, Planer, Beobachter, Konvoi mit zwei Fahrzeugen):
  - `test_schalter_standard_aus`: neuer Konvoi → `fahrt_aufzeichnen is False`.
  - `test_planer_schaltet_ein_mit_audit`: PATCH `{fahrt_aufzeichnen: true}` als Planer → 200, Feld true, Audit-Eintrag `convoy.fahrt_aufzeichnen_an`; zurück auf false → `…_aus`.
  - `test_beobachter_darf_nicht_schalten`: → 403.
  - `test_abgeschlossen_at_bei_completed`: Status `completed` setzt `abgeschlossen_at` ≈ jetzt; zurück auf `running` setzt es auf `None`.
- [ ] **Step 2:** `pytest tests/test_fahrtaufzeichnung_api.py -v` → FAIL (Feld unbekannt).
- [ ] **Step 3:** Migration, Modelle, Schema. In `update_convoy`: bei geändertem `fahrt_aufzeichnen` zusätzlich Audit an/aus; bei Statuswechsel nach `completed` `abgeschlossen_at = now(utc)`, bei Wechsel weg von `completed` `None`; danach `fahrtaufzeichnung.vergessen()` (kommt in Task 3 — bis dahin weglassen und in Task 3 nachziehen).
- [ ] **Step 4:** Tests PASS; `pytest tests/test_org_export.py -v` PASS; `ruff check app/`.
- [ ] **Step 5:** Commit `Fahrtaufzeichnung: Schema, Schalter am Konvoi, Löschfrist je Organisation`.

### Task 2: Regeln ohne Datenbank — Annahme und Ausdünnung

**Files:**
- Create: `backend/app/services/fahrtaufzeichnung.py` (reiner Teil oben)
- Test: `backend/tests/test_fahrtaufzeichnung.py`

**Interfaces:**
- Produces: Konstanten aus Global Constraints.
- Produces: `annehmen(status: str, schalter: bool, abgeschlossen_at: datetime|None, t: datetime, jetzt: datetime) -> bool`.
- Produces: `noetig(vorletzter: tuple[datetime,float,float]|None, letzter: tuple[datetime,float,float]|None, t: datetime, lat: float, lon: float) -> bool`. Abstand über `positionsverlauf.abstand_m`.

- [ ] **Step 1: Failing tests:**
  - `annehmen`: aus → False; an + `planning` → False; an + `active`/`running` → True; an + `completed`, `abgeschlossen_at = jetzt − 2 h`, `t = abgeschlossen_at − 1 min` → True; gleiche Lage mit `t` nach `abgeschlossen_at` → False; `abgeschlossen_at = jetzt − 25 h` → False.
  - `noetig`: kein letzter → True; `t − letzter < 5 s` → False; 49 m geradeaus nach 30 s → False; 51 m → True; 20 m mit 30° Kursänderung (vorletzter→letzter vs. letzter→neu) → True; 10 m mit 90° → False; im Stand (5 m) nach 299 s → False, nach 300 s → True; `t <= letzter.t` (verspätet) → True, auch bei 0 m.
- [ ] **Step 2:** `pytest tests/test_fahrtaufzeichnung.py -v` → FAIL (Modul fehlt).
- [ ] **Step 3:** Implementieren. Kurs als Peilung (Großkreis) in Grad, Differenz auf 0–180 normiert; ohne vorletzten keine Kursregel.
- [ ] **Step 4:** PASS.
- [ ] **Step 5:** Commit `Fahrtaufzeichnung: Regeln für Annahme und Ausdünnung`.

### Task 3: Aufzeichnen an allen vier Schreibstellen, Plan zur Fahrt beim ersten Punkt

**Files:**
- Modify: `backend/app/services/fahrtaufzeichnung.py` (Datenbankteil)
- Modify: `backend/app/api/routes/track.py` (`_ingest_driver_position`), `backend/app/api/routes/tracking.py` (REST und WebSocket), `backend/app/api/routes/geraete.py` (`_eintragen`, je Fix mit `jetzt=fix.t`, `quelle="tracker"`), `backend/app/api/routes/convoys.py` (`vergessen()` nach Umschalten/Status)
- Modify: `backend/tests/test_positionsverlauf.py` — `_schreibende_funktionen` um einen Parameter `modul_name` erweitern, damit beide Aufrufe geprüft werden; Docstring in `positionsverlauf.py` von „drei" auf „vier" korrigieren.
- Test: `backend/tests/test_fahrtaufzeichnung.py` (Datenbankteil)

**Interfaces:**
- Consumes: Task 1 Modelle, Task 2 `annehmen`, `noetig`.
- Produces: `async aufzeichnen(db, convoy_id: uuid.UUID, vehicle_id: uuid.UUID, lat: float, lon: float, *, jetzt: datetime|None = None, quelle: str|None = None) -> bool` — committet nicht.
- Produces: `vergessen() -> None` (leert den Zwischenspeicher der Konvoi-Zustände, TTL 60 s wie `positionsverlauf._AKTIV_TTL_S`; gespeichert je Konvoi `(status, schalter, abgeschlossen_at)`).
- Produces: `async plan_einfrieren(db, convoy_id, gueltig_ab: datetime) -> bool` — legt `FahrtPlan` aus der aktuellen `Route` (`geo_svc.linestring_to_geojson`) und den Wegpunkten an; False ohne Route.

- [ ] **Step 1: Failing tests** (durch die App, Fahrer-Link und gestelltes Tracker-Gerät wie in `test_positionsverlauf.py`/`test_tracker_geraete.py`):
  - `test_aus_keine_punkte`, `test_an_planning_keine_punkte`.
  - `test_an_running_fahrer_link_rest_ws_tracker`: je Schreibstelle ein Punkt; Tracker-Punkt mit `quelle == "tracker"` und `recorded_at == fix.t`; `fahrzeug_name` gesetzt.
  - `test_erster_punkt_friert_plan_ein`: Konvoi mit Route → nach erstem Punkt genau ein `FahrtPlan` mit `gueltig_ab` = Punktzeit; zweiter Punkt legt keinen weiteren an; ohne Route kein Plan.
  - `test_spaetes_tracker_buendel_nach_abschluss`: Status `completed` vor 1 h, Bündel mit Fix-Zeiten davor → gespeichert.
  - `test_verspaetete_fixes_nicht_weggeduennt`: Telefonpunkt um T, dann Tracker-Fixes T−4 min … T−1 min im Abstand 10 s → alle gespeichert.
  - `test_jede_schreibstelle_zeichnet_fahrt_auf` (AST, in `test_positionsverlauf.py`): vier Funktionen, jede ruft `positionsverlauf.aufzeichnen` **und** `fahrtaufzeichnung.aufzeichnen`.
- [ ] **Step 2:** FAIL.
- [ ] **Step 3:** Implementieren. Letzte zwei Punkte je `(convoy, vehicle)` per `ORDER BY recorded_at DESC LIMIT 2`; Name/Farbe aus `Vehicle` (eine Abfrage); Plan anlegen, wenn für den Konvoi noch kein `FahrtPlan` existiert und dies der erste Punkt des Konvois ist. Aufruf an jeder Schreibstelle direkt neben `positionsverlauf.aufzeichnen`.
- [ ] **Step 4:** `pytest tests/test_fahrtaufzeichnung.py tests/test_positionsverlauf.py tests/test_tracker_geraete.py tests/test_positionsquelle.py -v` PASS.
- [ ] **Step 5:** Commit `Fahrtaufzeichnung: an allen Schreibstellen, Route zur Fahrt eingefroren`.

### Task 4: Umplanung im laufenden Marsch

**Files:**
- Modify: `backend/app/api/routes/routing.py` (`calculate_route`, nach dem ersten `await db.commit()` der Route)
- Test: `backend/tests/test_fahrtaufzeichnung.py`

**Interfaces:**
- Consumes: `plan_einfrieren`.
- Produces: `async umgeplant(db, convoy) -> bool` in `fahrtaufzeichnung.py`: neue Fassung nur, wenn Schalter an, Status in `LAUFEND` und schon ein `FahrtPlan` existiert.

- [ ] **Step 1: Failing tests:** `test_neuberechnung_waehrend_fahrt_neue_fassung` (zwei Fassungen, zweite mit `gueltig_ab` ≈ jetzt); `test_neuberechnung_nach_abschluss_keine_fassung`; `test_neuberechnung_vor_erstem_punkt_keine_fassung`. Routing gestellt wie in bestehenden Routing-Tests.
- [ ] **Step 2:** FAIL. **Step 3:** Implementieren, Fehler darin dürfen die Routenberechnung nicht scheitern lassen (`try/except` mit `logger.exception`, wie Kanalwechsel). **Step 4:** PASS.
- [ ] **Step 5:** Commit `Fahrtaufzeichnung: neue Plan-Fassung bei Umplanung im Marsch`.

### Task 5: Auswertung ohne Datenbank — Abweichungen, Halte, Lücken

**Files:**
- Create: `backend/app/services/fahrt_auswertung.py`
- Test: `backend/tests/test_fahrt_auswertung.py`

**Interfaces:**
- Produces dataclasses: `Punkt(t: datetime, lat: float, lon: float, quelle: str|None)`, `Plan(gueltig_ab: datetime, coords: list[tuple[float,float]]  # (lon,lat), wegpunkte: list[dict])`, `Abweichung(beginn: datetime, ende: datetime, max_abstand_m: float, km_plan: float|None)`, `Halt(beginn: datetime, dauer_s: int, lat: float, lon: float, wegpunkt: str|None)`, `Luecke(beginn: datetime, ende: datetime)`.
- Produces: `plan_zur_zeit(plaene: list[Plan], t) -> Plan|None` (letzte mit `gueltig_ab <= t`, sonst die erste), `abweichungen(punkte, plaene) -> list[Abweichung]`, `halte(punkte, plaene) -> list[Halt]`, `luecken(punkte) -> list[Luecke]`, `strecke_m(punkte) -> float` (Summe ohne Lücken).
- Abstand Punkt–Linie: shapely in lokaler Projektion (äquidistant um den Punkt), wie `route_steps`/`bruecken` es tun — dort nachsehen und wiederverwenden.

- [ ] **Step 1: Failing tests:** gerade Planlinie; Punkte 400 m daneben über 1,2 km → eine Abweichung mit `max_abstand_m ≈ 400`; über 0,8 km → keine; 250 m daneben → keine. Stillstand 6 min in 100 m → ein Halt, mit Wegpunktname, wenn einer ≤ 500 m liegt; 4 min → keiner. 11 min ohne Punkt → eine Lücke; `strecke_m` überspringt sie. Zwei Fassungen: Punkt nach Umplanung wird gegen die zweite gemessen (auf der zweiten liegend → keine Abweichung).
- [ ] **Step 2:** FAIL. **Step 3:** Implementieren. **Step 4:** PASS.
- [ ] **Step 5:** Commit `Fahrtaufzeichnung: Abweichungen, Halte, Lücken`.

### Task 6: API — Lesen, Löschen, Hinweis an Fahrer, Löschfrist

**Files:**
- Create: `backend/app/api/routes/fahrt.py` (Router unter `/api/convoys`, in `main.py` eingehängt)
- Create: `backend/app/schemas/fahrt.py`
- Modify: `backend/app/schemas/share_link.py` (`TrackPublic.fahrt_aufzeichnen: bool = False`) und die Stelle, die `TrackPublic` füllt
- Modify: `backend/app/api/routes/convoys.py` (nach Umschalten `tracking_manager.broadcast_neu(str(id), {"type": "fahrt_aufzeichnung", "an": bool})`)
- Modify: `backend/app/services/retention.py` (`purge_fahrten(db) -> int` in `run_all`)
- Create/Modify: Org-Einstellung `GET/PUT /api/org/fahrtaufzeichnung` (`{aufbewahrung_tage: int}`, nur Org-Admin, 422 außerhalb 7–730) — in `fahrt.py` als zweiter Router
- Test: `backend/tests/test_fahrtaufzeichnung_api.py`

**Interfaces:**
- Consumes: Task 5 Auswertung.
- Produces: `GET /api/convoys/{id}/fahrt` → `FahrtAntwort { aufzeichnen: bool, plaene: [{gueltig_ab, geojson}], fahrzeuge: [{vehicle_id: str|null, name, farbe, punkte: [[lon,lat,iso]], anfang, ende, strecke_m}], abweichungen: [{vehicle_id, name, beginn, ende, max_abstand_m, km_plan}], halte: [...], luecken: [...] }`.
- Produces: `DELETE /api/convoys/{id}/fahrt` → 204, löscht Punkte und Pläne, Audit `convoy.fahrt_geloescht`.
- Produces: `async daten_laden(db, convoy_id) -> FahrtDaten` (Punkte nach Fahrzeug gruppiert, Pläne) in `fahrtaufzeichnung.py` — benutzt von Task 7.
- Produces: WS-Frame `{"type": "fahrt_aufzeichnung", "an": true|false}`.

- [ ] **Step 1: Failing tests:** Planer und Admin → 200 mit Daten; Beobachter → 403; Fahrer-Link-Token/Share-Token an `…/fahrt` → 401/404; DELETE als Planer → 403, als Admin → 204 + Audit; gelöschtes Fahrzeug → Eintrag mit `vehicle_id: null`, Name und Farbe aus der Zeile; Löschfrist: Org mit 7 Tagen, letzter Punkt vor 8 Tagen → `purge_fahrten` löscht Punkte und Pläne; Konvoi mit erstem Punkt vor 100 Tagen und letztem vor 1 Tag bei 90 Tagen → bleibt; `TrackPublic` enthält `fahrt_aufzeichnen`; Umschalten sendet den Frame an eine Verbindung mit Kennung, nicht an eine ohne (Muster aus `test_fahrzeug_belegung_kanal.py`); PUT Löschfrist 6 → 422, 30 → 200.
- [ ] **Step 2:** FAIL. **Step 3:** Implementieren (`get_org_context` + `get_convoy_access(require="write")`, Org-Prüfung wie `update_convoy`). **Step 4:** PASS, `ruff check app/`.
- [ ] **Step 5:** Commit `Fahrtaufzeichnung: API, Hinweis an Fahrer, Löschfrist`.

### Task 7: GPX und PDF-Fahrtbericht

**Files:**
- Modify: `backend/app/services/export.py` (`build_fahrt_gpx`)
- Modify: `backend/app/services/static_map.py` (`render_route_map(..., extra_lines: list[tuple[list[tuple[float,float]], tuple[int,int,int]]] = ())`, Route bleibt erste Linie; `fit_view` bezieht alle Linien ein)
- Create: `backend/app/services/fahrtbericht.py` (`generate_fahrtbericht(...) -> bytes`, fpdf2 mit `_PDF`/DejaVu aus `pdf.py`)
- Modify: `backend/app/api/routes/fahrt.py` (`GET …/export/fahrt.gpx`, `GET …/export/fahrtbericht.pdf`, Rechte wie GET `…/fahrt`)
- Test: `backend/tests/test_fahrtaufzeichnung_export.py`, `backend/tests/test_roadbook.py` (static_map mit Zusatzlinien)

**Interfaces:**
- Consumes: `daten_laden`, Auswertung aus Task 5.
- Produces: `build_fahrt_gpx(convoy_name: str, plaene: list[Plan], fahrzeuge: list[tuple[str, list[Punkt]]]) -> str` — je Plan-Fassung ein `<trk>` „Geplant" bzw. „Geplant (ab HH:MM)", je Fahrzeug ein `<trk>` mit Namen, je Lücke ein neues Segment, Punkte mit `time`; Wegpunkte des ersten Plans als `<wpt>`.
- Produces: `generate_fahrtbericht(convoy, org_name: str, daten, auswertung, map_jpeg: bytes|None, export_zeit: datetime) -> bytes`.
- PDF-Inhalt (Reihenfolge): Kopf (Konvoi, Organisation, Zeitraum erster–letzter Punkt, Exportzeit), Karte, Umplanungen mit Zeit, Tabelle je Fahrzeug (erste/letzte Position als Zeit, Strecke gefahren km, geplant km, Fahrzeit), Halte, Abweichungen, Lücken („keine Daten"), Hinweise. Ohne Plan: „keine geplante Route zur Fahrt".

- [ ] **Step 1: Failing tests:** GPX parst mit `gpxpy.parse`, Tracks „Geplant" + je Fahrzeug, jeder Punkt mit `time`, Lücke = zwei Segmente; PDF-Bytes beginnen mit `%PDF`, Text (per `pypdf` oder wie in `test_marschbefehl_fwdv.py` extrahiert) enthält Fahrzeugnamen, „Abweichungen", den Funkloch-Hinweis nur bei Telefonpunkten (nur Tracker → nicht enthalten); PDF entsteht mit `fetch`, der `None` liefert (Kachelserver aus) — `static_map` in Tests über den vorhandenen Ausschalter wie im Roadbook-Test; ohne Punkte → 404 „Noch keine Fahrt aufgezeichnet"; Beobachter → 403.
- [ ] **Step 2:** FAIL. **Step 3:** Implementieren, PDF im Executor wie `export_roadbook`. **Step 4:** PASS.
- [ ] **Step 5:** Commit `Fahrtaufzeichnung: GPX und PDF-Fahrtbericht`.

### Task 8: Frontend — Schalter, Hinweis, Kartenebene, Exporte, Löschfrist

**Files:**
- Modify: `frontend/src/lib/api/index.ts` (`fahrt(id)`, `fahrtLoeschen(id)`, `fahrtEinstellung()`, `fahrtEinstellungSetzen(tage)`, Typen)
- Create: `frontend/src/lib/fahrt/ebene.ts` (rein: `zuFeatureCollection(antwort, livePunkte?) -> FeatureCollection`, Linie je Fahrzeug, bei Lücke > 600 s getrennt — MultiLineString)
- Modify: `frontend/src/lib/components/MapView.svelte` (Prop `fahrtGeojson?: FeatureCollection | null`, Quelle + Linienebene über der Route, Farbe aus `properties.farbe`, gestrichelt, Breite 3; Muster wie `flowGeojson`)
- Modify: `frontend/src/routes/o/[slug]/plan/+page.svelte` (Schalter „Fahrt aufzeichnen" bei den Konvoi-Einstellungen, nur für Rollen `admin`/`planer`; Knopf „Gefahrene Strecke" an der Karte, nur wenn Aufzeichnung an oder Punkte vorhanden; Exporte „Fahrt (GPX)" und „Fahrtbericht (PDF)" neben dem Roadbook inkl. Kontextmenü; „Aufzeichnung löschen" nur `admin`, mit Bestätigung)
- Modify: `frontend/src/routes/o/[slug]/tracking/[convoy_id]/+page.svelte` (Hinweiszeile; Ebene im „⋯"-Menü nur für `admin`/`planer`; Live-Positionen hängen an die geladene Linie an; Frame `fahrt_aufzeichnung` setzt den Hinweis)
- Modify: `frontend/src/routes/track/[slug]/+page.svelte` (Hinweiszeile aus `fahrt_aufzeichnen` und dem Frame; keine Ebene)
- Modify: `frontend/src/routes/o/[slug]/admin/+page.svelte` (Löschfrist in einer klappbaren Karte im passenden Reiter, `use:klappbar`)
- Test: `frontend/e2e/fahrtaufzeichnung.spec.ts`

**Interfaces:**
- Consumes: API aus Task 6/7.

- [ ] **Step 1: Failing E2E** (Hülle/Mocks wie in `tracker-hat-vorrang.spec.ts`, `mockTrack`):
  - Fahrer-Link mit `fahrt_aufzeichnen: true` zeigt „Fahrt wird aufgezeichnet"; mit false nicht; nach WS-Frame `{type:"fahrt_aufzeichnung", an:true}` erscheint er ohne Neuladen.
  - Planung als Planer: Schalter schickt `PATCH …` mit `{fahrt_aufzeichnen: true}` (am abgefangenen Körper geprüft); als Beobachter kein Schalter.
  - „Gefahrene Strecke" an → `GET …/fahrt` wird abgefragt und die Ebene hat Features (über `map.getSource`); aus → keine Abfrage.
  - Export-Knöpfe rufen `…/export/fahrt.gpx` bzw. `…/export/fahrtbericht.pdf`.
  - Org-Admin: Löschfrist 30 speichern schickt `PUT …/fahrtaufzeichnung` mit `{aufbewahrung_tage: 30}`.
- [ ] **Step 2:** `cd frontend && npx playwright test e2e/fahrtaufzeichnung.spec.ts` → FAIL.
- [ ] **Step 3:** Implementieren. Am Telefon: Ebene im „⋯"-Menü der Tracking-Ansicht (`kartenKnoepfeOffen`), Hinweiszeile darf Kartenknöpfe nicht verdecken (bestehende `*-am-telefon.spec.ts` laufen lassen).
- [ ] **Step 4:** `npm run check` und `npx playwright test e2e/fahrtaufzeichnung.spec.ts e2e/tracking-am-telefon.spec.ts e2e/fahrer-link-am-telefon.spec.ts e2e/planung-am-telefon.spec.ts e2e/kontextmenue-planung-und-admin.spec.ts` PASS.
- [ ] **Step 5:** Commit `Fahrtaufzeichnung: Schalter, Hinweis, Kartenebene, Exporte`.

### Task 9: Doku und Gesamtprüfung

**Files:**
- Modify: `wiki/Konvoi-Planung.md` (Abschnitt „Gefahrene Strecke aufzeichnen": Schalter, Ebene, GPX, Fahrtbericht, Löschen), `wiki/Live-Tracking.md` (Hinweis beim Fahrer, Ebene, Begleit-App zeigt ihn erst nach ihrem Update), `wiki/Sicherheit-und-Datenschutz.md` (was, wie lange, wer sieht es)
- Modify: `CLAUDE.md` (Abschnitt „Fahrtaufzeichnung" unter „Deployment"-Kapiteln neben „Aktionsseite": vier Schreibstellen rufen **zwei** Aufzeichner, Plan zur Fahrt, Rechte, Löschfrist, Tests)
- Modify: `.env.example` nur falls eine Instanzvariable entsteht (der Plan sieht keine vor)

- [ ] **Step 1:** Doku schreiben.
- [ ] **Step 2:** `cd backend && ruff check app/ && pytest tests/` (volle Suite, mit `DATABASE_URL`), `cd frontend && npm run check` — alles grün.
- [ ] **Step 3:** Commit `Fahrtaufzeichnung: Doku`.
- [ ] **Step 4:** Folge-Aufgabe vormerken (nicht hier umsetzen): Hinweis „Fahrt wird aufgezeichnet" in der Begleit-App (Repo Convoyplan-Companion, `packages/track-api`: Feld `fahrt_aufzeichnen` und Frame `fahrt_aufzeichnung`).
