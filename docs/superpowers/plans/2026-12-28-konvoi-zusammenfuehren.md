# Konvoi zusammenführen (Schritt 1) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Eine Gruppe in einem Schritt in den ursprünglichen Konvoi zurückholen, ohne dass Strecke, Fotos, Halte oder Zahlen auf der Aktionsseite kippen.

**Architecture:** Umgezogen wird mit dem vorhandenen `_umziehen`. Zwei Tabellen halten fest, was danach verloren wäre: `gruppen_fahrten` (wer von wann bis wann in der Gruppe fuhr) und `zusammenfuehrungen` (Ziel, Route und Planungsstand des Stamms von vorher). Aktionsseite und Bilanz lesen Fahrzeuge nur noch über **eine** Funktion, die beides kennt.

**Tech Stack:** FastAPI, SQLAlchemy async, PostGIS, SvelteKit, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-28-konvoi-zusammenfuehren-und-planen-design.md` (Schritt 1)

## Global Constraints

- Sperrreihenfolge wie beim Teilen: erst Stamm (`gruppen.sperren`), dann Zuordnungen nach Fahrzeug-ID; nach dem Commit `konvoi_teilen.nachziehen`.
- Nur `admin`/`planer`; kein MCP-Werkzeug; Audit `convoy.zusammengefuehrt`, `convoy.zusammenfuehren_rueckgaengig`.
- Die Seite zeigt nichts davon vor der Stichzeit. Kein Halt bekommt einen zweiten Ort.
- Vertrag mit dem EventTracker: nur ein zusätzliches Feld `merged`; `status` ist dabei `pause`.
- Freigegebene Bilanz: 409.

## Review Focus

- Spitzenführer kommt mit der Gruppe zurück: die Linie des Stamms bleibt bis zum alten Ziel vollständig (Task 3).
- Ziel wechselt auf den Startort: Halt und Foto am alten Ziel bleiben, wo sie waren (Task 3).
- Nur ein Teil der Gruppe kommt zurück: Gruppe bleibt offen, niemand zählt doppelt (Task 2, 4).
- Doppelklick und gleichzeitiges Verschieben: einmal zusammengeführt, keine 500 (Task 2).
- Rückgängig, nachdem jemand Wegpunkte geändert hat: 409, nichts überschrieben (Task 2).

---

### Task 1: Datenmodell

**Files:** `backend/alembic/versions/0108_konvoi_zusammenfuehren.py`, `backend/app/models/zusammenfuehrung.py`, `backend/app/models/convoy.py`, `backend/app/services/org_export.py`

**Produces:**
- `Convoy.zusammengefuehrt_at: datetime | None`
- `Zusammenfuehrung(id, stamm_id, gruppe_id, wann, ziel, route, distance_m, vorher: dict, nachher: str)`, beide Fremdschlüssel `CASCADE`
- `GruppenFahrt(id, gruppe_id, vehicle_id SET NULL, zusammenfuehrung_id CASCADE, von, bis, reihenfolge, spitze, fahrzeug_name)`

- [ ] Modelle und Migration; Export-Test (`test_org_export*`) verlangt die Tabellen in der Liste
- [ ] `alembic upgrade head`, `downgrade -1`, `upgrade head`; Exporttests grün; Commit

### Task 2: Zusammenführen und Rückgängig

**Files:** Create `backend/app/services/konvoi_zusammenfuehren.py`; Modify `konvoi_teilen.py` (`_umziehen(…, fahrt=True)`), `api/routes/konvoi_teilen.py`, `api/routes/convoys.py` (Status, Fahrzeug hinzufügen), `services/audit.py`, `schemas/convoy.py`; Test `backend/tests/test_konvoi_zusammenfuehren.py`

**Produces:**
- `async zusammenfuehren(db, gruppe_id, *, vehicle_ids: Sequence[UUID] | None, treffpunkt: tuple[str, float, float] | None, ziel: Literal["start"] | tuple[float, float] | None, marschfolge: Literal["hinten", "vorher"], jetzt) -> Ergebnis`
- `async rueckgaengig(db, gruppe_id, *, jetzt) -> Ergebnis`, `RUECKGAENGIG_BIS = timedelta(hours=1)`
- `POST /api/convoys/{gruppe}/zusammenfuehren`, `POST /api/convoys/{gruppe}/zusammenfuehren/rueckgaengig`

- [ ] Tests: alle zurück → Gruppe `completed` mit `zusammengefuehrt_at`, Zuordnungen lückenlos im Stamm; Teilmenge → Gruppe bleibt offen; zweiter Spitzenführer verliert die Funktion mit Hinweis; Ziel „start“ → altes Ziel letzter alter Wegpunkt, dann Treffpunkt; abgeschlossen → 409; freigegebene Bilanz → 409; Beobachter → 403; eigene Fahrer-Links der Gruppe gesperrt; `fahrt_punkte` der Abwesenheit nicht im Stamm; Rückgängig stellt Ziel, Wegpunkte, Marschfolge, Links her; nach geändertem Wegpunkt 409; nach einer Stunde 409; zwei gleichzeitige Aufrufe → einmal 200, einmal 409; zusammengeführte Gruppe lässt sich weder aktivieren noch befüllen
- [ ] Umsetzen, Tests grün, Commit

### Task 3: Aktionsseite

**Files:** Modify `backend/app/services/aktionsseite.py`, `api/routes/aktionsseite.py`; Create `backend/app/services/gruppen_fahrten.py`; Test `backend/tests/test_aktionsseite_zusammenfuehren.py`, `test_aktionsseite_felder.py`

**Produces:** `gruppen_fahrten.mitfahrer(db, convoy_id, stich) -> list[Mitfahrer]` mit `Mitfahrer(vehicle_id, reihenfolge, spitze, umgezogen, abwesend: list[(von, bis)], bis: datetime | None, ueberfahrt)`; `ohne_abwesenheit(punkte_je_fahrzeug, mitfahrer)`; Stand des Stamms zu einem Zeitpunkt (`Zweig.gueltig_ab/gueltig_bis`).

- [ ] Tests: Linie der Gruppe vor und nach dem Zusammenführen gleich bis zum Treffpunkt; vor der Stichzeit ändert sich nichts an der ganzen Antwort; Halt und Foto am alten Ziel unverändert nach „zurück zum Start“; Halt am Treffpunkt in beiden Einträgen an einem Ort; Stamm mit zurückgekehrtem Spitzenführer ohne Abstecher; `merged` nur an der Gruppe; Fahrzeugzahlen
- [ ] Umsetzen, `test_aktionsseite*` grün, Commit

### Task 4: Bilanz, Fahrtbericht, Fotos

**Files:** Modify `aktionsseite_bilanz.py`, `aktionsseite_beitrag.py` und seine Aufrufer, `aktionsseite_foto_ort.py`; Test in `test_aktionsseite_bilanz_zusammenfuehren.py`

**Produces:** `gesamt` summiert `lkw_km`/`lkw` aus der Fassung, ohne sie wie bisher; `aktionsseite_beitrag.konvoi_fuer(db, tracker_id, convoy_id, taken_at) -> UUID`.

- [ ] Tests: 3 Lkw bleiben 3, Kilometer je Lkw einmal; Foto nach der Rückkehr am Stamm, davor an der Gruppe
- [ ] Umsetzen, Tests grün, Commit

### Task 5: Oberfläche

**Files:** Create `frontend/src/lib/components/ZusammenfuehrenDialog.svelte`; Modify `routes/o/[slug]/plan/+page.svelte`, `lib/api/index.ts`, `lib/konvoi/gruppen.ts`; Test `frontend/e2e/konvoi-zusammenfuehren.spec.ts`

- [ ] Tests: Körper der Anfrage; Kontextmenü öffnet denselben Dialog; danach Route des Stamms; Ablehnung lässt den Dialog offen; „Rückgängig“; letztes Fahrzeug verschieben öffnet den Dialog mit „Nur verschieben“
- [ ] Umsetzen, `npm run check`, Specs grün, Commit

### Task 6: Doku, Changelog, Prüfung, EventTracker

- [ ] `wiki/Konvoi-Planung.md`, `wiki/Live-Tracking.md`, `wiki/Aktionsseite.md`, `CLAUDE.md`, `CHANGELOG.md`; ganze Backend-Suite; unabhängige Prüfung des Branches; PR
- [ ] EventTracker: `merged` im Vertrag, „Wieder beim Konvoi“ statt Marker
