# Linksabbiegen über Gegenverkehr: Hinweis und gezieltes Meiden. Implementierungsplan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Die Planung zeigt jede Stelle, an der die Route links über den Gegenverkehr auf eine
B-Straße oder Kraftfahrstraße abbiegt, und wer will, lässt einzelne davon bei der nächsten
Berechnung meiden.

**Architecture:** Erkennung rein in `services/linksabbieger.py` aus GraphHoppers Anweisungen
und den Path-Details `road_class`/`road_class_link` (beide in jedem 10.2-Graphen, **kein
Neuaufbau, keine Änderung am GraphHopper-Container**). Gemieden wird über Flächen im Custom
Model, wie beim Kartengebiet. Die Punkte gehören dem Konvoi (`convoys.gemiedene_kreuzungen`),
die Liste der Route (`routes.linksabbieger`) wie bei den Lkw-Verboten.

**Tech Stack:** FastAPI, SQLAlchemy/Alembic, pytest (async), GraphHopper 10.2, SvelteKit 5, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-15-linksabbieger-design.md`

## Global Constraints

- GraphHopper bleibt 10.2. `ENCODED_VALUES` und Graph-Fingerprint bleiben unverändert (geprüft: `/info` eines 10.2-Graphen ohne Eintrag nennt `road_class_link`).
- Erkennung: `sign` ∈ {−2, −3}; Kante ab dem Index `primary`/`trunk` und keine Rampe; Kante bis zum Index weder `primary`/`trunk`/`motorway` noch Rampe.
- Meiden: `RADIUS_M = 60`, `FAKTOR = "0.01"`, Regel nur für Kanten mit `road_class` ≠ PRIMARY/TRUNK/MOTORWAY. Nie `"0"`. Faktor ≤ 1 (Landmarks).
- `MAX_PUNKTE = 50`, Zusammenlegen ab ≤ `ZUSAMMEN_M = 30`.
- `None` = nicht ermittelt (alte Route), `[]` = keine Stelle. Nie zusammenlegen.
- Texte zweimal: `linksabbieger.text()` und `$lib/route/linksabbieger.ts`, wörtlich gleich.
- Migration `0095` (0094 ging an die Zufahrt-Ausnahme), Spalten nur hinzufügen (Wiederherstellungspunkte und Export lesen alle Spalten über `org_export.zeile`; `zeile_zurueck` verträgt alte Punkte ohne sie).
- Kommentare, Texte, Testnamen deutsch, wie im Repo.

## Review Focus

1. **Rampe verwechselt mit Kreuzung**: Linksabbiegen von einer Nebenstraße auf eine `*_link`-Rampe darf nie gemeldet werden. Test in Task 1 mit der echten Antwort `kreuz_ll6_rampe`.
2. **Kartengebiet und Meiden zugleich**: beide schreiben `custom_model["areas"]`. Keines darf das andere überschreiben, und die Kartengebiet-Regel (`!in_…`) darf nicht auf die Kreuzungsflächen greifen. Test in Task 2.
3. **Wegpunkt an der gemiedenen Kreuzung**: die Route muss weiter zustande kommen (Faktor nie 0), und der Eintrag steht dann als `nicht_umfahrbar` da. Test in Task 2 (Regel) und Task 3 (durch die App).
4. **Alte Routen und alte Wiederherstellungspunkte**: `routes.linksabbieger` NULL zeigt keinen Block und keinen Befund „frei“; ein Wiederherstellungspunkt ohne `gemiedene_kreuzungen` kommt mit `[]` zurück. Tests in Task 3 und Task 5.
5. **Unsinnige Eingaben im PUT**: Breite/Länge außerhalb, 51 Punkte, Name über 120 Zeichen ergeben 422; `null` leert nicht still (Feld ist nicht nullbar, `[]` leert). Test in Task 3.

---

### Task 1: Erkennung (rein)

**Files:**
- Create: `backend/app/services/linksabbieger.py`
- Create: `backend/tests/test_linksabbieger.py`
- Test data (liegt schon da): `backend/tests/proben/graphhopper_linksabbieger.json`. Zwei echte Antworten von GraphHopper 10.2 (OSM-Ausschnitt Fuchstal, Präferenz „standard“): `roemerkessel_links` (Links auf B 17 an Index 73, `secondary` → `primary`, kein Link) und `kreuz_ll6_rampe` (Links an Index 42 auf `trunk` mit `road_class_link` true). Je Eintrag `points`, `instructions` (mit `interval`, `sign`, `street_ref`, `street_name`), `details`.

**Interfaces:**
- Produces:
  - `RADIUS_M: int = 60`, `FAKTOR: str = "0.01"`, `MAX_PUNKTE: int = 50`, `ZUSAMMEN_M: int = 30`
  - `finden(instructions: list[dict], road_class: list, road_class_link: list, coords: list[list[float]], gemieden: list[dict]) -> list[dict]`: Einträge `{"km": float, "m": int, "lat": float, "lon": float, "strasse": str, "von_strasse": str, "stufe": "offen" | "nicht_umfahrbar"}`, nach `m` sortiert. `instructions` sind die **rohen** Anweisungen von GraphHopper (mit `interval`).
  - `text(e: dict) -> str`: `"Linksabbiegen über Gegenverkehr auf {strasse}"`, ohne Straße `"Linksabbiegen über Gegenverkehr"`.
  - `zusammenlegen(punkte: list[dict]) -> list[dict]`: entfernt Punkte ≤ `ZUSAMMEN_M` von einem früheren, Reihenfolge bleibt.
  - `abstand_m(lat1, lon1, lat2, lon2) -> float`

- [ ] **Step 1: Tests schreiben**

```python
def test_roemerkessel_wird_gemeldet():
    e = _finden("roemerkessel_links")
    assert len(e) == 1
    assert e[0]["strasse"] == "B 17" and e[0]["von_strasse"] == "St 2055"
    assert e[0]["stufe"] == "offen"
    assert abs(e[0]["lat"] - 47.9569) < 0.001 and abs(e[0]["lon"] - 10.8620) < 0.001

