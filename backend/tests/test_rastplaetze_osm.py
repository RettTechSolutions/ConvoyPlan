"""Rastplätze aus OpenStreetMap übernehmen (services/rastplatz_osm.py).

Die Zusagen:

- **Nur Großfahrzeug-Plätze**: Rastanlagen, Parkplätze an der Autobahn, Parkplätze mit
  `hgv` oder `capacity:hgv` — nicht, was Lkw ausschließt oder privat ist.
- **Ein Ort, ein Eintrag**: Rastanlage und Lkw-Parkplatz darin werden einer, mit den
  Stellplätzen des Parkplatzes.
- **Hand schlägt Import, Redaktion schlägt OSM**: ein bearbeiteter Eintrag bleibt, ein
  OSM-Ort neben einem Redaktionseintrag kommt nicht dazu.
- **Entfernt wird nur sicher Verschwundenes** — nie bei einer verdächtig kleinen Antwort.
- **Vorschau schreibt nichts, Übernahme übernimmt**, beide über den Zwischenspeicher von
  `overpass` (dieselbe Antwort); ein Abbruch von Overpass übernimmt nichts.
- **Die Quelle geht mit**: in den Stand und in die Empfehlung (ODbL).
"""
import asyncio
import json
import math
import random
import time
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import delete, select

from app.database import AsyncSessionLocal
from app.models.audit_log import AuditLog
from app.models.rastplatz import Rastplatz
from app.models.settings import SystemSetting
from app.schemas.rastplatz import RastplatzDaten
from app.services import datensaetze, overpass
from app.services import rastplatz_osm as osm
from app.services import rastplatz_osm_auftrag as auftrag
from app.services import rastplatz_osm_lauf as osm_lauf
from app.services.fuel import haversine_m
from tests.aktionsseite_fixtures import client, h, reset_db_engine  # noqa: F401
from tests.test_datenbezug import chef, hosting  # noqa: F401


def node(i, lat, lon, **tags):
    return {"type": "node", "id": i, "lat": lat, "lon": lon, "tags": tags}


def way(i, lat, lon, **tags):
    return {"type": "way", "id": i, "center": {"lat": lat, "lon": lon}, "tags": tags}


# ── Abbildung ────────────────────────────────────────────────────────────


def test_was_zaehlt_und_was_nicht():
    elemente = [
        way(1, 48.0, 11.0, highway="services", name="Rastanlage Holzkirchen Ost"),
        node(2, 48.1, 11.0, highway="rest_area"),
        way(3, 48.2, 11.0, amenity="parking", hgv="designated", **{"capacity:hgv": "ca. 25"}),
        way(4, 48.3, 11.0, amenity="parking"),  # Pkw-Parkplatz
        way(5, 48.4, 11.0, amenity="parking", hgv="yes", access="private"),
        node(6, 48.5, 11.0, highway="rest_area", hgv="no"),
        way(7, 48.6, 11.0, highway="services", name="Autohof Lohfelden", fuel="yes", shower="yes"),
        way(8, 48.7, 11.0),  # ohne Lage-Tags
        {"type": "way", "id": 9, "tags": {"highway": "services"}},  # ohne Mittelpunkt
    ]
    k = {x.osm_ref: x for x in osm.aus_overpass({"elements": elemente})}
    assert set(k) == {"way/1", "node/2", "way/3", "way/7"}
    assert k["way/1"].daten.art == "rastanlage"
    assert k["node/2"].daten.name == "Lkw-Parkplatz" and k["node/2"].daten.art == "parkplatz"
    assert k["way/3"].daten.stellplaetze_lkw == 25
    assert k["way/7"].daten.art == "autohof" and k["way/7"].daten.versorgung == ["tanken", "dusche"]


def test_hinweis_und_laenge():
    (k,) = osm.aus_overpass({"elements": [way(1, 48.0, 11.0, amenity="parking", hgv="yes", fee="yes",
                                               maxstay="24 h", maxlength="18,75 m", ref="A 8")]})
    assert k.daten.hinweis == "gebührenpflichtig; Höchstparkdauer 24 h"
    assert k.daten.max_laenge_m == 18.75
    assert k.daten.name == "Lkw-Parkplatz A 8"


