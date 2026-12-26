# Bilanz der Aktionsseite: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Die Aktionsseite wird nach der Rückkehr auf Freigabe zur dauerhaften, öffentlichen Bilanzseite.

**Architecture:** ConvoyPlan rechnet einen Vorschlag aus Positionsverlauf und Fahrtaufzeichnung und speichert bei der Freigabe eine feste Fassung an Seite, Konvoi und Beitrag. `nutzlast` liefert danach diese Fassung über den bestehenden Endpunkt, ergänzt um `bilanz`. Der EventTracker prüft das Feld und zeigt statt des Live-Stands die Bilanz.

**Tech Stack:** FastAPI, SQLAlchemy, Alembic, Shapely; Svelte 5, Playwright; EventTracker: SvelteKit, vitest, resvg.

**Spec:** `docs/superpowers/specs/2026-12-26-bilanz-der-aktionsseite-design.md`

## Global Constraints

- Tasks 1–5 im Repo ConvoyPlan, 6–7 im Repo Convoyplan-EventTracker, beide auf `claude/nifty-keller-rcv6zu`.
- Termin: ausgerollt **vor dem 2027-02-01**. Ab etwa 2027-02-09 löscht die Retention den Anfang der Fahrt (45 Tage).
- Hinaus gehen nur Felder der Positivliste (`extra="forbid"`); nichts je Fahrzeug, keine Halte, keine Zeiten außer der Zahl der Tage.
- Länderschwelle 25 km; Kilometer auf 10 gerundet; eigene Zahlen höchstens 6 (Wert ≤ 20, Bezeichnung ≤ 40); Dank ≤ 500; höchstens 100 Beiträge je Konvoi.
- Der EventTracker muss mit einem ConvoyPlan ohne `bilanz` weiterlaufen und umgekehrt.
- Rechnen über Punktlisten per `asyncio.to_thread`, nie in der Event-Loop.
- Oberflächentexte, Kommentare und Testnamen deutsch.

## Review Focus

1. Fahrtaufzeichnung erst mitten in der Fahrt eingeschaltet: Kilometer aus dem vollständigeren Verlauf (Task 1).
2. Freigabe mehr als 14 Tage nach dem Start: Die Strecke beginnt am Start (Task 2).
3. Foto nach der Freigabe der Bilanz zurückgezogen: sofort weg, samt Bildendpunkt (Task 3).
4. Bilanz geändert, nachdem die Retention den Verlauf gelöscht hat: Strecke und Kilometer bleiben (Task 2).
5. Konvoi ohne eine einzige Position: Freigabe geht, Kilometer trägt der Admin ein (Task 2).

---

### Task 1: Rechenregeln

**Files:**
- Create: `backend/app/services/aktionsseite_bilanz.py`
- Test: `backend/tests/test_aktionsseite_bilanz.py`

**Interfaces:**
- Consumes: `aktionsseite.Punkt(t, lat, lon)`, `aktionsseite.strecke_km`, `kartengebiet.Land`
- Produces (rein, ohne Datenbank und Uhr):
  - `kilometer(verlauf: list[Punkt], fahrt: list[Punkt]) -> int`
  - `laender(punkte: list[Punkt], umrisse: list[Land]) -> list[str]` (Namen in Reihenfolge der Durchfahrt)
  - `tage(punkte: Iterable[Punkt]) -> int`
  - `gesamt(konvois: list[dict]) -> dict` aus `[{km, fahrzeuge, laender}]` → `{"km", "fahrzeuge", "konvois", "laender"}`

- [ ] **Step 1: Tests schreiben**

`P(minuten, lat, lon)` baut einen Punkt ab 2026-12-26 08:00 UTC.