def test_links_auf_die_rampe_ist_keine_meldung():
    assert _finden("kreuz_ll6_rampe") == []

@pytest.mark.parametrize("sign", [-1, 0, 2, 3, 6, -98])
def test_nur_links_und_scharf_links(sign): ...      # Römerkessel mit geändertem sign → []

@pytest.mark.parametrize("vorher", ["primary", "trunk", "motorway"])
def test_von_der_hauptstrasse_ist_kein_einbiegen(vorher): ...   # road_class vor Index 73 ersetzt → []

def test_von_einer_rampe_kommend_ist_keine_meldung(): ...       # road_class_link true auf [22, 73] → []

def test_gemiedener_punkt_wird_nicht_umfahrbar():
    e = _finden("roemerkessel_links", gemieden=[{"lat": 47.9571, "lon": 10.8622, "name": "B 17"}])
    assert e[0]["stufe"] == "nicht_umfahrbar"            # 25 m daneben, ≤ RADIUS_M

def test_gemiedener_punkt_weiter_weg_bleibt_offen(): ...       # 200 m daneben → "offen"

def test_kaputte_details_werden_uebergangen(): ...             # [[5]], [["a","b","c"]], [] → keine Ausnahme, []

def test_text():
    assert text({"strasse": "B 17"}) == "Linksabbiegen über Gegenverkehr auf B 17"
    assert text({"strasse": ""}) == "Linksabbiegen über Gegenverkehr"

