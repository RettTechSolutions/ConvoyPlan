# Konvoi teilen: Umsetzungsplan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ein Konvoi lässt sich unterwegs oder nachträglich in zwei Gruppen teilen; der alte Fahrer-Link gilt für alle weiter.

**Architecture:** Eine Gruppe ist ein Unterkonvoi mit `geteilt_at`. `services/gruppen.py` beantwortet zwei Fragen: Welcher Stamm
gehört zu einem Konvoi (synchron, aus dem Speicher), und in welchem Konvoi der Familie steht ein Fahrzeug heute (Datenbank, je
Frame). Belegung, Quittungen, Tracker-Vorrang und „GPS zurückgesetzt“ werden unter dem **Stamm** geführt. So muss beim Teilen nichts
davon umziehen, nur die WebSocket wechselt den Raum.

**Tech Stack:** FastAPI, SQLAlchemy async, PostGIS, Alembic, SvelteKit, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-28-konvoi-teilen-design.md`

## Global Constraints

- Familie = Stamm + Konvois mit `parent_convoy_id = Stamm` **und** `geteilt_at IS NOT NULL`. Andere Unterkonvois gehören nie dazu.
- Ein Fahrzeug steht in höchstens einem Konvoi der Familie.
- Neue Frames nur an Verbindungen mit Gerätekennung. Clients ohne Kennung werden nie abgewiesen.
- Rechte: Teilen und Verschieben `admin`/`planer`; Aktionsseite nur Org-Admin.
- Kein neues Feld in der Positivliste der Aktionsseite.
- Kein MCP-Werkzeug. Audit: `convoy.geteilt`, `convoy.fahrzeug_verschoben`.
- Schritt 1 (Tasks 1–6) geht nur zusammen hinaus. Bis Task 8 lehnt `_konvois_setzen` eine Gruppe ab, deren Stamm auf derselben Seite steht.
- Oberfläche und Meldungen auf Deutsch. Vor jedem Commit `ruff check app/` (0.15.0) bzw. `npm run check`.

## Abweichungen von der Spec

- **Schlüssel für Parkplätze ist immer der des Stamms**, auch nach dem Teilen. Treffen sich beide Gruppen wieder, verriete ein zweiter
  Versatz den Ort. Nur die Route wechselt mit dem Umzug.
- **Kein Zwischenspeicher der Zuordnung.** Jeder Frame liest ohnehin die Zeile des Fahrzeugs; eine Abfrage mehr ersetzt `bekannt`.
  Prozesslokal ist nur die Tabelle Gruppe → Stamm.

## Review Focus

1. Zwei Geräte an einem Fahrzeug, geteilt wird dazwischen: Halter und Reserve bleiben, was sie waren. (Task 4)
2. Position trifft genau während des Teilens ein: genau eine Zeile, in der Gruppe. (Task 3)
3. Server startet nach dem Teilen neu, der Fahrer verbindet sich über den alten Link: Er landet in der Gruppe. (Task 4)
4. Zweimal auf „Teilen“ geklickt: eine Gruppe, der zweite Aufruf 409. (Task 2)
5. Kein Fahrzeug der Gruppe hat je gesendet: Teilen geht, kein Wegpunkt ist vorausgewählt. (Task 2)

## Dateien

| Datei | Aufgabe |
|---|---|
| `backend/alembic/versions/0107_konvoi_teilen.py` | `convoys.geteilt_at`, `convoy_vehicles.umgezogen_at` |
| `backend/app/services/gruppen.py` (neu) | Familie: Stamm im Speicher, Zuordnung aus der Datenbank |
| `backend/app/services/konvoi_teilen.py` (neu) | Teilen und Verschieben als Transaktion, Vorauswahl der Wegpunkte |
| `backend/app/api/routes/konvoi_teilen.py` (neu) | Endpunkte |
| `backend/app/services/{belegung,positionsquelle,tracking,alarm_quittung,nahfunk}.py` | Schlüssel unter dem Stamm, Räume |
| `backend/app/api/routes/{track,tracking,geraete,convoys,share_links}.py` | Zuordnung, Umzug, Sperren, Eindeutigkeit |
| `backend/app/services/{aktionsseite,aktionsseite_bilanz,wiederherstellung,wiederherstellung_lauf}.py` | gemeinsame Halte, Eindeutigkeit |
| `frontend/src/lib/components/KonvoiTeilenDialog.svelte` (neu) | Dialog |
| `frontend/src/routes/track/[slug]/+page.svelte`, Tracking-Ansicht, Planung | Gruppe anzeigen und wechseln |

---

### Task 1: Familie

**Files:** Create `0107_konvoi_teilen.py`, `services/gruppen.py`; Modify `models/convoy.py`, `main.py` (`_lifespan`); Test `tests/test_gruppen.py`

**Interfaces — Produces:**
- `Convoy.geteilt_at: datetime | None`, `ConvoyVehicle.umgezogen_at: datetime | None` (beide timestamptz)
- `gruppen.stamm(convoy_id: str) -> str` — synchron, unbekannt = sich selbst
- `gruppen.merken(gruppe: str, stamm: str) -> None`, `gruppen.vergessen(gruppe: str) -> None`, `gruppen.leeren() -> None`
- `async gruppen.laden(db) -> None` — alle Gruppen, beim Start
- `async gruppen.familie(db, convoy_id: UUID) -> list[UUID]` — Stamm zuerst
- `async gruppen.konvoi_des_fahrzeugs(db, convoy_id: UUID, vehicle_id: UUID, *, sperren: bool = False) -> UUID | None` — `sperren` nimmt
  `FOR KEY SHARE` auf die Zeile in `convoy_vehicles`; trägt einen gefundenen Stamm in den Speicher ein

- [ ] **Step 1: Tests schreiben**
  - `test_unbekannter_konvoi_ist_sein_eigener_stamm`: `gruppen.stamm("x") == "x"`
  - `test_familie_nennt_stamm_und_geteilte`: von Stamm und Gruppe aus dieselbe Liste `[stamm, gruppe]`
  - `test_anderer_unterkonvoi_gehoert_nicht_dazu`: `parent_convoy_id` ohne `geteilt_at` → `[stamm]`, und `konvoi_des_fahrzeugs(stamm, fahrzeug_dort) is None`
  - `test_laden_nach_neustart`: `leeren()`, `laden(db)`, dann `stamm(str(gruppe)) == str(stamm)`
- [ ] **Step 2:** `pytest tests/test_gruppen.py -v` → FAIL (Modul fehlt)
- [ ] **Step 3:** Migration, Spalten, `gruppen.py`, `laden` im `_lifespan`
- [ ] **Step 4:** Test → PASS; `alembic upgrade head`, `downgrade -1`, `upgrade head` ohne Fehler
- [ ] **Step 5:** Commit „Konvoi teilen: Familie aus Stamm und Gruppen“

### Task 2: Teilen und Verschieben

**Files:** Create `services/konvoi_teilen.py`, `api/routes/konvoi_teilen.py`; Modify `services/audit.py`, `main.py`, `api/routes/convoys.py`, `api/routes/aktionsseite.py`, `services/wiederherstellung.py`, `wiederherstellung_lauf.py`; Test `tests/test_konvoi_teilen.py`

**Interfaces — Consumes:** Task 1. **Produces:**
- `POST /api/convoys/{id}/teilen/vorschlag` `{vehicle_ids}` → `{wegpunkte: [id]}`
- `POST /api/convoys/{id}/teilen` `{name, ziel: {lat, lon}, vehicle_ids, wegpunkt_ids}` → 201 `{konvoi: ConvoyResponse, hinweise: [str]}`
- `POST /api/convoys/{id}/vehicles/{vid}/verschieben` `{nach}` → `{hinweise}`
- `ConvoyResponse.geteilt_at`
- `konvoi_teilen.gemeinsame_wegpunkte(linie, wegpunkte, positionen) -> list[UUID]` (rein): Wegpunkte, deren Stelle auf der Route vor der
  hintersten Stelle der Positionen liegt; Position weiter als 10 km neben der Route: ihre letzte Stelle auf der Route aus dem Verlauf, sonst keine

Reihenfolge in der Transaktion: Stamm `FOR NO KEY UPDATE` (mit `FOR UPDATE` wartete ein laufender Frame, der die Fahrzeugzeile hält,
über den Fremdschlüssel von `vehicle_positions` auf den Stamm und das Teilen auf ihn: Deadlock); Zeilen der Fahrzeuge `FOR UPDATE`, sortiert nach ID; Gruppe anlegen; Wegpunkte kopieren;
`convoy_vehicles` per `UPDATE … SET convoy_id` mit `umgezogen_at = now()`; `vehicle_positions` ebenso; Verlauf und Fahrtaufzeichnung per
`INSERT … SELECT … ON CONFLICT DO NOTHING`; `fahrt_plaene` nur, wenn die Gruppe noch keine hat; Marschfolge beider lückenlos. Danach
`gruppen.merken`, `fahrtaufzeichnung.vergessen()`, `positionsverlauf.vergessen()`, Audit.

Kopiert werden alle Spalten von `Convoy` außer `id`, `name`, `end_point`, `ziel_zufahrt_ausnahme`, `share_token`, `created_at`, `parent_convoy_id`,
`geteilt_at`, `auto_aktivieren`. Als **Ausschlussliste**, damit eine neue Spalte von selbst mitkommt.

| Fall | Antwort |
|---|---|
| kein Fahrzeug gewählt oder keines bleibt | 422 |
| Fahrzeug nicht (mehr) im Konvoi | 409 |
| Konvoi `completed` | 409 |
| Konvoi ist selbst Gruppe | 409 |
| Verschieben außerhalb der Familie | 404 |
| Verschieben, einer der beiden `completed` | 409, „erst wieder aktivieren“ |
| einer der Konvois steht auf einer Seite mit freigegebener Bilanz | 409, „erst Bilanz zurücknehmen“ |
| Fahrzeug hinzufügen, das schon in der Familie steht | 409, Verweis auf „Verschieben“ |
| Stamm löschen, Gruppe `active`/`running` oder auf einer Aktionsseite | 409 mit Grund |
| Gruppe und ihr Stamm auf derselben Aktionsseite (`_konvois_setzen`, bis Task 8) | 409 |
| Ziel oder Start außerhalb des Kartengebiets | wie `_gebiet_pruefen` |

- [ ] **Step 1: Tests schreiben** — je Zeile der Tabelle einer, dazu:
  - `test_alles_zieht_mit`: Status, Ist-Stärke, Betriebsstoff, Quittung, Position stehen in der Gruppe, im Stamm nicht mehr; Verlauf und `fahrt_punkte` in beiden gleich viele
  - `test_marschfolge_lueckenlos`: Positionen in beiden `0..n-1`; ging der Spitzenführer, steht ein Hinweis
  - `test_marschbefehl_und_zeiten_kommen_mit`: `lage`, `aktiv_seit`, `start_time`, `fahrt_aufzeichnen` gleich; `share_token` verschieden
  - `test_wegpunkte_kopiert_nicht_verschoben`
  - `test_ohne_position_nichts_vorausgewaehlt`; `test_vorauswahl_nachtraeglich` (Fahrzeug 60 km neben der Route → Wegpunkte bis zum Abzweig)
  - `test_doppelter_klick`: zwei gleichzeitige Aufrufe → `[201, 409]`, eine Gruppe
  - `test_zurueckschieben`: danach Stamm wie vorher, neue Punkte aus der Gruppenzeit im Stamm-Verlauf
  - `test_wiederherstellen_laesst_doppelte_zuordnung_aus`: Hinweis statt zweiter Zeile
  - `test_abgelaufener_plan_402`, `test_beobachter_403`
- [ ] **Step 2:** → FAIL
- [ ] **Step 3:** Umsetzen
- [ ] **Step 4:** Tests und `pytest tests/test_wiederherstellung*.py tests/test_fahrtaufzeichnung*.py` → PASS
- [ ] **Step 5:** Commit „Konvoi teilen und Fahrzeuge verschieben“

### Task 3: Jede Schreibstelle bucht in die richtige Gruppe

**Files:** Modify `routes/track.py`, `routes/tracking.py`, `routes/geraete.py`; Test `tests/test_konvoi_teilen_kanal.py`

**Interfaces — Consumes:** `gruppen.konvoi_des_fahrzeugs(..., sperren=True)`.

Alle Stellen, die für ein Fahrzeug schreiben (Position, Status, Stärke, Betriebsstoff; Fahrer-Link, WebSocket und REST der Tracking-Ansicht),
bestimmen den Konvoi **in derselben Transaktion** mit `sperren=True` und schreiben und senden dorthin. Der Tracker sperrt in `_laufende_konvois`
ebenso (`with_for_update(read=True, key_share=True, of=ConvoyVehicle)`). `UPDATE` des Primärschlüssels beim Teilen wartet dann auf laufende Frames und
umgekehrt. Wer gewartet hat, findet nichts mehr, denn seine Familie stammt von vor dem Teilen: `konvoi_des_fahrzeugs` liest sie bei
`None` einmal neu und fragt noch einmal, ebenso der Tracker. Fahrzeug in keiner Gruppe: wie bisher, REST-Position jetzt 404. Die angemeldeten Wege prüfen `get_convoy_access` für den **Ziel**-Konvoi.

- [ ] **Step 1: Tests schreiben**
  - `test_position_ueber_alten_link_landet_in_der_gruppe`: Zeile in der Gruppe, keine im Stamm, Broadcast nur im Raum der Gruppe
  - derselbe Test für Status, Stärke, Betriebsstoff (parametrisiert), REST und angemeldeten WebSocket, Tracker-Bündel
  - `test_position_waehrend_des_teilens`: Transaktion des Teilens offen halten, Position schicken, committen → genau eine Zeile, in der Gruppe
  - `test_client_ohne_kennung_sendet_weiter`
  - `test_fahrzeug_eines_anderen_unterkonvois_bleibt_unerreichbar`: Quittung `vehicle-not-in-convoy`
- [ ] **Step 2:** → FAIL
- [ ] **Step 3:** Umsetzen; `bekannt` in `track_ws` entfällt
- [ ] **Step 4:** dazu `tests/test_positionsverlauf.py`, `test_track_ws_ack.py`, `test_tracker_geraete.py` → PASS
- [ ] **Step 5:** Commit „Meldungen folgen dem Fahrzeug in seine Gruppe“

### Task 4: Verbindung, Belegung, Quittung

**Files:** Modify `services/tracking.py`, `belegung.py`, `positionsquelle.py`, `anwesenheit.py`, `routes/track.py`, `tracking.py`, `share_links.py`; Test `tests/test_konvoi_teilen_kanal.py`, `tests/test_fahrzeug_belegung.py`

**Interfaces — Produces:**
- `TrackingManager.connect(convoy_id, ws, mit_kennung=False, link: str | None = None)`
- `TrackingManager.umziehen(ws, von: str, nach: str) -> None` (behält Kennung und Link)
- `async TrackingManager.link_trennen(slug: str) -> None` — schließt mit 4403, über alle Räume
- `async TrackingManager.broadcast_familie(convoy_id, data)` — nur mit Kennung, alle Räume des Stamms
- Frame `{"type": "gruppe", "vehicle_id", "gruppe": {"id", "name"}}`; `HELLO.features` + `"gruppen"`

`Belegungen` und `Positionsquellen` bekommen `stamm: Callable[[str], str]` im Konstruktor (Vorgabe Identität, global `gruppen.stamm`) und wenden es
auf jede `convoy_id` an; ebenso `_cleared` und `_acks`. `belegung._melden` sendet über `broadcast_familie`.

Umzug im Handler: Weicht der Konvoi des Fahrzeugs vom Raum ab, dann `umziehen`, `fahrer_links.getrennt/verbunden`, Frame `gruppe`, `stand_senden`,
`_fahrt_stand_senden`, **danach** der Frame selbst. `alarm_quittieren` löst keinen Umzug aus. Teilen und Verschieben senden zusätzlich
`{"type": "gruppen_geaendert"}` an die Familie; Clients laden darauf neu.

- [ ] **Step 1: Tests schreiben**
  - `test_verbindung_zieht_um_und_hoert_nur_noch_die_gruppe`
  - `test_belegung_ueberlebt_das_teilen`: fremdes Gerät bekommt weiter `belegung_abgelehnt`
  - `test_halter_und_reserve_bleiben`: Erstgerät schreibt, Zweitgerät `position_abgelehnt` mit `grund: zweitgeraet`
  - `test_wiederholte_meldung_nach_dem_teilen`: gleiche `client_id` vor und nach → ein Alarm, dieselbe Quittung; auch über `/api/geraete/meldungen`
  - `test_belegt_gilt_ueber_die_familie`: Anfangsstand am Stamm nennt das belegte Fahrzeug der Gruppe
  - `test_neustart_nach_dem_teilen`: Speicher geleert, `gruppen.laden`, `belegen` über den alten Link → Raum der Gruppe
  - `test_gesperrter_link_trennt_auch_in_der_gruppe`: andere Verbindung im Raum der Gruppe bleibt offen
  - `test_lese_link_bleibt_beim_stamm`
  - `test_updater_zaehlt_das_geraet_einmal`
- [ ] **Step 2:** → FAIL
- [ ] **Step 3:** Umsetzen
- [ ] **Step 4:** dazu `test_fahrzeug_belegung*.py`, `test_positionsquelle.py`, `test_nahfunk.py`, `test_alarm_quittung.py`, `test_update_bei_fahrer_links.py` → PASS
- [ ] **Step 5:** Commit „Fahrer-Link: Verbindung zieht mit in die Gruppe“

### Task 5: Nutzlast des Fahrer-Links

**Files:** Modify `schemas/share_link.py` (`TrackPublic`), `routes/track.py`, `routes/geraete.py` (`baken`); Test `tests/test_konvoi_teilen_link.py`

**Interfaces — Produces:** `GET /api/track/{slug}?fahrzeug=<uuid>` und `/ueberfahrten?fahrzeug=<uuid>`; `TrackVehicle.gruppe: {id, name} | None`
(`None`, wenn nie geteilt); `TrackPublic.gruppe: {id, name} | None`.

Nur bei `scope = driver`: `vehicles` nennt die ganze Familie, die des gezeigten Konvois zuerst. Fremde Einträge tragen `vehicle_status = "planned"` und
`None` in Alarm, Quittung, Stärke, Betriebsstoff. `positions`, Route, Wegpunkte, Name nur vom gezeigten Konvoi. Unbekanntes `fahrzeug`: wie ohne.

- [ ] **Step 1: Tests schreiben**
  - `test_alte_app_findet_ihr_fahrzeug`: ohne Parameter stehen alle Fahrzeuge da, Name und Route sind die des Stamms
  - `test_mit_fahrzeug_kommt_die_gruppe`
  - `test_andere_gruppe_nur_zur_auswahl`: kein `alarm_ts`, keine Position
  - `test_lese_link_nennt_nur_den_stamm`
  - `test_passwort_gilt_auch_mit_fahrzeug`: ohne Token `TrackGate`, 401 bei `/ueberfahrten`
  - `test_ungeteilter_konvoi_unveraendert`: Antwort gleich bis auf `gruppe: null`
  - `test_baken_nennen_alle`
- [ ] **Step 2–4:** FAIL, umsetzen, PASS
- [ ] **Step 5:** Commit „Fahrer-Link liefert die Gruppe des Fahrzeugs“

### Task 6: Dialog und Fahrer-Link im Browser

**Files:** Create `KonvoiTeilenDialog.svelte`; Modify `lib/api/index.ts`, `routes/o/[slug]/plan/+page.svelte`, `routes/track/[slug]/+page.svelte`, `routes/track/[slug]/karte/+page.svelte`; Test `frontend/e2e/konvoi-teilen.spec.ts`, `fahrer-link-gruppe.spec.ts`

Dialog wie in der Spec skizziert, ohne den Block Aktionsseite. Nach 201 `calculateRoute` für die Gruppe, dann diese auswählen; scheitert die Route,
bleibt die Gruppe und die übliche Meldung erscheint. Knopf und Kontextmenü rufen dieselbe Funktion. „In andere Gruppe verschieben“ am Fahrzeug.

Fahrer-Link: Auswahl nach Gruppen gegliedert, sobald `gruppe` gesetzt ist. Auf `gruppe` und `gruppen_geaendert` neu laden mit `?fahrzeug=`; GPS läuft weiter.
Hinweis „Du fährst jetzt in ‚<Name>‘“. Marschfolge, Restroute, „an Bord“, Funkstille und Alarme rechnen nur mit Fahrzeugen des gezeigten Konvois.
Die App-Karte schickt ihr `?fahrzeug=` mit und sendet weiter nichts.

- [ ] **Step 1: Specs schreiben**
  - `teilt den Konvoi`: abgefangener Körper hat genau `name, ziel, vehicle_ids, wegpunkt_ids`; danach `calculateRoute` der Gruppe
  - `Knopf fehlt bei completed und bei nur einem Fahrzeug`; `Teilen gesperrt, solange kein Fahrzeug bleibt`
  - `GPS läuft über das Teilen hinweg`: Frame `gruppe` → neue Route und Hinweis, nächste Position geht ohne Knopfdruck hinaus
  - `Alarm der anderen Gruppe erscheint nicht`
  - `App-Karte sendet nichts` (vorhandene Zusage, mit Gruppe)
- [ ] **Step 2–4:** FAIL, umsetzen, `npm run check` und die Specs PASS, dazu `planung-am-telefon`, `kontextmenue-planung-und-admin`, `track-karte`
- [ ] **Step 5:** Commit „Planung und Fahrer-Link: Konvoi teilen“

### Task 7: Aktionsseite rechnet mit der Familie

**Files:** Modify `services/aktionsseite.py`, `aktionsseite_bilanz.py`, `aktionsseite_korrektur.py`; Test `tests/test_aktionsseite_teilung.py`

**Interfaces — Produces:**
- `@dataclass Herkunft: strecke: Strecke | None; bis: datetime; andere: list[list[Punkt]]`
- `lage(..., herkunft: Herkunft | None = None)`; `Rahmen.herkunft`; `async _familie(db, convoy_id, stich, jetzt) -> Herkunft | None`

`_schluessel` bekommt immer den Stamm. `andere` sind die Verläufe der übrigen Familie: für Halte (`staende`) ganz, zum Füllen von Löchern je Fahrzeug nur
bis zu dessen `umgezogen_at`; vertreten dürfen sie nie. `bis` ist `umgezogen_at` des Vertreters. Ein Halt mit `ab < bis` wird mit `herkunft.strecke` geparkt,
samt Linienende, Lücke und Beiträgen; jeder spätere mit der eigenen Route. Ohne `herkunft` bleibt jede Rechnung unverändert.

- [ ] **Step 1: Tests schreiben**
  - `test_gemeinsamer_halt_ein_parkplatz`: Parkplatz aus Stamm und Gruppe gleich **und** gleich dem vor dem Teilen
  - `test_halt_nach_dem_abzweig_vor_dem_teilen_bleibt`: nachträglich geteilt, Parkplatz wie vorher gezeigt
  - `test_halt_nach_dem_teilen_auf_eigener_route`
  - `test_foto_am_gemeinsamen_halt_bleibt_am_parkplatz`
  - `test_umgezogene_fuellen_loecher_bis_zum_teilen_und_vertreten_nie`
  - `test_nur_die_gruppe_auf_der_seite`: Halte trotzdem wie vorher
  - `test_fahrt_vom_28_dezember`: IN-WW `angekommen` in Shkodra, die Gruppe `unterwegs`, beide Linien ab dem Start
  - `test_bilanz_jeder_lkw_einmal`: `km_together` = Kilometer × Fahrzeuge je Gruppe
- [ ] **Step 2–4:** FAIL, umsetzen, `pytest tests/test_aktionsseite_*.py` PASS
- [ ] **Step 5:** Commit „Aktionsseite: gemeinsame Halte bleiben an einem Ort“

### Task 8: Gruppe veröffentlichen

**Files:** Modify `routes/aktionsseite.py`, `routes/konvoi_teilen.py`, `KonvoiTeilenDialog.svelte`; Test `tests/test_konvoi_teilen_seite.py`, `frontend/e2e/konvoi-teilen.spec.ts`

**Interfaces — Produces:** optionales Feld im Teilen-Aufruf `aktionsseiten: [{tracker_id, display_name, destination_label, color}]`; `GET …/teilen/seiten` (nur Admin).

- [ ] **Step 1: Tests schreiben**
  - `test_admin_teilt_und_veroeffentlicht`: neue Zeile an der Seite mit Zielpunkt aus dem Dialog, Beiträge und Telegram des Stamms unberührt
  - `test_planer_403_mit_seite_201_ohne`
  - `test_elfter_konvoi_409_und_nichts_geteilt`; `test_freigegebene_bilanz_409`
  - E2E: Planer sieht den Hinweis statt des Blocks; beim Admin ist der Haken bei aktiver Seite gesetzt
- [ ] **Step 2–4:** FAIL, umsetzen (alles in der Transaktion aus Task 2), Sperre aus den Global Constraints entfernen, PASS
- [ ] **Step 5:** Commit „Geteilte Gruppe auf der Aktionsseite“

### Task 9: Tracking-Ansicht

**Files:** Modify Tracking-Ansicht samt `livePositions`-Store; Test `frontend/e2e/tracking-gruppen.spec.ts`

Umschalter zwischen Stamm und Gruppen. Der Punkt für einen offenen Alarm kommt aus der Konvoiliste, alle 15 s abgefragt, nicht aus dem Live-Kanal. Wer sendet,
wechselt auf `gruppe` von selbst; wer zusieht, bleibt.

- [ ] **Step 1: Specs schreiben**: `wechselt zur Gruppe und zurück`, `Punkt bei offenem Alarm nebenan, weg nach Quittung`, `sendendes Gerät wechselt mit`, `Zuschauer bleibt`
- [ ] **Step 2–4:** FAIL, umsetzen, PASS samt `tracking-am-telefon.spec.ts`
- [ ] **Step 5:** Commit „Tracking-Ansicht: zwischen Gruppen wechseln“

### Task 10: Dokumentation

**Files:** Modify `CLAUDE.md`, `CHANGELOG.md`, `wiki/Konvoi-Planung.md`, `Live-Tracking.md`, `Aktionsseite.md`, `API-Dokumentation.md`, `docs/tracking-app-plan.md`, `docs/superpowers/plans/2026-12-01-skalierung-mehrere-server.md` (Tabelle B: `gruppen`)

- [ ] **Step 1:** Wiki: teilen, nachträglich teilen, zurückschieben, was alte Apps zeigen, wer veröffentlichen darf
- [ ] **Step 2:** `docs/tracking-app-plan.md`: Frames `gruppe`, `gruppen_geaendert`, Merkmal `gruppen`, `?fahrzeug=` als Vertrag für die Begleit-App
- [ ] **Step 3:** ganze Suiten: `pytest tests/`, `npm run check`, `npm run test:e2e -- --trace off` → grün
- [ ] **Step 4:** Commit „Doku: Konvoi teilen“

## Danach

Folge-PR in der Begleit-App (eigenes Repo, eigener Plan) nach dem Vertrag aus Task 10.
