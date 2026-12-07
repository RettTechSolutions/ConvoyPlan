# Sicherung — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Org-Admins holen gestern gelöschte Konvois und Fahrzeuge aus nächtlichen Wiederherstellungspunkten zurück; der Superadmin sieht und startet das Instanz-Backup im Portal.

**Architecture:** Teil 1 (Tasks 1–5): Wiederherstellungspunkte als gzip-JSON in einer neuen Tabelle, erzeugt von einer Backend-Schleife unter Advisory-Lock; reine Regeln (`wiederherstellung.py`) getrennt von der Ausführung (`wiederherstellung_lauf.py`). Teil 2 (Tasks 6–10): `backup.sh` schreibt Index und Status an die Wurzel von `BACKUP_DIR`; der Updater (root, Docker-Socket) startet es per Trigger-Datei und spiegelt den Stand nach `/update_status/sicherung.json`, das Backend liest nur diese Datei.

**Tech Stack:** FastAPI, SQLAlchemy async, Alembic, GeoAlchemy2/shapely, pytest (asyncio), SvelteKit 5 (Runes), Playwright, Bash (busybox im Updater).

**Spec:** `docs/superpowers/specs/2026-12-07-sicherung-design.md`

## Abweichungen vom Spec (aus dem Code, beim Planen entschieden)

1. **Das Backend bindet `BACKUP_DIR` nicht ein.** Der Installer legt es mit `chmod 700` an (root), das Backend läuft als Nicht-root und könnte nichts lesen. Stattdessen spiegelt der Updater (root) den Index nach `/update_status/sicherung.json`. Weniger Compose-Änderung, ein Mount weniger.
2. **Statusdateien liegen an der Wurzel von `BACKUP_DIR`** (`sicherungen.json`, `letzter-lauf.json`, `.laeuft`), nicht nur im Ordner der Sicherung — die Ordner sind 700.
3. **Löschen alter Punkte läuft in der Backend-Schleife**, nicht im `retention`-Container: dessen Umgebung steht als feste Liste in der Compose-Datei, die erst mit dem nächsten Release kommt.
4. **Kein Update während eines Backups:** Der Updater stellt ein Deploy zurück, solange `.laeuft` liegt (Deckel `BACKUP_HOLD_MAX` = 2 h) — sonst tauschte ein Auto-Update den DB-Container mitten im `pg_dump`.

## Global Constraints

- Migration `0088`, Tabelle `org_wiederherstellungspunkte`.
- `RETENTION_WIEDERHERSTELLUNG_DAYS` Standard 14; der jüngste Punkt einer Organisation wird nie gelöscht.
- Nächtlicher Lauf ab 02:30 Ortszeit des Servers (`Europe/Berlin`), einmal je Kalendertag.
- `MANUELL_JE_TAG = 5` manuelle Punkte je Organisation und Kalendertag.
- `FORMAT = "convoyplan-wiederherstellung"`, `FORMAT_VERSION = 1`.
- Inhalt: Tabellen `convoys`, `waypoints`, `routes`, `convoy_vehicles`, `vehicles` — alle Spalten.
- Wiederhergestellt wird nur, was heute (per ID) fehlt; nichts Bestehendes wird geändert. Ausnahme: neue `convoy_vehicles`-Zeilen für ein zurückkommendes Fahrzeug in heute existierenden Konvois mit `status == "planning"`, ans Ende der Marschfolge.
- Nur Rolle `admin` der Organisation; Demo-Organisationen haben keine Punkte; nicht über MCP.
- Audit: `org.wiederhergestellt`, `org.wiederherstellungspunkt_angelegt`.
- Kein Download und kein Restore der Instanz im Portal. Zeitplan bleibt beim systemd-Timer.
- Trigger-Datei `/update_status/backup-trigger`, Protokoll `/update_status/backup.log`, Spiegel `/update_status/sicherung.json`.
- Portal-Warnung, wenn das letzte Backup scheiterte oder die letzte erfolgreiche Sicherung älter als 48 h ist.
- Texte deutsch, Umlaute im UI echt.

## Review Focus