def test_zusammenlegen_ab_dreissig_metern(): ...               # 0 m, 29 m → einer; 31 m → zwei
```

`_finden(name, gemieden=())` liest die Probe und ruft `finden(p["instructions"], p["details"]["road_class"], p["details"]["road_class_link"], p["points"]["coordinates"], list(gemieden))`.

- [ ] **Step 2: Laufen lassen, schlägt fehl**

Run: `cd backend && pytest tests/test_linksabbieger.py -v`
Expected: FAIL, `ModuleNotFoundError: app.services.linksabbieger`

- [ ] **Step 3: `services/linksabbieger.py` umsetzen**

Wert an einem Punkt: Kante **ab** *i* ist das Detail mit `von ≤ i < bis`, Kante **bis** *i* das mit `von < i ≤ bis`. `strasse` = `street_ref` oder `street_name` der Anweisung, `von_strasse` = dasselbe von der vorigen Anweisung. `km`/`m` über `route_steps.cumulative_m`, wie in `durchfahrtsverbote._eintraege`. Modul-Docstring: der Anlass (Römerkessel), warum nicht `turn_penalty` (Verweis auf die Spec), dass Ampeln unbekannt sind.

- [ ] **Step 4: Tests grün**

Run: `cd backend && pytest tests/test_linksabbieger.py -v && ruff check app/`
Expected: PASS, keine ruff-Befunde

- [ ] **Step 5: Commit**

```bash
git add backend/app/services/linksabbieger.py backend/tests/test_linksabbieger.py backend/tests/proben/graphhopper_linksabbieger.json
git commit -m "Linksabbiegen über Gegenverkehr erkennen"
```

### Task 2: Routing: Detail anfragen, Liste liefern, Punkte meiden

**Files:**
- Modify: `backend/app/services/routing.py` (`_payload`, `calculate_route`)
- Test: `backend/tests/test_linksabbieger_routing.py` (gestelltes GraphHopper wie `_graphhopper`/`_Antwort` in `tests/test_lkw_verbote.py`)

**Interfaces:**
- Consumes: `linksabbieger.finden`, `RADIUS_M`, `FAKTOR` (Task 1)
- Produces:
  - `_payload(..., meiden: list[dict] | None = None)`, neuer letzter Parameter
  - `calculate_route(points, vehicle_params=None, road_preference="schnell", gebiet=None, meiden: list[dict] | None = None) -> dict`; das Ergebnis hat zusätzlich `"linksabbieger": list[dict]`
  - `MEIDEN_ID = "kreuzung"`; Flächen heißen `kreuzung_0`, `kreuzung_1`, …

- [ ] **Step 1: Tests schreiben**

```python
def test_road_class_link_wird_angefragt():
    assert "road_class_link" in routing._payload(PUNKTE, None, "standard", True)["details"]

def test_ohne_gemiedene_punkte_keine_flaechen():
    assert "areas" not in routing._payload(PUNKTE, None, "standard", True).get("custom_model", {})

def test_gemiedener_punkt_wird_kreis_mit_regel():
    p = routing._payload(PUNKTE, None, "standard", True, meiden=[{"lat": 47.9569, "lon": 10.8620, "name": "B 17"}])
    f = p["custom_model"]["areas"]["features"]
    assert [x["id"] for x in f] == ["kreuzung_0"]
    # Kreis um den Punkt, Radius 60 m ± 5 %
    assert {"if": "in_kreuzung_0 && road_class != PRIMARY && road_class != TRUNK && road_class != MOTORWAY",
            "multiply_by": "0.01"} in p["custom_model"]["priority"]

def test_jede_prioritaet_bleibt_hoechstens_eins(): ...     # alle multiply_by als float ≤ 1 (Landmarks)

def test_kartengebiet_und_kreuzungen_zugleich(): ...
    # areas enthält Gebiets- und Kreuzungsflächen; die Regel mit "!in_" nennt keine kreuzung_*;
    # die Kartengebiet-Regel steht weiter an erster Stelle der priority-Liste

async def test_liste_aus_der_antwort(monkeypatch): ...
    # gestellte Antwort = Probe roemerkessel_links → daten["linksabbieger"] hat einen Eintrag "offen"

async def test_gemiedener_punkt_reist_mit_und_wird_bewertet(monkeypatch): ...
    # calculate_route(..., meiden=[Punkt 25 m daneben]) → Anfrage hat kreuzung_0, Eintrag "nicht_umfahrbar"