def test_rastanlage_und_parkplatz_darin_werden_ein_eintrag():
    elemente = [
        way(10, 48.0002, 11.0002, amenity="parking", hgv="designated", **{"capacity:hgv": "40"}, toilets="yes"),
        way(11, 48.0, 11.0, highway="services", name="Rastanlage Irschenberg Süd"),
        node(12, 48.0005, 11.0, highway="rest_area"),
        way(13, 48.05, 11.0, highway="rest_area", name="Parkplatz Weit weg"),
    ]
    kandidaten = osm.aus_overpass({"elements": elemente})
    assert [k.daten.name for k in kandidaten] == ["Rastanlage Irschenberg Süd", "Parkplatz Weit weg"]
    ort = kandidaten[0]
    assert ort.osm_ref == "way/11" and set(ort.zusammengefasst) == {"way/10", "node/12"}
    assert ort.daten.stellplaetze_lkw == 40 and ort.daten.versorgung == ["wc"]


def test_abfrage_nur_bekannte_laender():
    assert '"ISO3166-1"="AT"' in osm.abfrage("AT")
    with pytest.raises(ValueError):
        osm.abfrage("XX")
    with pytest.raises(ValueError):
        osm.abfrage('DE"];out;')


@pytest.mark.parametrize("land", sorted(osm.LAENDER))
def test_kacheln_decken_den_rahmen_ab(land):
    s, w, n, o = osm.RAHMEN[land]
    k = osm.kacheln(land)
    assert all(ks < kn and kw < ko for ks, kw, kn, ko in k)
    assert all(kn - ks <= osm.KACHEL_GRAD + 1e-9 and ko - kw <= osm.KACHEL_GRAD + 1e-9 for ks, kw, kn, ko in k)
    flaeche = sum((kn - ks) * (ko - kw) for ks, kw, kn, ko in k)
    assert flaeche == pytest.approx((n - s) * (o - w), rel=1e-3)
    assert min(x[0] for x in k) == s and max(x[2] for x in k) == n
    assert min(x[1] for x in k) == w and max(x[3] for x in k) == o


def test_kachelabfrage_bleibt_im_land_und_kurz():
    q = osm.abfrage("DE", (47.2, 5.8, 50.0, 8.9))
    assert q.count("(area.land)(47.2,5.8,50.0,8.9)") == 3
    assert f"[timeout:{osm.QL_TIMEOUT_S}]" in q and osm.QL_TIMEOUT_S <= 60


def test_zusammenfuehren_ohne_doppelte():
    a = {"elements": [way(1, 48.0, 11.0, highway="services"), node(2, 48.0, 11.0, highway="rest_area")]}
    b = {"elements": [way(1, 48.0, 11.0, highway="services"), way(2, 48.1, 11.0, highway="services")]}
    zusammen = osm.zusammenfuehren([a, {}, b])["elements"]
    assert [(e["type"], e["id"]) for e in zusammen] == [("way", 1), ("node", 2), ("way", 2)]


def _status(code, text=""):
    anfrage = httpx.Request("POST", "https://overpass.example/api/interpreter")
    return httpx.HTTPStatusError("x", request=anfrage, response=httpx.Response(code, text=text, request=anfrage))


def test_fehlertext_nennt_was_overpass_sagte():
    assert "ausgelastet (HTTP 429)" in osm_lauf.fehlertext(_status(429))
    assert "ausgelastet (HTTP 504)" in osm_lauf.fehlertext(_status(504))
    assert "ausgelastet (HTTP 502)" in osm_lauf.fehlertext(_status(502))
    html = '<p><strong style="color:#FF0000">Error</strong>: line 1: parse error: Unknown   type "x" </p>'
    assert osm_lauf.fehlertext(_status(400, html)) == (
        'Overpass hat die Abfrage abgelehnt (HTTP 400: line 1: parse error: Unknown type "x")')
    assert osm_lauf.fehlertext(_status(500)) == "Overpass hat die Abfrage abgelehnt (HTTP 500)"
    assert "nicht rechtzeitig" in osm_lauf.fehlertext(httpx.ReadTimeout("x"))