1. **Konvoi und eines seiner Fahrzeuge gelöscht, beide zusammen zurückgeholt** → Zuordnung samt alter `position` steht wieder da (Task 2 `test_konvoi_und_fahrzeug_zusammen`, Task 3 durch die DB).
2. **Punkt von vor einer Migration** (Spalte fehlt im Punkt / Spalte im Punkt gibt es nicht mehr) → Wiederherstellung klappt, Standardwert bzw. ignoriert (Task 2 `test_schemaabweichung`).
3. **Zwei Admins stellen gleichzeitig dasselbe wieder her** → einer gewinnt, der andere bekommt 409, kein 500 aus der Unique-Verletzung (Task 3 `test_doppelt_wiederherstellen`).
4. **Auto-Update fällt in einen laufenden Backup** → Deploy wartet (Task 7 Fall 4).
5. **`backup.sh` bricht mitten im Dump ab** → `letzter-lauf.json` sagt `fehler`, `.laeuft` ist weg, Portal zeigt Fehler statt „läuft“ für immer (Task 6 Fall 2, Task 9 `test_veraltetes_laeuft`).

---

## Teil 1: Wiederherstellungspunkte

### Task 1: Tabelle, Modell, Punkt anlegen

**Files:**
- Create: `backend/alembic/versions/0088_wiederherstellungspunkte.py`
- Create: `backend/app/models/wiederherstellungspunkt.py` (in `app/models/__init__.py` registrieren)
- Create: `backend/app/services/wiederherstellung.py` (nur Teil „Punkt bauen“; Task 2 ergänzt)
- Modify: `backend/app/config.py` (`retention_wiederherstellung_days: int = 14`)
- Modify: `backend/app/services/org_export.py` (`"org_wiederherstellungspunkte"` in `NICHT_EXPORTIERT`)
- Test: `backend/tests/test_wiederherstellung.py`

**Interfaces:**
- Produces:
  - Modell `Wiederherstellungspunkt` mit Spalten aus dem Spec (`id`, `organization_id` FK CASCADE + Index, `erstellt_at`, `geprueft_at`, `anlass`, `format_version`, `alembic_rev`, `inhalt_sha256`, `groesse_bytes`, `daten: bytes`, `anzahl_konvois`, `anzahl_fahrzeuge`, `erstellt_von` FK users SET NULL).
  - `wiederherstellung.TABELLEN: tuple[type, ...] = (Convoy, Waypoint, Route, ConvoyVehicle, Vehicle)`
  - `async def stand_lesen(db, org_id) -> dict` — `{"format", "version", "alembic_rev", "<tabelle>": [zeile, ...]}`; Zeilen über `org_export.zeile`; Fahrzeuge der Org (`Vehicle.org_id == org_id`), Konvois `organization_id == org_id`, abhängige Zeilen über die Konvoi-IDs. Listen nach `id` (bzw. Primärschlüssel) sortiert, damit der Hash stabil ist.
  - `def packen(stand: dict) -> tuple[bytes, str]` — gzip(JSON, `sort_keys=True`, `mtime=0`) und SHA-256 über das **ungepackte** JSON.
  - `def entpacken(daten: bytes) -> dict`
  - `async def punkt_anlegen(db, org, *, anlass: str, von: User | None) -> tuple[Wiederherstellungspunkt, bool]` — `bool` = neu angelegt; gleicher Hash wie jüngster Punkt → nur `geprueft_at = now`, kein neuer.
  - `async def alte_loeschen(db, *, tage: int) -> int` — löscht Punkte älter als `tage`, außer dem jüngsten je Organisation.

- [ ] **Step 1: Tests schreiben** (Muster wie `tests/test_org_export.py`: `reset_db_engine`-Fixture, Org mit Admin, zwei Konvois mit Wegpunkten, Route, Fahrzeugen)
  - `test_punkt_enthaelt_konvois_und_fahrzeuge`: `entpacken(p.daten)` hat beide Konvois, ihre Wegpunkte, Route, `convoy_vehicles`, Fahrzeuge; `p.anzahl_konvois == 2`.
  - `test_fremde_org_nicht_im_punkt`: Konvoi einer zweiten Org fehlt.
  - `test_unveraendert_kein_neuer_punkt`: zweimal `punkt_anlegen` → zweites Ergebnis `neu is False`, Anzahl Zeilen 1, `geprueft_at` gerückt.
  - `test_juengster_punkt_bleibt`: drei Punkte mit `erstellt_at` vor 30/20/16 Tagen → `alte_loeschen(tage=14)` lässt genau den von vor 16 Tagen.
  - `test_punkte_nicht_im_export`: `"org_wiederherstellungspunkte" in org_export.NICHT_EXPORTIERT`.