```

- [ ] **Step 2: Laufen lassen, schlägt fehl**

Run: `cd backend && pytest tests/test_linksabbieger_routing.py -v`
Expected: FAIL (`unexpected keyword argument 'meiden'`, fehlendes Detail)

- [ ] **Step 3: Umsetzen**

`details += ["road_class_link"]` immer (in 10.2 immer vorhanden, kein Rückfall nötig). Kreis als 16-Eck in Metern um den Punkt (`cos(lat)` für die Länge). Flächen an `custom_model["areas"]["features"]` anhängen, ob Kartengebiet da ist oder nicht. Die Regeln kommen **nach** den Sperren und **vor** den Präferenzregeln. In `calculate_route` `linksabbieger.finden(path["instructions"], details.get("road_class", []), details.get("road_class_link", []), coords, meiden or [])` aus den **rohen** Anweisungen, vor `compact_instructions`.

- [ ] **Step 4: Tests grün, alte Routing-Tests unverändert grün**

Run: `cd backend && pytest tests/test_linksabbieger_routing.py tests/test_lkw_verbote.py tests/test_kartengebiet.py tests/test_routing_landmarks.py tests/test_gewichtsgrenzen.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git commit -am "Routing: Linksabbieger melden, gemiedene Kreuzungen verteuern"
```

### Task 3: Datenmodell, API, MCP

**Files:**
- Create: `backend/alembic/versions/0095_linksabbieger.py` (`convoys.gemiedene_kreuzungen` JSON NOT NULL, `server_default '[]'`; `routes.linksabbieger` JSON NULL)
- Modify: `backend/app/models/convoy.py`, `backend/app/models/route.py`
- Modify: `backend/app/schemas/convoy.py` (`KreuzungPunkt`, Feld in `ConvoyUpdate` und `ConvoyResponse`), `backend/app/schemas/route.py` (`LinksabbiegerEntry`, Feld in der Route-Antwort neben `durchfahrtsverbote`)
- Modify: `backend/app/api/routes/convoys.py` (Antwort, `zusammenlegen` beim Speichern)
- Modify: `backend/app/api/routes/routing.py` (`meiden=convoy.gemiedene_kreuzungen`, Speichern bei neuer und bestehender Route, GET-Antwort, Antwort nach Berechnung)
- Modify: `backend/app/mcp/tools_read.py` (`"linksabbieger": route.linksabbieger` neben `durchfahrtsverbote`)
- Test: `backend/tests/test_linksabbieger_api.py`

**Interfaces:**
- Consumes: Task 1 (`zusammenlegen`, `MAX_PUNKTE`), Task 2 (`calculate_route(..., meiden=…)`)
- Produces:
  - `class KreuzungPunkt(BaseModel)`: `lat: float` (−90…90), `lon: float` (−180…180), `name: str` (max 120, Vorgabe `""`), `extra="forbid"`
  - `ConvoyUpdate.gemiedene_kreuzungen: list[KreuzungPunkt] | None` (max `MAX_PUNKTE`; `None` = nicht ändern, `[]` = leeren)
  - `ConvoyResponse.gemiedene_kreuzungen: list[KreuzungPunkt] = []`
  - `class LinksabbiegerEntry(BaseModel)`: `km, m, lat, lon, strasse, von_strasse, stufe: Literal["offen", "nicht_umfahrbar"]`
  - Route-Antworten (GET route, POST calculate): `linksabbieger: list[LinksabbiegerEntry] | None`

- [ ] **Step 1: Tests schreiben** (Fixture-Muster wie `verband` in `tests/test_lkw_verbote.py`)

```python
async def test_berechnung_speichert_die_liste(...): ...        # gestelltes GH = Probe → GET route hat 1 Eintrag "offen"
async def test_meiden_per_put_und_neu_berechnen(...): ...       # PUT [{lat,lon,name}] → nächste GH-Anfrage enthält kreuzung_0
async def test_doppelte_punkte_werden_zusammengelegt(...): ...  # PUT zwei Punkte 10 m auseinander → Antwort hat einen
async def test_leeren_mit_leerer_liste(...): ...                # PUT [] → [], PUT ohne Feld → unverändert
@pytest.mark.parametrize("koerper", [lat 91, lon 181, 51 Punkte, name 121 Zeichen, unbekanntes Feld, null in der Liste])
async def test_unsinn_ist_422(...): ...
async def test_alte_route_ohne_liste_ist_none(...): ...         # routes.linksabbieger NULL → GET liefert null
async def test_beobachter_darf_nicht_meiden(...): ...           # PUT als Beobachter → 403, wie die übrigen Konvoi-Felder
async def test_mcp_liest_die_liste(...): ...                    # tools_read-Route nennt linksabbieger
def test_alter_wiederherstellungspunkt_ohne_feld():             # wiederherstellung.zeile_zurueck(Convoy, Zeile ohne Schlüssel)
    ...                                                         #   → gemiedene_kreuzungen == []