async def test_eine_gescheiterte_kachel_laesst_alles_scheitern(client, chef, hosting, overpass_antwort, monkeypatch):
    echt = overpass._post_overpass
    abfragen: list[str] = []

    async def dritte_besetzt(query, timeout=40.0, cache_s=0, **kw):
        abfragen.append(query)
        if len(abfragen) == 3:
            raise _status(429)
        return await echt(query, timeout, cache_s, **kw)

    monkeypatch.setattr(overpass, "_post_overpass", dritte_besetzt)
    overpass_antwort["elemente"] = [way(1, 48.0, 11.0, highway="services", name="Rastanlage Nord")]
    a = await _import(client, chef, "uebernehmen")
    n = len(osm.kacheln("DE"))
    assert a["zustand"] == "fehler" and a["ergebnis"] is None
    assert "HTTP 429" in a["fehler"] and f"Abschnitt 3 von {n}" in a["fehler"]
    assert len(abfragen) == 3  # nacheinander: nach dem Fehler keine weitere
    assert await _bestand() == {}


# ── Abgleich ─────────────────────────────────────────────────────────────


def _kand(ref, lat, name="X", **mehr):
    return osm.Kandidat(osm_ref=ref, rang=0, daten=RastplatzDaten(name=name, lat=lat, lon=11.0, **mehr))


def _osm(ref, lat, name="X", land="DE", geaendert=False, **mehr):
    d = RastplatzDaten(name=name, lat=lat, lon=11.0, **mehr)
    gespeichert = RastplatzDaten(name=name + " (bearbeitet)", lat=lat, lon=11.0, **mehr) if geaendert else d
    return osm.Bestand(id=str(uuid.uuid4()), quelle="osm", daten=gespeichert, osm_ref=ref, osm_land=land,
                       osm_hash=osm.inhalt_hash(d))


def test_neu_aktualisiert_unveraendert_von_hand():
    bestand = [_osm("way/1", 48.0), _osm("way/2", 48.1), _osm("way/3", 48.2, geaendert=True)]
    plan = osm.planen("DE", [
        _kand("way/1", 48.0), _kand("way/2", 48.1, stellplaetze_lkw=30), _kand("way/3", 48.2, stellplaetze_lkw=9),
        _kand("way/4", 48.3),
    ], bestand)
    assert plan.unveraendert == 1
    assert [b.osm_ref for b, _ in plan.aktualisieren] == ["way/2"]
    assert [b.osm_ref for b in plan.von_hand] == ["way/3"]
    assert [k.osm_ref for k in plan.neu] == ["way/4"]
    assert plan.entfernen == []


def test_redaktion_schlaegt_osm():
    redaktion = osm.Bestand(id="r", quelle="redaktion", daten=RastplatzDaten(name="Autohof", lat=48.0, lon=11.0))
    plan = osm.planen("DE", [_kand("way/1", 48.0005)], [redaktion])
    assert plan.neu == [] and [k.osm_ref for k in plan.neben_redaktion] == ["way/1"]


def test_entfernt_wird_nur_sicher_verschwundenes():
    bestand = [_osm("way/1", 48.0), _osm("way/2", 48.1), _osm("way/3", 48.2, geaendert=True),
               _osm("way/9", 47.0, land="AT")]
    plan = osm.planen("DE", [_kand("way/1", 48.0), _kand("way/5", 48.5)], bestand)
    assert [b.osm_ref for b in plan.entfernen] == ["way/2"]  # AT bleibt, bearbeitet bleibt
    assert [b.osm_ref for b in plan.von_hand] == ["way/3"]


def test_verdaechtig_kleine_antwort_entfernt_nichts():
    bestand = [_osm(f"way/{i}", 48 + i / 100) for i in range(10)]
    plan = osm.planen("DE", [_kand("way/0", 48.0)], bestand)
    assert plan.entfernen == [] and plan.entfernen_ausgesetzt is True