- [ ] **Step 2:** `pytest tests/test_wiederherstellung.py -v` → FAIL (Import).
- [ ] **Step 3:** Migration (`down_revision` = Kopf `0087`), Modell, Funktionen oben.
- [ ] **Step 4:** `pytest tests/test_wiederherstellung.py -v` → PASS; `ruff check app/`.
- [ ] **Step 5:** Commit `feat(wiederherstellung): Punkte je Organisation anlegen`.

### Task 2: Regeln — was fehlt, was zurückkommt (ohne Datenbank)

**Files:**
- Modify: `backend/app/services/wiederherstellung.py`
- Test: `backend/tests/test_wiederherstellung.py` (Klasse `TestRegeln`, reine Dicts)

**Interfaces:**
- Consumes: Stand-Dict aus Task 1.
- Produces:
  - `@dataclass Heute`: `konvoi_ids: set[uuid.UUID]`, `fahrzeug_ids: set[uuid.UUID]`, `konvoi_status: dict[uuid.UUID, str]`, `naechste_position: dict[uuid.UUID, int]` (max(position)+1 je heutigem Konvoi), `nutzer_ids: set[uuid.UUID]`.
  - `@dataclass Fehlend`: `konvois: list[dict]` (je `id`, `name`, `wegpunkte`, `fahrzeuge`, `unterkonvois_heute: list[str]`), `fahrzeuge: list[dict]` (je `id`, `name`, `war_in: list[{"id","name","wird_eingeplant": bool,"grund": str|None}]`).
  - `def fehlend(stand: dict, heute: Heute) -> Fehlend`
  - `@dataclass Plan`: `zeilen: dict[str, list[dict]]` (je Tabelle, in Einfügereihenfolge `convoys, routes, waypoints, vehicles, convoy_vehicles`), `hinweise: list[str]`.
  - `class NichtMehrFehlend(Exception)` (enthält die IDs)
  - `def planen(stand: dict, heute: Heute, *, konvois: set[uuid.UUID], fahrzeuge: set[uuid.UUID], admin_id: uuid.UUID) -> Plan` — wirft `NichtMehrFehlend`, wenn eine gewählte ID heute existiert oder nicht im Punkt steht.
  - `def zeile_zurueck(modell: type, daten: dict) -> dict` — Spalten nach Typ zurückwandeln (UUID, DateTime/Date ISO, Geometry GeoJSON → `from_shape(shape(...), srid=4326)`); unbekannte Schlüssel weg; fehlende Spalten weglassen (Server-/Modellstandard greift).
  - `def format_pruefen(stand: dict) -> None` — wirft `ValueError` bei fremdem `format` oder `version != 1`.

- [ ] **Step 1: Tests**
  - `test_fehlend_nur_was_heute_fehlt`: Punkt mit Konvoi A, B; heute nur A → `fehlend.konvois` = [B].
  - `test_konvoi_kommt_mit_abhaengigen`: `planen(konvois={B})` → `zeilen["waypoints"]`, `["routes"]` von B; `convoy_vehicles` von B nur für heute existierende Fahrzeuge; Hinweis nennt ausgelassene.
  - `test_konvoi_und_fahrzeug_zusammen`: B und Fahrzeug F (heute gelöscht, war in B Position 3) → `convoy_vehicles` (B, F) mit `position == 3`.
  - `test_fahrzeug_nur_in_planung_ans_ende`: F war in K1 (`planning`, `naechste_position` 7) und K2 (`running`) → eine Zeile (K1, F, position 7); Hinweis „K2 … nicht wieder eingeplant, Konvoi läuft“; `fehlend` meldet `wird_eingeplant` True/False entsprechend.
  - `test_elternkonvoi_fehlt`: B hat `parent_convoy_id` = gelöschter, nicht gewählter Konvoi → `None`.
  - `test_unterkonvois_bleiben`: gewählter Elternkonvoi, heutiger Unterkonvoi mit `parent_convoy_id None` → keine Zeile für den Unterkonvoi, `unterkonvois_heute` nennt ihn.
  - `test_besitzer_weg`: `owner_id` nicht in `heute.nutzer_ids` → `admin_id`, Hinweis.
  - `test_nicht_mehr_fehlend`: gewählte ID in `heute.konvoi_ids` → `NichtMehrFehlend`.
  - `test_schemaabweichung`: Zeile mit Schlüssel `alte_spalte` und ohne `name` → `zeile_zurueck` ohne beide Schlüssel, kein Fehler.
  - `test_geometrie_hin_und_zurueck`: `zeile(obj)` → `zeile_zurueck` → WKB gleich (über `to_shape(...).equals`).
  - `test_fremdes_format`: `format_pruefen({"format":"x","version":1})` → `ValueError`.