```

- [ ] **Step 2: Laufen lassen, schlägt fehl**

Run: `cd backend && pytest tests/test_linksabbieger_api.py -v`
Expected: FAIL (Spalte/Feld fehlt)

- [ ] **Step 3: Migration, Modelle, Schemas, Routen umsetzen**

Beim PUT schreibt `update_convoy` die Liste als `[p.model_dump() for p in …]` nach `zusammenlegen`. Kein eigener Audit-Eintrag (andere Routing-Felder wie `road_preference` haben auch keinen).

- [ ] **Step 4: Tests grün, dazu die Nachbarn**

Run: `cd backend && alembic upgrade head && pytest tests/test_linksabbieger_api.py tests/test_wiederherstellung.py tests/test_marschbefehl_fwdv.py -v && ruff check app/`
Expected: PASS. Ein Wiederherstellungspunkt von vor 0095 kommt mit `gemiedene_kreuzungen == []` zurück (`zeile_zurueck` setzt den Standardwert).

- [ ] **Step 5: Commit**

```bash
git add backend/alembic/versions/0095_linksabbieger.py backend/app backend/tests/test_linksabbieger_api.py
git commit -m "Gemiedene Kreuzungen am Konvoi, Linksabbieger an der Route"
```

### Task 4: Marschbefehl, Word-Vorlage, Roadbook

**Files:**
- Modify: `backend/app/services/pdf.py` (`_linksabbieger(pdf, eintraege, total_w)` unter 3. „Besondere Einzelheiten“, direkt nach `_durchfahrtsverbote`; aus `route`, kein neues Argument)
- Modify: `backend/app/services/marschbefehl_vorlage.py` (`Liste("linksabbieger", "Linksabbiegen über Gegenverkehr", (km, text, stufe))` in `LISTEN`; Werte in `kontext()` aus `route`; Einträge in `beispiel_kontext()`; Abschnitt in `beispielvorlage()` wie bei `durchfahrtsverbote`)
- Modify: `backend/app/services/roadbook.py` (`hinweis_rows`: Zeile mit Symbol `↰`, Titel `linksabbieger.text(e)`, Detail bei `nicht_umfahrbar` „ließ sich nicht umfahren“, Hervorhebung `warnung`)
- Test: `backend/tests/test_linksabbieger_ausdruck.py`

**Interfaces:**
- Consumes: `linksabbieger.text` (Task 1), `Route.linksabbieger` (Task 3)

- [ ] **Step 1: Tests schreiben**

```python
def test_marschbefehl_nennt_die_stelle(gedruckt): ...          # "Linksabbiegen über Gegenverkehr auf B 17" und "km 4,1"
def test_marschbefehl_ohne_stellen_druckt_nichts(gedruckt): ...  # [] und None → keine Zeile, kein Kopf
def test_roadbook_setzt_die_stelle_als_hinweiszeile(): ...     # Symbol "↰", nach m sortiert zwischen den übrigen Hinweisen
def test_das_symbol_steht_in_der_schrift(): ...                # wie in test_lkw_verbote.py, für "↰"
def test_vorlage_kennt_die_liste(): ...                        # "linksabbieger" in LISTEN, Beispiel hat Einträge, Probelauf ok
```

`gedruckt` wie die gleichnamige Fixture in `tests/test_lkw_verbote.py`.

- [ ] **Step 2: Laufen lassen, schlägt fehl**

Run: `cd backend && pytest tests/test_linksabbieger_ausdruck.py -v`
Expected: FAIL

- [ ] **Step 3: Umsetzen.** Steht `↰` nicht in DejaVu Sans, nimmt das Roadbook `↶` und der Test prüft das gewählte Zeichen.

- [ ] **Step 4: Tests grün, dazu die Hüter der Vorlage**

Run: `cd backend && pytest tests/test_linksabbieger_ausdruck.py tests/test_marschbefehl_vorlage.py tests/test_marschbefehl_fwdv.py tests/test_roadbook.py -v`
Expected: PASS (`test_marschbefehl_vorlage.py` hält `kontext()` und `FELDER`/`LISTEN` deckungsgleich)

- [ ] **Step 5: Commit**

```bash
git commit -am "Linksabbieger in Marschbefehl, Word-Vorlage und Roadbook"
```

### Task 5: Planung im Frontend

**Files:**
- Modify: `frontend/src/lib/api/index.ts` (`LinksabbiegerEntry`, `KreuzungPunkt`; `linksabbieger` an der Route-Antwort, `gemiedene_kreuzungen` an `Convoy`)
- Create: `frontend/src/lib/route/linksabbieger.ts` (`linksabbiegerText(e)`, wörtlich wie das Backend, Kopfkommentar mit Verweis)
- Create: `frontend/src/lib/components/Linksabbieger.svelte`
- Modify: `frontend/src/lib/route/hinweise.ts` (Einträge zählen in `anzahl`; `nicht_umfahrbar` macht nicht `kritisch`, es ist ein Hinweis, keine Sperre)
- Modify: `frontend/src/routes/o/[slug]/plan/+page.svelte` (Feld `linksabbieger` in `route` an beiden Stellen, an denen es gesetzt wird; Block nach `DurchfahrtsVerbote`)
- Test: `frontend/e2e/linksabbieger.spec.ts`

**Interfaces:**
- Consumes: Route-Antwort `linksabbieger`, Convoy `gemiedene_kreuzungen`, `convoysApi.update(id, { gemiedene_kreuzungen })` (PUT), bestehendes `calculateRoute()`
- Produces: `<Linksabbieger eintraege gemieden onZeigen onMeiden onZulassen />`
  - `eintraege: LinksabbiegerEntry[] | null | undefined`, `null` = kein Block
  - `gemieden: KreuzungPunkt[]`
  - `onMeiden(e: LinksabbiegerEntry)`, `onZulassen(p: KreuzungPunkt)`: die Seite schickt die neue Liste per PUT und ruft danach `calculateRoute({ reiterWechseln: false })`

Verhalten des Blocks (Aufbau wie `DurchfahrtsVerbote.svelte`, `<details>`, Befund-Chips):
- Kopf „↰ Linksabbiegen“, Befund `✓ keine` / `n Stellen` (gelb) / `n nicht umfahrbar` (rot).
- Je Stelle: Kilometer als Knopf (Karte), Text, Knopf **Meiden** (bei `offen`).
- Darunter „Gemieden“: jeder gespeicherte Punkt mit Namen und **Wieder zulassen**.
- Fester Hinweistext: „Gemieden wird die Zufahrt aus der Nebenstraße an dieser Kreuzung, auch geradeaus und nach rechts. Ampeln kennt das Routing nicht – eine Kreuzung mit Ampel steht ebenfalls hier.“
- Nach dem Neuberechnen zeigt die Seite einmal den Unterschied: „Neue Route: +1,5 km, +2 min“ (aus Strecke und Dauer vorher/nachher, deutsch formatiert).

- [ ] **Step 1: E2E-Tests schreiben** (echte App, `mockTrack`/Route-Mocks wie in `frontend/e2e/lkw-verbote.spec.ts`)

```ts
test('eine Stelle steht mit Straße und Kilometer da', ...)          // "Linksabbiegen über Gegenverkehr auf B 17", "km 4,1"
test('Meiden schickt den Punkt und rechnet neu', ...)                // PUT-Körper == { gemiedene_kreuzungen: [{ lat, lon, name: 'B 17' }] }, danach POST …/route/calculate
test('der Unterschied zur alten Route wird genannt', ...)            // Mock 5011 m → 6516 m: "+1,5 km"
test('Wieder zulassen nimmt genau diesen Punkt heraus', ...)         // zwei gespeichert, einer zugelassen → PUT mit dem anderen
test('nicht umfahrbar steht rot da und hat keinen Meiden-Knopf', ...)
test('eine alte Route ohne Liste zeigt keinen Block', ...)           // linksabbieger: null → kein section[aria-label="Linksabbiegen"]
test('der Text steht wörtlich wie im Backend', ...)                  // Vergleich mit Text aus linksabbieger.py, gelesen per fs wie in den übrigen Zwei-Stellen-Tests
```

- [ ] **Step 2: Laufen lassen, schlägt fehl**

Run: `cd frontend && npx playwright test e2e/linksabbieger.spec.ts --trace off`
Expected: FAIL

- [ ] **Step 3: Umsetzen**

- [ ] **Step 4: Grün, dazu Typen und Nachbarn**

Run: `cd frontend && npm run check && npx playwright test e2e/linksabbieger.spec.ts e2e/lkw-verbote.spec.ts e2e/planung-am-telefon.spec.ts --trace off`
Expected: PASS, svelte-check ohne Fehler

- [ ] **Step 5: Commit**

```bash
git add frontend/src frontend/e2e/linksabbieger.spec.ts
git commit -m "Planung: Linksabbieger zeigen und gezielt meiden"
```

### Task 6: Doku und Gesamtlauf

**Files:**
- Modify: `wiki/Konvoi-Planung.md`: Abschnitt „Linksabbiegen über Gegenverkehr“ nach „Lkw-Verbote und Zufahrtsbeschränkungen“ (was erkannt wird, Rampe zählt nicht, Meiden/Wieder zulassen, Zufahrt statt Abbiegen, Ampeln, nicht umfahrbar)
- Modify: `wiki/Marschbefehl-Export.md`: Liste `linksabbieger` in der Feldübersicht der Word-Vorlage
- Modify: `CLAUDE.md`: Absatz unter „Durchfahrtshöhen und Gewichtsgrenzen“ (Regeln, warum nicht `turn_penalty`, Texte zweimal, `None` ≠ `[]`, Fläche im Custom Model neben dem Kartengebiet, Tests)
- Modify: `CHANGELOG.md`: Zeile unter `[Unreleased]` → „Neu“

- [ ] **Step 1: Doku schreiben**

- [ ] **Step 2: Gesamtlauf**

Run: `cd backend && ruff check app/ && pytest tests/ -q` und `cd frontend && npm run check && npm run test:e2e -- --trace off`
Expected: alles grün

- [ ] **Step 3: Commit, Push, PR**

```bash
git commit -am "Doku: Linksabbiegen über Gegenverkehr"
git push -u origin claude/wizardly-cannon-82pbf1
```

- [ ] **Step 4: Prüfung im Betrieb (nach dem Deploy, nicht in der CI)**: Konvoi Kindergarten Fuchstal → B 17 Nord. Erwartet: Römerkessel gemeldet; nach „Meiden“ Bahnhofstraße/LL 6 über das Kreuz, ca. 6,5 km statt 5,0 km, ohne Wenden auf der B 17. Gegenprobe nach Süden: keine Meldung.