def test_ort_wechselt_sein_osm_objekt():
    # Der Eintrag hing an way/1; jetzt ist way/2 der Ort, way/1 darin zusammengefasst.
    k = _kand("way/2", 48.0)
    k.zusammengefasst.append("way/1")
    plan = osm.planen("DE", [k], [_osm("way/1", 48.0)])
    assert len(plan.aktualisieren) == 1 and plan.entfernen == [] and plan.neu == []


# ── Ein ganzes Land ──────────────────────────────────────────────────────
# Gemeldet: die Vorschau für Deutschland endete mit einer 502 ohne Text. Das
# Zusammenfassen verglich jeden Ort mit jedem (10 000 Orte: über 30 s), und zwar
# in der Event-Loop — die Instanz stand so lange still.


def _alt_zusammenfassen(punkte):
    """Die alte Regel als Vergleich: jeder Ort geht an den ersten behaltenen innerhalb NAH_M."""
    behalten, ziel = [], {}
    for ref, lat, lon in punkte:
        z = next((b for b in behalten if haversine_m(b[2], b[1], lon, lat) < osm.NAH_M), None)
        if z is None:
            behalten.append((ref, lat, lon))
        else:
            ziel[ref] = z[0]
    return [b[0] for b in behalten], ziel


def _streuen(anzahl, seed, lat_bereich):
    """Haufen naher Orte (in, an und knapp jenseits von NAH_M) über ein Gebiet verteilt."""
    rnd = random.Random(seed)
    elemente = []
    while len(elemente) < anzahl:
        lat, lon = rnd.uniform(*lat_bereich), rnd.uniform(-20, 30)
        for _ in range(rnd.randint(1, 4)):
            d = rnd.choice([rnd.uniform(0, 140), rnd.uniform(140, 160), rnd.uniform(160, 400)])
            winkel = rnd.uniform(0, 2 * math.pi)
            dlat = d * math.cos(winkel) / 111_195
            dlon = d * math.sin(winkel) / (111_195 * math.cos(math.radians(lat)))
            elemente.append(node(len(elemente), lat + dlat, lon + dlon, highway="rest_area"))
    return elemente


@pytest.mark.parametrize("lat_bereich", [(47.0, 55.0), (69.0, 71.0), (-1.0, 1.0)])
def test_zusammenfassen_wie_jeder_gegen_jeden(lat_bereich):
    elemente = _streuen(1500, seed=7, lat_bereich=lat_bereich)
    kandidaten = osm.aus_overpass({"elements": elemente})
    # Gleiche Reihenfolge wie aus_overpass: alle gleichen Rangs, unbenannt, ohne Stellplätze → nach osm_ref.
    punkte = sorted(((f"node/{e['id']}", e["lat"], e["lon"]) for e in elemente), key=lambda p: p[0])
    behalten, ziel = _alt_zusammenfassen(punkte)
    assert [k.osm_ref for k in kandidaten] == behalten
    assert {r: k.osm_ref for k in kandidaten for r in k.zusammengefasst} == ziel
    assert ziel, "die Probe muss Orte enthalten, die zusammengefasst werden"


def test_ein_ganzes_land_in_sekunden():
    elemente = _streuen(20_000, seed=1, lat_bereich=(47.0, 55.0))
    t0 = time.perf_counter()
    kandidaten = osm.aus_overpass({"elements": elemente})
    assert time.perf_counter() - t0 < 5  # jeder gegen jeden: über zwei Minuten
    redaktion = [osm.Bestand(id=f"r{i}", quelle="redaktion", daten=k.daten) for i, k in enumerate(kandidaten[::3])]
    t0 = time.perf_counter()
    plan = osm.planen("DE", kandidaten, redaktion)
    assert time.perf_counter() - t0 < 5
    assert len(plan.neben_redaktion) >= len(redaktion) and len(plan.neu) + len(plan.neben_redaktion) == len(kandidaten)


# ── Durch die App ────────────────────────────────────────────────────────


@pytest.fixture(autouse=True)
async def leer(reset_db_engine):  # noqa: F811
    async def weg():
        async with AsyncSessionLocal() as db:
            await db.execute(delete(Rastplatz))
            await db.execute(delete(SystemSetting).where(SystemSetting.key == auftrag.SCHLUESSEL))
            await db.commit()
    await weg()
    yield
    await weg()