- [ ] **Step 2:** `pytest tests/test_wiederherstellung.py::TestRegeln -v` → FAIL.
- [ ] **Step 3:** Implementieren.
- [ ] **Step 4:** PASS, `ruff`.
- [ ] **Step 5:** Commit `feat(wiederherstellung): Regeln für fehlende Konvois und Fahrzeuge`.

### Task 3: Ausführung in der Datenbank

**Files:**
- Create: `backend/app/services/wiederherstellung_lauf.py`
- Modify: `backend/app/services/audit.py` (`ORG_WIEDERHERGESTELLT = "org.wiederhergestellt"`, `ORG_PUNKT_ANGELEGT = "org.wiederherstellungspunkt_angelegt"`)
- Test: `backend/tests/test_wiederherstellung.py` (Klasse `TestDurchDieDatenbank`)

**Interfaces:**
- Consumes: Task 1 und 2.
- Produces:
  - `async def heute_lesen(db, org_id) -> Heute`
  - `async def fehlend_fuer(db, org, punkt_id) -> Fehlend` — 404 (`LookupError`) bei fremdem/unbekanntem Punkt.
  - `@dataclass Ergebnis`: `konvois: int`, `fahrzeuge: int`, `hinweise: list[str]`
  - `async def wiederherstellen(db, org, punkt_id, *, konvois, fahrzeuge, admin: User, request) -> Ergebnis` — `SELECT … FOR UPDATE` auf die Org-Zeile (serialisiert gleichzeitige Läufe), dann `heute_lesen`, `planen`, Inserts per `insert(Model.__table__)` in Plan-Reihenfolge, Audit, ein Commit. `IntegrityError` → `NichtMehrFehlend`.

- [ ] **Step 1: Tests** (echte DB)
  - `test_geloeschter_konvoi_kommt_identisch_zurueck`: Punkt anlegen, Konvoi über `convoys.delete_convoy` löschen, wiederherstellen → `org_export.zeile` von Konvoi, Wegpunkten, Route gleich wie vorher (bis auf nichts).
  - `test_bestehendes_unberuehrt`: Konvoi A nach dem Punkt umbenannt; B wiederhergestellt → A behält neuen Namen.
  - `test_fahrzeug_zurueck_in_geplanten_konvoi`: Fahrzeug löschen (Zuordnung fällt per Kaskade), wiederherstellen → Zuordnung in `planning`-Konvoi am Ende, nicht im `running`-Konvoi.
  - `test_doppelt_wiederherstellen`: zweimal hintereinander dasselbe → zweiter Aufruf `NichtMehrFehlend`.
  - `test_audit`: Eintrag `org.wiederhergestellt` mit `punkt_id` und Objekt-IDs in `detail`.
- [ ] **Step 2:** FAIL. **Step 3:** Implementieren. **Step 4:** PASS, `ruff`.
- [ ] **Step 5:** Commit `feat(wiederherstellung): gelöschte Objekte in die Datenbank zurückschreiben`.

### Task 4: API und nächtliche Schleife