```python
def test_kilometer_nimmt_die_vollstaendigere_quelle():
    ganz = [P(0, 48.0, 11.0), P(60, 49.0, 11.0), P(120, 50.0, 11.0)]   # rund 222 km
    halb = ganz[1:]                                                      # rund 111 km
    assert kilometer(ganz, halb) == 220
    assert kilometer(halb, ganz) == 220
    assert kilometer([], []) == 0

def test_land_zaehlt_erst_ab_25_km():
    # Rechtecke: A bis Länge 12.0, B ab 12.0; 0.1 Grad Länge sind hier rund 7,4 km
    kurz = [P(0, 48.0, 11.0), P(60, 48.0, 12.2)]    # rund 15 km in B
    lang = [P(0, 48.0, 11.0), P(60, 48.0, 12.5)]    # rund 37 km in B
    assert laender(kurz, [A, B]) == ["A"]
    assert laender(lang, [B, A]) == ["A", "B"]

def test_tage_nach_berliner_kalender():
    assert tage([PZ("2026-12-26T22:30Z"), PZ("2026-12-26T23:30Z")]) == 2
    assert tage([]) == 0

def test_gesamt_rechnet_mit_allen_fahrzeugen_und_zaehlt_laender_einmal():
    assert gesamt([
        {"km": 1350, "fahrzeuge": 12, "laender": ["Österreich", "Ungarn"]},
        {"km": 1000, "fahrzeuge": 3, "laender": ["Österreich"]},
    ]) == {"km": 19200, "fahrzeuge": 15, "konvois": 2, "laender": ["Österreich", "Ungarn"]}
```

- [ ] **Step 2:** `cd backend && pytest tests/test_aktionsseite_bilanz.py -v` → FAIL (Modul fehlt).
- [ ] **Step 3: Funktionen umsetzen.** `laender` schneidet die Linie mit den Umrissen und misst die Teilstücke in Metern (Längengrade mit cos der Breite), sortiert nach erstem Auftreten.
- [ ] **Step 4:** Test erneut → PASS; `ruff check app/`.
- [ ] **Step 5:** Commit `Bilanz der Aktionsseite: Rechenregeln`.

### Task 2: Speichern, Vorschlag, Freigabe

**Files:**
- Create: `backend/alembic/versions/0103_aktionsseite_bilanz.py`, `backend/app/api/routes/aktionsseite_bilanz.py`
- Modify: `backend/app/models/public_tracker.py`, `backend/app/services/aktionsseite_bilanz.py`, `backend/app/services/aktionsseite.py` (`_verlauf_ab`, `_kandidaten`: Parameter `fenster: timedelta | None = VERLAUF_FENSTER`, `None` = nur `aktiv_seit`), `backend/app/services/audit.py`, Router-Einbindung **vor** `aktionsseite.org_router`
- Test: `backend/tests/test_aktionsseite_bilanz_api.py`

**Interfaces:**
- Spalten: `public_trackers.bilanz` JSON (`{dank, zahlen: [{wert, bezeichnung}], tage}`), `bilanz_freigegeben_at`, `bilanz_von_id` (SET NULL); `public_tracker_convoys.bilanz` JSON (`{km, fahrzeuge, laender, trail}`); `public_tracker_posts.in_bilanz` bool (Vorgabe false), `bilanz_position` JSON (`{lat, lon, coarse}` oder NULL).
- Endpunkte unter `/api/org/aktionsseiten/{id}/bilanz`, nur Org-Admin, Modul wie die übrigen:
  - `GET` → `{freigegeben_at, valid_until, daten_bis, sperre, hinweise, dank, zahlen, tage, konvois: [{convoy_id, name, km, km_quelle, fahrzeuge, laender}], beitraege: [{id, convoy_id, at, text, bild_id, in_bilanz}]}`. `km_quelle`: `verlauf | fahrt | gespeichert | keine`. `daten_bis` = ältester Punkt + `retention_position_trail_days`.
  - `PUT` mit `{dank, zahlen, konvois: [{convoy_id, km, laender}], beitraege: [public_id], neu_berechnen: false}` speichert und gibt frei.
  - `DELETE` nimmt zurück (leert alle Bilanzspalten).