@pytest.fixture
def overpass_antwort(monkeypatch):
    zustand = {"elemente": [], "aufrufe": 0, "fehler": None}

    async def abrufen(query, timeout=40.0, cache_s=0, lokal_erlaubt=True):
        zustand["aufrufe"] += 1
        if zustand["fehler"]:
            raise zustand["fehler"]
        assert '"ISO3166-1"="DE"' in query and cache_s > 0 and lokal_erlaubt is False
        return {"elements": zustand["elemente"]}

    monkeypatch.setattr(overpass, "_post_overpass", abrufen)
    return zustand


async def _import(client, chef, art, land="DE", status=202):  # noqa: F811
    """Auftrag starten und abwarten, bis er fertig oder gescheitert ist."""
    r = await client.post(f"/api/admin/rastplaetze/osm/{art}", json={"land": land}, headers=h(chef))
    assert r.status_code == status, r.text
    if status != 202:
        return r.json()
    assert r.json()["zustand"] == "laeuft" and r.json()["art"] == art
    for _ in range(500):
        a = (await client.get("/api/admin/rastplaetze/osm/auftrag", headers=h(chef))).json()
        if a["zustand"] != "laeuft":
            assert a["id"] == r.json()["id"]
            return a
        await asyncio.sleep(0.02)
    raise AssertionError("Auftrag wurde nicht fertig")


async def _bestand() -> dict[str, Rastplatz]:
    async with AsyncSessionLocal() as db:
        return {r.name: r for r in (await db.execute(select(Rastplatz))).scalars().all()}


async def test_vorschau_schreibt_nichts_uebernahme_schon(client, chef, hosting, overpass_antwort):
    overpass_antwort["elemente"] = [
        way(1, 48.0, 11.0, highway="services", name="Rastanlage Nord", toilets="yes"),
        way(2, 48.1, 11.0, amenity="parking", hgv="designated", name="Lkw-Parkplatz Süd", **{"capacity:hgv": "12"}),
    ]
    a = await _import(client, chef, "vorschau")
    assert a["zustand"] == "fertig" and a["ergebnis"]["neu"]["anzahl"] == 2
    assert await _bestand() == {}

    r = (await _import(client, chef, "uebernehmen"))["ergebnis"]
    assert r["neu"]["anzahl"] == 2
    b = await _bestand()
    assert b["Rastanlage Nord"].quelle == "osm" and b["Rastanlage Nord"].osm_ref == "way/1"
    assert b["Lkw-Parkplatz Süd"].stellplaetze_lkw == 12 and b["Lkw-Parkplatz Süd"].osm_land == "DE"

    # Von Hand nachgetragen: die Fahrtrichtung, die OSM nicht kennt. Der nächste Import lässt sie stehen.
    eintrag = (await client.get("/api/admin/rastplaetze", headers=h(chef))).json()["eintraege"]
    nord = next(e for e in eintrag if e["name"] == "Rastanlage Nord")
    assert nord["quelle"] == "osm" and nord["osm_ref"] == "way/1"
    felder = {k: nord[k] for k in ("name", "lat", "lon", "art", "stellplaetze_lkw", "max_laenge_m",
                                   "richtung", "versorgung", "hinweis")}
    await client.put(f"/api/admin/rastplaetze/{nord['id']}", json={**felder, "fahrtrichtung_grad": 90}, headers=h(chef))
    overpass_antwort["elemente"][0]["tags"]["shower"] = "yes"
    overpass_antwort["elemente"][1]["tags"]["capacity:hgv"] = "15"
    r = (await _import(client, chef, "uebernehmen"))["ergebnis"]
    assert r["von_hand"]["namen"] == ["Rastanlage Nord"] and r["aktualisiert"]["namen"] == ["Lkw-Parkplatz Süd"]
    b = await _bestand()
    assert b["Rastanlage Nord"].fahrtrichtung_grad == 90 and b["Rastanlage Nord"].versorgung == ["wc"]
    assert b["Lkw-Parkplatz Süd"].stellplaetze_lkw == 15