**Files:**
- Create: `backend/app/api/routes/org_wiederherstellung.py` (`router`, prefix `/org/wiederherstellung`)
- Modify: `backend/app/main.py` (Router unter `/api`, Task `wiederherstellung_lauf.nacht_loop()` im Lifespan wie `abgleich_loop`, beim Herunterfahren abbrechen)
- Modify: `backend/app/services/wiederherstellung_lauf.py` (Schleife)
- Test: `backend/tests/test_wiederherstellung_api.py`

**Interfaces:**
- Consumes: Task 1–3; `get_org_context` (`OrgCtx = (user, org, role)`), Admin-Prüfung wie `org_mcp._require_admin`.
- Produces (JSON):
  - `GET /api/org/wiederherstellung/punkte` → `[{id, erstellt_at, geprueft_at, anlass, erstellt_von_name, anzahl_konvois, anzahl_fahrzeuge, groesse_bytes}]`, neueste zuerst.
  - `POST /api/org/wiederherstellung/punkte` → 201 Punkt; 200 mit `{"unveraendert": true, ...}` bei gleichem Hash; 429 ab dem 6. manuellen am Tag.
  - `GET …/punkte/{id}/fehlend` → `Fehlend` als JSON.
  - `POST …/punkte/{id}/wiederherstellen` Body `{konvois: [uuid], fahrzeuge: [uuid]}` (mind. eins) → `Ergebnis`; 409 bei `NichtMehrFehlend` (`detail.ids`), 409 bei unbekanntem Format.
  - Demo-Org: alle vier 404.
  - `nacht_loop()`: alle 10 min; unter `pg_try_advisory_lock(knoten.sperrschluessel("wiederherstellung"))`; ab 02:30 `Europe/Berlin`, wenn heute noch kein Lauf (Merker `system_settings` `wiederherstellung.letzter_lauf` = ISO-Datum): für jede Nicht-Demo-Org `punkt_anlegen(anlass="zeitplan")` in eigener Sitzung (Fehler je Org loggen, weiter), danach `alte_loeschen(tage=settings.retention_wiederherstellung_days)`.
  - `async def nachtlauf(db, jetzt: datetime) -> int` (testbar ohne Schleife; gibt Zahl neuer Punkte).

- [ ] **Step 1: Tests**: Liste nur eigene Org; Planer → 403; Demo → 404; manuell 5× ok, 6. → 429; Wiederherstellen-Ende-zu-Ende über die Routenfunktion; gesperrte Org (abgelaufener Plan, siehe `tests/test_org_plan_grenzen.py`) → 403 auf POST; `nachtlauf` um 02:00 → 0, um 02:31 → je Org ein Punkt, zweiter Aufruf am selben Tag → 0.
- [ ] **Step 2–4:** FAIL → implementieren → PASS, `ruff check app/`, ganze Suite `pytest tests/ -x -q`.
- [ ] **Step 5:** Commit `feat(wiederherstellung): API und nächtlicher Lauf`.

### Task 5: Org-Admin-Reiter „Wiederherstellung“

**Files:**
- Modify: `frontend/src/lib/api/index.ts` (`wiederherstellungApi`: `punkte()`, `anlegen()`, `fehlend(id)`, `wiederherstellen(id, {konvois, fahrzeuge})`)
- Create: `frontend/src/lib/components/Wiederherstellung.svelte`
- Modify: `frontend/src/routes/o/[slug]/admin/+page.svelte` (Reiter `'wiederherstellung'` nach `'daten'` in Typ, `reiterMerken`-Liste und `TabLeiste`; nur für Rolle admin sichtbar wie `'daten'`)
- Test: `frontend/e2e/wiederherstellung.spec.ts` (echte App, `mockApi` aus `e2e/kontextmenue-attrappe.ts`)

**Interfaces:** Consumes Task 4 JSON.

Verhalten: Punktliste (Radio, neuester gewählt; „unverändert seit …“ aus `geprueft_at`, wenn ≠ `erstellt_at`), Knopf „Jetzt Punkt anlegen“, darunter „Im Stand vom … — heute nicht mehr vorhanden“ mit Kästchen je Konvoi/Fahrzeug, bei Fahrzeugen „war in: …“ samt Grund, bei Konvois `unterkonvois_heute` als Hinweis; „Ausgewählte wiederherstellen“ nur mit Auswahl; nach Erfolg Hinweise aus `Ergebnis` anzeigen und Liste neu laden. Leere Liste: „Nichts fehlt gegenüber diesem Stand.“ Karte mit `use:klappbar={{ id: 'wiederherstellung', offen: true }}`.