- Produces: `aktionsseite_bilanz.vorschlag(db, tracker, jetzt) -> dict`, `freigeben(db, tracker, eingabe, user_id, jetzt)`, `zuruecknehmen(db, tracker)`, `sperre(db, tracker, jetzt) -> str | None`.
- Audit: `org.aktionsseite.bilanz_freigegeben`, `org.aktionsseite.bilanz_zurueckgenommen`.

- [ ] **Step 1: Tests schreiben** (Fixtures aus `tests/aktionsseite_fixtures.py`):

  - `test_freigabe_gesperrt_solange_ein_konvoi_laeuft`: Status `active` → 409, nach `completed` 200.
  - `test_freigabe_wartet_die_verzoegerung_ab`: letzter Punkt vor 30 min bei `delay_minutes` 120 → 409, `detail` nennt die Uhrzeit.
  - `test_strecke_beginnt_am_start_auch_nach_20_tagen`: Punkte von vor 20 Tagen → erster Punkt der gespeicherten `trail` ist der Start.
  - `test_aendern_nach_der_retention_behaelt_strecke_und_kilometer`: freigeben, Verlauf löschen, `PUT` nur mit neuem Dank → `trail` und `km` gleich.
  - `test_konvoi_ohne_position_mit_kilometern_von_hand`: `km_quelle == "keine"`, `PUT` mit `km: 900` → gespeichert 900, `trail == []`.
  - `test_laender_ohne_index_sind_ein_hinweis`: `geofabrik.index_features` wirft `ConnectionError` → 200, `laender == []`, ein Eintrag in `hinweise`.
  - `test_nur_admin_und_nur_eigene_seite`: Fahrer 403, fremde Organisation 404.
  - `test_grenzen_der_eingabe`: 7 Zahlen, Wert mit 21 Zeichen, Dank mit 501 Zeichen, fremde `convoy_id`, nicht freigegebener Beitrag → je 422.
  - `test_zuruecknehmen_leert_alles`: danach sind alle Bilanzspalten leer.

- [ ] **Step 2:** `pytest tests/test_aktionsseite_bilanz_api.py -v` → FAIL.
- [ ] **Step 3: Migration und Modell**, danach `alembic upgrade head && alembic downgrade -1 && alembic upgrade head` ohne Fehler.
- [ ] **Step 4: Dienst und Routen umsetzen.** Strecke über `aktionsseite.konvoi(...)["trail"]`, Ort der Beiträge über `beitrag_position`, Sichtbarkeit über dieselbe Prüfung wie `_beitraege`. Umrisse über `laender_im_index(await geofabrik.index_features(), geofabrik.path_from_pbf_url)`. Freigeben und Zurücknehmen rufen `_vergessen(slug)`.
- [ ] **Step 5:** Tests → PASS, dazu `pytest tests/ -k "aktionsseite or org_export"`.
- [ ] **Step 6:** Commit `Bilanz der Aktionsseite: Vorschlag und Freigabe`.

### Task 3: Ausliefern und behalten

**Files:**
- Modify: `backend/app/api/routes/aktionsseite.py` (Positivliste), `backend/app/services/aktionsseite.py` (`nutzlast`), `backend/app/services/positionsverlauf.py` (`aktive_konvois`), `backend/app/services/retention.py` (`purge_old_beitraege`)
- Test: `backend/tests/test_aktionsseite_bilanz_oeffentlich.py`, `backend/tests/test_aktionsseite_felder.py`

**Interfaces (Vertrag mit dem EventTracker):**

```python
class OeffentlicheZahl(_Streng):
    wert: str
    bezeichnung: str

class OeffentlicheBilanz(_Streng):
    released_at: datetime
    thanks: str | None
    km_together: int
    vehicles: int
    convoys: int
    countries: list[str]
    days: int
    figures: list[OeffentlicheZahl]
```