@pytest.mark.parametrize("pfad", ["vorschau", "uebernehmen"])
async def test_rechnen_haelt_die_instanz_nicht_an(client, chef, hosting, overpass_antwort, monkeypatch, pfad):
    """Abbilden und Planen laufen neben der Event-Loop: andere Anfragen kommen weiter dran."""
    echt = osm.aus_overpass

    def langsam(antwort):
        time.sleep(0.5)
        return echt(antwort)

    monkeypatch.setattr(osm, "aus_overpass", langsam)
    ticks = 0

    async def ticken():
        nonlocal ticks
        while True:
            await asyncio.sleep(0.02)
            ticks += 1

    ticker = asyncio.create_task(ticken())
    try:
        a = await _import(client, chef, pfad)
    finally:
        ticker.cancel()
    assert a["zustand"] == "fertig"
    assert ticks >= 10, f"Event-Loop stand während der Rechnung still ({ticks} Takte)"


async def test_antwortet_sofort_und_der_stand_bleibt_abrufbar(client, chef, hosting, overpass_antwort, monkeypatch):
    """Overpass braucht für ein Land Minuten — die Anfrage wartet nicht darauf (sonst 502 vom Proxy)."""
    frei = asyncio.Event()
    echt = overpass._post_overpass

    async def haengt(query, timeout=40.0, cache_s=0, **kw):
        await frei.wait()
        return await echt(query, timeout, cache_s, **kw)

    monkeypatch.setattr(overpass, "_post_overpass", haengt)
    overpass_antwort["elemente"] = [way(1, 48.0, 11.0, highway="services", name="Rastanlage Nord")]
    r = await client.post("/api/admin/rastplaetze/osm/vorschau", json={"land": "DE"}, headers=h(chef))
    assert r.status_code == 202 and r.json()["zustand"] == "laeuft"
    erster = r.json()

    # Derselbe Auftrag noch einmal: der laufende. Ein anderer: abgewiesen, mit Grund.
    nochmal = await client.post("/api/admin/rastplaetze/osm/vorschau", json={"land": "DE"}, headers=h(chef))
    assert nochmal.status_code == 202 and nochmal.json()["id"] == erster["id"]
    anderer = await client.post("/api/admin/rastplaetze/osm/uebernehmen", json={"land": "DE"}, headers=h(chef))
    assert anderer.status_code == 409 and "Vorschau für Deutschland" in anderer.json()["detail"]
    anderes_land = await client.post("/api/admin/rastplaetze/osm/vorschau", json={"land": "AT"}, headers=h(chef))
    assert anderes_land.status_code == 409
    stand = (await client.get("/api/admin/rastplaetze/osm/auftrag", headers=h(chef))).json()
    assert stand["id"] == erster["id"] and stand["zustand"] == "laeuft"

    frei.set()
    for _ in range(200):
        stand = (await client.get("/api/admin/rastplaetze/osm/auftrag", headers=h(chef))).json()
        if stand["zustand"] != "laeuft":
            break
        await asyncio.sleep(0.02)
    assert stand["zustand"] == "fertig" and stand["ergebnis"]["neu"]["namen"] == ["Rastanlage Nord"]
    assert stand["beendet"] is not None
    # Danach darf ein neuer Auftrag starten.
    assert (await _import(client, chef, "uebernehmen"))["zustand"] == "fertig"


async def test_uebernahme_steht_im_protokoll(client, chef, hosting, overpass_antwort):
    overpass_antwort["elemente"] = [way(1, 48.0, 11.0, highway="services", name="Rastanlage Nord")]
    await _import(client, chef, "uebernehmen")
    async with AsyncSessionLocal() as db:
        zeilen = (await db.execute(select(AuditLog).where(AuditLog.action == "admin.rastplatz.geaendert"))).scalars().all()
    details = [z.detail for z in zeilen if (z.detail or {}).get("aktion", "").startswith("osm_import")]
    assert {"aktion": "osm_import_gestartet", "land": "DE"} in details
    assert {"aktion": "osm_import", "land": "DE", "neu": 1, "aktualisiert": 0, "entfernt": 0} in details