- [ ] **Step 1: Tests**
  - `zeigt fehlende Konvois und Fahrzeuge des gewählten Punkts`.
  - `schickt genau die angekreuzten IDs` (Körper der abgefangenen Anfrage `{konvois:[…], fahrzeuge:[…]}`).
  - `ein Fahrzeug in einem laufenden Konvoi wird als nicht wieder eingeplant genannt`.
  - `409 zeigt „wurde inzwischen schon wiederhergestellt“ und lädt neu`.
- [ ] **Step 2:** `npx playwright test e2e/wiederherstellung.spec.ts` → FAIL.
- [ ] **Step 3:** Implementieren.
- [ ] **Step 4:** Spec PASS; `npm run check` ohne Fehler.
- [ ] **Step 5:** Commit `feat(wiederherstellung): Reiter im Org-Admin`.

## Teil 2: Instanz-Backup im Portal

### Task 6: `backup.sh` schreibt Sperre, Status und Index

**Files:**
- Modify: `scripts/backup.sh`
- Test: `scripts/tests/test_backup_status.sh` (Attrappen für `docker`, `gzip` echt; Muster `scripts/tests/test_install.sh`)

**Interfaces:**
- Produces (an der Wurzel von `BACKUP_DIR`, Rechte 644):
  - `.lock` (für `flock -n`; belegt → Meldung „läuft bereits“, Exit 75, `letzter-lauf.json` unverändert)
  - `.laeuft` = `{"beginn": ISO, "ausloeser": "${BACKUP_AUSLOESER:-zeitplan}", "pid": N}`, per `trap … EXIT` entfernt
  - `letzter-lauf.json` = `{"ergebnis": "ok"|"fehler", "beginn", "ende", "ordner", "meldung", "ausloeser"}` (per `trap` auch bei Abbruch)
  - `sicherungen.json` = `{"ziel": BACKUP_DIR, "aufbewahrung_tage": N, "sicherungen": [{"ordner", "groesse_bytes", "vollstaendig": bool, "pruefsummen_ok": bool|null}]}` neueste zuerst, nach dem Aufräumen geschrieben; `vollstaendig` = Ordner hat `status.json`.
  - je Ordner `status.json` = `{"beginn","ende","groesse_bytes","version"}` als letzte Datei nach `SHA256SUMS`.
- JSON ohne `jq` (im Updater nicht vorhanden): `printf` mit eigener Escape-Funktion `_json_str` für `meldung`/`ordner`.

- [ ] **Step 1: Tests** — Fall 1 Erfolg: alle vier Dateien, `ergebnis ok`, `.laeuft` weg, Ordner `vollstaendig`. Fall 2 `docker exec` scheitert: `ergebnis fehler`, `meldung` nicht leer, `.laeuft` weg, Ordner `vollstaendig: false`. Fall 3 zweiter Lauf bei gehaltener Sperre: Exit 75, keine neue Sicherung. Fall 4 Meldung mit Anführungszeichen ergibt gültiges JSON (`python3 -m json.tool`).
- [ ] **Step 2:** `bash scripts/tests/test_backup_status.sh` → FAIL. **Step 3:** Implementieren. **Step 4:** PASS; `bash scripts/tests/test_install.sh` weiter grün.
- [ ] **Step 5:** Commit `feat(backup): Sperre, Status und Index für das Portal`.

### Task 7: Updater — Trigger, Spiegel, Deploy-Zurückhalten

**Files:**
- Create: `docker/updater/sicherung.sh` (von `update.sh` **und** `update-images.sh` gesourct)
- Modify: `docker/updater/update.sh`, `docker/updater/update-images.sh` (source + Aufrufe in der Trigger-Schleife und vor jedem Deploy), `docker/updater/Dockerfile` (COPY, chmod)
- Modify: `docker-compose.yml` (Updater: `CONVOYPLAN_DIR`, `BACKUP_DIR` in `environment`; Volumes `${CONVOYPLAN_DIR:-sicherung_leer}:${CONVOYPLAN_DIR:-/sicherung-installation}:ro` und `${BACKUP_DIR:-sicherung_leer}:${BACKUP_DIR:-/sicherung-ziel}`; `sicherung_leer:` unter `volumes:`)
- Test: `docker/updater/tests/test_sicherung.sh` (ohne Docker; Pfade über Variablen umlenkbar)