`OeffentlicheAktion.bilanz: OeffentlicheBilanz | None`; `OeffentlicherKonvoi.countries: list[str]` (ohne Bilanz `[]`). Mit Bilanz trägt jeder Konvoi `status="angekommen"`, `position=None`, `gap=[]`, `trail`/`driven_km`/`vehicles` aus der gespeicherten Fassung und nur Beiträge mit `in_bilanz` **und** Status `freigegeben`. Summen werden bei jeder Auslieferung aus den Konvois gerechnet; ein Konvoi ohne gespeicherte Fassung fehlt.

- [ ] **Step 1: Tests schreiben**

  - `test_felder`: Positivliste um `OeffentlicheBilanz`, `OeffentlicheZahl`, `bilanz` und `countries` erweitern.
  - `test_ohne_freigabe_bleibt_alles_wie_bisher`: `bilanz is None`, Live-Position vorhanden.
  - `test_mit_freigabe_keine_position_und_keine_halte`: Position `None`, `gap == []`, kein Rufname, keine Datenbank-Kennung in der Antwort.
  - `test_zurueckgezogenes_foto_verschwindet_sofort`: Beitrag zurückziehen → nicht mehr in `posts`, Bildendpunkt 404.
  - `test_bilanzfotos_ueberleben_die_retention`: `taken_at` vor 60 Tagen, `run`: `in_bilanz` bleibt, nicht gewählter weg; zurückgezogener nach 7 Tagen ebenfalls weg.
  - `test_bilanz_steht_auch_ohne_verlauf`: Verlauf löschen → gleiche `km_together`, gleiche `trail`.
  - `test_nach_der_freigabe_wird_nichts_mehr_aufgezeichnet`: `aktive_konvois` enthält den Konvoi nicht, nach dem Zurücknehmen wieder.
  - `test_konvoi_aus_der_seite_genommen_faellt_aus_den_summen`.

- [ ] **Step 2:** `pytest tests/test_aktionsseite_bilanz_oeffentlich.py tests/test_aktionsseite_felder.py -v` → FAIL.
- [ ] **Step 3: Umsetzen.** In `nutzlast` als eigener Zweig am Anfang, damit der Live-Weg unverändert bleibt.
- [ ] **Step 4:** Tests → PASS, danach `pytest tests/` vollständig und `ruff check app/`.
- [ ] **Step 5:** Commit `Bilanz der Aktionsseite: ausliefern und behalten`.

### Task 4: Oberfläche im Org-Admin

**Files:**
- Create: `frontend/src/lib/components/AktionsseiteBilanz.svelte`, `frontend/e2e/aktionsseite-bilanz.spec.ts`
- Modify: `frontend/src/lib/api/index.ts` (`aktionsseitenApi.bilanz`, `bilanzFreigeben`, `bilanzZuruecknehmen`), `frontend/src/lib/components/AktionsseitenVerwaltung.svelte` (unter `FotosVonUnterwegs`)

Aufbau: Hinweis „Daten vorhanden bis …“, je Konvoi Kilometer (mit Quelle) und Länder, eigene Zahlen, Dank, Fotoauswahl mit Vorschaubildern, darunter Summen, Knopf **Bilanz veröffentlichen** mit Rückfrage. Bei gesetztem `valid_until` sagt die Rückfrage: „Die Seite endet am TT.MM.JJJJ. Danach ist auch die Bilanz weg.“

- [ ] **Step 1: E2E schreiben:** Körper des `PUT` enthält genau die geänderten Werte; bei `sperre` ist der Knopf gesperrt und der Grund steht da; Rückfrage nennt `valid_until`; ohne Bestätigung keine Anfrage; Zurücknehmen schickt `DELETE`; bei 390 px kein seitliches Scrollen.
- [ ] **Step 2:** `npx playwright test e2e/aktionsseite-bilanz.spec.ts --trace off` → FAIL.
- [ ] **Step 3: Umsetzen.** Farben über `--hinweis-*` und `--text-2`.
- [ ] **Step 4:** Test → PASS; `npm run check`; `e2e/schrift-lesbar.spec.ts` grün.
- [ ] **Step 5:** Commit `Bilanz der Aktionsseite: Oberfläche`.