async def test_fehler_ohne_importfehler_wird_gemeldet(client, chef, hosting, overpass_antwort, monkeypatch):
    def kaputt(antwort):
        raise RuntimeError("geheimes Innenleben")

    monkeypatch.setattr(osm, "aus_overpass", kaputt)
    a = await _import(client, chef, "vorschau")
    assert a["zustand"] == "fehler" and "Interner Fehler" in a["fehler"] and "geheim" not in a["fehler"]


def test_liegengebliebener_auftrag_gilt_als_abgebrochen():
    jetzt = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)
    laeuft = {"id": "a", "art": "uebernehmen", "land": "DE", "zustand": "laeuft",
              "gestartet": (jetzt - auftrag.FRIST + timedelta(seconds=1)).isoformat()}
    assert auftrag.lesen(json.dumps(laeuft), jetzt)["zustand"] == "laeuft"
    assert auftrag.besetzt(auftrag.lesen(json.dumps(laeuft), jetzt)) is not None
    alt = {**laeuft, "gestartet": (jetzt - auftrag.FRIST - timedelta(seconds=1)).isoformat()}
    a = auftrag.lesen(json.dumps(alt), jetzt)
    assert a["zustand"] == "fehler" and "abgebrochen" in a["fehler"]
    assert auftrag.besetzt(a) is None
    assert auftrag.lesen("", jetzt) is None and auftrag.lesen("{kaputt", jetzt) is None


async def test_overpass_abbruch_uebernimmt_nichts(client, chef, hosting, overpass_antwort):
    overpass_antwort["fehler"] = overpass.OverpassUnvollstaendig("runtime error: timeout")
    a = await _import(client, chef, "uebernehmen")
    assert a["zustand"] == "fehler" and "nichts übernommen" in a["fehler"] and a["ergebnis"] is None
    assert await _bestand() == {}


async def test_nur_hosting_nur_bekannte_laender(client, chef, overpass_antwort):
    assert (await client.post("/api/admin/rastplaetze/osm/vorschau", json={"land": "DE"},
                              headers=h(chef))).status_code == 409
    assert overpass_antwort["aufrufe"] == 0


async def test_unbekanntes_land_422(client, chef, hosting, overpass_antwort):
    for land in ("XX", "de", "DEU"):
        r = await client.post("/api/admin/rastplaetze/osm/vorschau", json={"land": land}, headers=h(chef))
        assert r.status_code == 422
    assert overpass_antwort["aufrufe"] == 0
    laender = (await client.get("/api/admin/rastplaetze/osm/laender", headers=h(chef))).json()
    assert {"code": "DE", "name": "Deutschland"} in laender


async def test_quelle_geht_in_den_stand():
    async with AsyncSessionLocal() as db:
        db.add(Rastplatz(name="Aus OSM", lat=48.0, lon=11.0, quelle="osm", osm_ref="way/1", osm_land="DE",
                         osm_hash="x"))
        db.add(Rastplatz(name="Redaktion", lat=48.1, lon=11.0))
        await db.commit()
        inhalt = await datensaetze.inhalt(db, datensaetze.RASTPLAETZE)
    nach_name = {e["name"]: e for e in inhalt["eintraege"]}
    assert nach_name["Aus OSM"]["quelle"] == "osm" and nach_name["Redaktion"]["quelle"] == "redaktion"
    # Die Verwaltungsfelder des Imports bleiben auf dem Hosting-Server.
    assert not {"osm_ref", "osm_land", "osm_hash"} & set(nach_name["Aus OSM"])


async def test_geojson_aus_overpass_turbo_traegt_die_quelle(client, chef, hosting):
    f = {"type": "Feature", "geometry": {"type": "Point", "coordinates": [11.0, 48.0]},
         "properties": {"@id": "way/77", "name": "Turbo-Autohof", "art": "autohof"}}
    r = (await client.post("/api/admin/rastplaetze/import", json={"features": [f]}, headers=h(chef))).json()
    assert r["angelegt"] == 1
    b = (await _bestand())["Turbo-Autohof"]
    assert b.quelle == "osm" and b.osm_ref == "way/77" and b.osm_land is None