**Interfaces:**
- Produces:
  - `sicherung_spiegeln` — schreibt `/update_status/sicherung.json` = `{"eingebunden": bool, "grund": str|null, "index": <sicherungen.json>|null, "letzter_lauf": …|null, "laeuft": <.laeuft>|null, "gespiegelt_at": ISO}`; `eingebunden=false` mit Grund, wenn `CONVOYPLAN_DIR`/`BACKUP_DIR` leer oder `$CONVOYPLAN_DIR/scripts/backup.sh` fehlt. Atomar (tmp + `mv`). Aufruf in jeder Trigger-Runde.
  - `sicherung_trigger_pruefen` — liegt `/update_status/backup-trigger`: entfernen, `BACKUP_AUSLOESER=portal BACKUP_DIR=… bash "$CONVOYPLAN_DIR/scripts/backup.sh" >/update_status/backup.log 2>&1 &` (Hintergrund), sofort spiegeln. Nicht eingebunden → Fehlerzeile ins Log, Trigger entfernen.
  - `sicherung_haelt_deploy` — Exit 0 (= zurückhalten), wenn `.laeuft` liegt und jünger als `BACKUP_HOLD_MAX` (7200 s); vor jedem Deploy wie `anwesenheit.sh` abgefragt, Log „Backup läuft — Update zurückgestellt“.
- [ ] **Step 1: Tests** — Fall 1 nicht eingebunden → `eingebunden false`, Grund. Fall 2 eingebunden, Index vorhanden → Inhalt durchgereicht. Fall 3 Trigger → Attrappe von `backup.sh` aufgerufen mit `BACKUP_AUSLOESER=portal`, Trigger weg. Fall 4 `.laeuft` frisch → `sicherung_haelt_deploy` 0; älter als 2 h → 1. Fall 5 Verdrahtung: beide Skripte sourcen `/sicherung.sh` und rufen `sicherung_haelt_deploy` vor dem Deploy (grep am Quelltext wie `test_graphhopper_import_deploy.sh`). Dazu `Dockerfile` kopiert die Datei.
- [ ] **Step 2–4:** FAIL → implementieren → PASS; alle `docker/updater/tests/test_*.sh` grün; `docker compose -f docker-compose.yml config -q` mit und ohne gesetzte Variablen (Dummy-`.env`).
- [ ] **Step 5:** Commit `feat(updater): Backup aus dem Portal starten und Stand spiegeln`.

### Task 8: Installer schreibt `CONVOYPLAN_DIR` und `BACKUP_DIR`

**Files:**
- Modify: `scripts/install.sh` (`_backup_einrichten`: beide Werte per vorhandener `.env`-Setzlogik eintragen bzw. ersetzen, auch bei erneutem Lauf über bestehende Installation; ohne Backup nichts eintragen)
- Test: `scripts/tests/test_install.sh` (neue Fälle)

- [ ] **Step 1: Tests** — mit `--backup --backup-dir /srv/b` steht `CONVOYPLAN_DIR=<install>` und `BACKUP_DIR=/srv/b` genau einmal in `.env`; zweiter Lauf dupliziert nicht; `--no-backup` trägt nichts ein; Werte gehen durch die bestehende `.env`-Prüfung (Pfad ohne Zeilenumbruch, `"`, `$`).
- [ ] **Step 2–4:** FAIL → implementieren → PASS.
- [ ] **Step 5:** Commit `feat(install): Backup-Pfade in die .env`. (`install.ps1` bleibt: Windows hat keinen Backup-Timer, siehe Zeile 695 dort.)

### Task 9: Backend — Status und „Jetzt sichern“