### Task 5: Doku ConvoyPlan

- [ ] `wiki/Aktionsseite.md`: Abschnitt „Bilanz nach der Rückkehr“ (vorher Fahrtaufzeichnung an, Fristen 45 Tage, Freigabe, „Gültig bis“, Zurücknehmen, woher die Zahlen kommen).
- [ ] `CLAUDE.md`, Abschnitt Aktionsseite: Bilanz-Regeln in höchstens 12 Zeilen.
- [ ] Commit, Push, PR.

### Task 6: EventTracker, Vertrag und Rechnung

**Files:**
- Modify: `src/lib/vertrag.ts`, `src/lib/vertrag.test.ts`, `src/lib/server/vorschaubild.ts`, `src/lib/server/vorschaubild.test.ts`
- Create: `testdaten/bilanz.json` (gegen `OeffentlicheAktion.model_validate` geprüft)

**Interfaces:**
- Produces: `Aktion.bilanz: Bilanz | null` mit `{released_at, thanks, km_together, vehicles, convoys, countries, days, figures: {wert, bezeichnung}[]}`; `Konvoi.countries: string[]`.

- [ ] **Step 1: Tests:** fehlendes `bilanz` → `null`, fehlendes `countries` → `[]`; negative oder gebrochene Zahlen → `VertragsFehler`; unbekanntes Feld in `bilanz` fällt weg; `svg(bilanzAktion)` enthält „rund 48.200 km“ und **nicht** „verzögert“, auch bei einem Titel mit 120 Zeichen.
- [ ] **Step 2:** `npm test` → FAIL.
- [ ] **Step 3: Umsetzen;** PNG mit langem Titel ansehen.
- [ ] **Step 4:** `npm test && npm run check` → PASS.
- [ ] **Step 5:** Commit `Bilanz: Vertrag und Vorschaubild`.

### Task 7: EventTracker, Bilanzseite

**Files:**
- Create: `src/lib/components/Bilanz.svelte`, `e2e/bilanz.spec.ts`
- Modify: `src/routes/[pfad]/+page.svelte`, `src/lib/components/Karte.svelte` (nur falls die Karte ohne Positionen nicht auf die Strecken einpasst), `e2e/convoyplan-attrappe.mjs` (zweiter Slug mit `testdaten/bilanz.json`), `CHANGELOG.md`, `README.md`, `CLAUDE.md`

Mit `aktion.bilanz` ersetzt `Bilanz.svelte` die Zeile „Stand … verzögert“ und die Meldung „wird gerade nicht aktualisiert“: Dank, Kacheln (gemeinsam rund km, Lkw, Konvois, Länder, Tage, eigene Zahlen), Knopf **Bild zum Teilen** (`vorschau.png`, `download`). Je Konvoi Kilometer, Lkw und Länder. Eigene `<svelte:boundary>`.

- [ ] **Step 1: E2E:** Kacheln zeigen die Werte aus `bilanz.json`; kein „verzögert“ und kein „verfolgen“; Strecken und Fotos da, kein Fahrzeug auf der Karte; nichts von außen geladen, kein Token im HTML; 390 px ohne seitliches Scrollen; bestehende Seite ohne Bilanz unverändert.
- [ ] **Step 2:** `PW_CHROMIUM=/opt/pw-browsers/chromium npm run test:e2e -- --trace off` → neue Tests FAIL.
- [ ] **Step 3: Umsetzen.**
- [ ] **Step 4:** alle E2E → PASS; Bildschirmfotos Schreibtisch und Telefon ansehen.
- [ ] **Step 5:** Commit, Push, PR.

## Ausrollen

Erst ConvoyPlan, dann EventTracker; die Reihenfolge ist nicht zwingend. Danach mit einer Testseite einmal freigeben und zurücknehmen, bevor die echte Aktion drankommt.
