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
import uuid

import pytest
from sqlalchemy import delete, select

from app.database import AsyncSessionLocal
from app.models.rastplatz import Rastplatz
from app.schemas.rastplatz import RastplatzDaten
from app.services import datensaetze, overpass
from app.services import rastplatz_osm as osm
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


# ── Durch die App ────────────────────────────────────────────────────────


@pytest.fixture(autouse=True)
async def leer(reset_db_engine):  # noqa: F811
    async def weg():
        async with AsyncSessionLocal() as db:
            await db.execute(delete(Rastplatz))
            await db.commit()
    await weg()
    yield
    await weg()


@pytest.fixture
def overpass_antwort(monkeypatch):
    zustand = {"elemente": [], "aufrufe": 0, "fehler": None}

    async def abrufen(query, timeout=40.0, cache_s=0):
        zustand["aufrufe"] += 1
        if zustand["fehler"]:
            raise zustand["fehler"]
        assert '"ISO3166-1"="DE"' in query and cache_s > 0
        return {"elements": zustand["elemente"]}

    monkeypatch.setattr(overpass, "_post_overpass", abrufen)
    return zustand


async def _bestand() -> dict[str, Rastplatz]:
    async with AsyncSessionLocal() as db:
        return {r.name: r for r in (await db.execute(select(Rastplatz))).scalars().all()}


async def test_vorschau_schreibt_nichts_uebernahme_schon(client, chef, hosting, overpass_antwort):
    overpass_antwort["elemente"] = [
        way(1, 48.0, 11.0, highway="services", name="Rastanlage Nord", toilets="yes"),
        way(2, 48.1, 11.0, amenity="parking", hgv="designated", name="Lkw-Parkplatz Süd", **{"capacity:hgv": "12"}),
    ]
    r = await client.post("/api/admin/rastplaetze/osm/vorschau", json={"land": "DE"}, headers=h(chef))
    assert r.status_code == 200 and r.json()["neu"]["anzahl"] == 2
    assert await _bestand() == {}

    r = (await client.post("/api/admin/rastplaetze/osm/uebernehmen", json={"land": "DE"}, headers=h(chef))).json()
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
    r = (await client.post("/api/admin/rastplaetze/osm/uebernehmen", json={"land": "DE"}, headers=h(chef))).json()
    assert r["von_hand"]["namen"] == ["Rastanlage Nord"] and r["aktualisiert"]["namen"] == ["Lkw-Parkplatz Süd"]
    b = await _bestand()
    assert b["Rastanlage Nord"].fahrtrichtung_grad == 90 and b["Rastanlage Nord"].versorgung == ["wc"]
    assert b["Lkw-Parkplatz Süd"].stellplaetze_lkw == 15


async def test_overpass_abbruch_uebernimmt_nichts(client, chef, hosting, overpass_antwort):
    overpass_antwort["fehler"] = overpass.OverpassUnvollstaendig("runtime error: timeout")
    r = await client.post("/api/admin/rastplaetze/osm/uebernehmen", json={"land": "DE"}, headers=h(chef))
    assert r.status_code == 502 and "nichts übernommen" in r.json()["detail"]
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