**Files:**
- Create: `backend/app/services/sicherung.py` (rein: `status(spiegel: dict|None, jetzt) -> dict`), Routen in `backend/app/api/routes/admin.py` neben `trigger-update`
- Test: `backend/tests/test_sicherung_status.py`

**Interfaces:**
- Produces:
  - `SPIEGEL = "/update_status/sicherung.json"`, `TRIGGER = "/update_status/backup-trigger"`, `WARN_STUNDEN = 48`, `SPIEGEL_ALT_S = 600`
  - `GET /api/admin/sicherung` (Superadmin) → `{"zustand": "nicht_eingebunden"|"updater_alt"|"ok"|"warnung"|"fehler", "grund", "laeuft": bool, "letzter_lauf", "sicherungen", "ziel", "aufbewahrung_tage", "letzte_erfolgreiche"}`. Keine Datei → `updater_alt`. `.laeuft` älter als `BACKUP_HOLD_MAX` → `laeuft false`, `zustand fehler`, Grund „abgebrochen“. Letzter Lauf `fehler` → `fehler`; letzte erfolgreiche > 48 h oder keine → `warnung`.
  - `POST /api/admin/sicherung/jetzt` → 202; 409 wenn Trigger liegt oder `laeuft`; 409 bei `nicht_eingebunden`/`updater_alt` mit Grund; 503 bei nicht beschreibbarem Volume (Text wie bei `trigger-update`). Trigger exklusiv (`"x"`). Audit `admin.backup.triggered`.
- [ ] **Step 1: Tests** — je Zustand ein Fall über `status()`; `test_veraltetes_laeuft`; Trigger: 202 und Datei da, zweiter Aufruf 409; Nicht-Superadmin 403. Pfade per `monkeypatch` auf `tmp_path`.
- [ ] **Step 2–4:** FAIL → implementieren → PASS, `ruff`.
- [ ] **Step 5:** Commit `feat(admin): Sicherungsstatus und Backup anstoßen`.

### Task 10: Admin-Portal — Karte „Sicherung“

**Files:**
- Create: `frontend/src/lib/admin/SicherungKarte.svelte`
- Modify: `frontend/src/lib/api/index.ts` (`sicherungApi.status()`, `.jetzt()`), `frontend/src/routes/admin/+page.svelte` (Karte im Reiter System mit `use:klappbar={'sicherung'}`, Abzeichen in `kopf-status`; `systemHinweis` um `warnung`/`fehler` ergänzen)
- Test: `frontend/e2e/sicherung-im-admin.spec.ts`

Verhalten wie Skizze im Spec. „Jetzt sichern“ deaktiviert bei `laeuft` oder nicht eingebunden; während `laeuft` Abfrage alle 10 s, sonst beim Öffnen. `nicht_eingebunden`/`updater_alt`: Erklärung mit Verweis auf `wiki/Installation-und-Setup.md#backup-und-wiederherstellung`, nie „kein Backup“. Hinweis zur `.env` immer sichtbar. Kein Download-Link.

- [ ] **Step 1: Tests** — `zeigt letzte Sicherung und Liste`; `nicht eingebunden zeigt die Erklärung statt „kein Backup“`; `Jetzt sichern schickt POST und zeigt „läuft“`; `gescheitertes Backup setzt den Hinweis am Reiter System` (`data-testid="system-hinweis"`); `kein Element verlinkt eine Sicherung zum Herunterladen`.
- [ ] **Step 2–4:** FAIL → implementieren → PASS; `npm run check`.
- [ ] **Step 5:** Commit `feat(admin): Karte Sicherung im Reiter System`.

### Task 11: Doku

**Files:**
- Modify: `wiki/Benutzerhandbuch.md` (Abschnitt „Gelöschte Konvois und Fahrzeuge wiederherstellen“), `wiki/Installation-und-Setup.md` (Sicherung im Portal, `.env`-Zeilen für Bestandsinstallationen, Update wartet auf Backup), `CLAUDE.md` (Abschnitt „Sicherung“: die vier Abweichungen oben, Regeln aus den Global Constraints, Tests), Spec-Datei (Abweichungen 1–4 nachtragen, Status „umgesetzt“).
- [ ] **Step 1:** Schreiben. **Step 2:** Commit `docs: Sicherung und Wiederherstellung`.
