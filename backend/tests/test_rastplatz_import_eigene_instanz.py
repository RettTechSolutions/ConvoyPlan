"""Rastplatz-Import mit eigener Overpass-Instanz: gefragt nur, wenn das Land ganz in der Region liegt.

Gemeldet: Overpass lokal eingerichtet, `OVERPASS_URLS` ohne öffentlichen Server — der
Import scheiterte bei Abschnitt 1 von 12, weil er die eigene Instanz grundsätzlich
ausließ. Jetzt fragt er sie, wenn das Land laut Geofabrik-Index zu `LOKAL_ANTEIL` in
der Region liegt. Sonst und wenn sie für das ganze Land nichts findet, wie bisher nur
öffentlich: eine Instanz, die einen Teil des Landes nicht kennt, antwortete dort mit
leeren Kacheln, und der Abgleich läse das als abgerissene Rastplätze.
"""
from __future__ import annotations

import pytest

from app.services import geofabrik, overpass
from app.services import rastplatz_osm as osm
from app.services import rastplatz_osm_lauf as osm_lauf

LOKAL = "http://overpass/api/interpreter"
OEFFENTLICH = "https://overpass-api.de/api/interpreter"


def _rechteck(s, w, n, o) -> dict:
    return {"type": "Polygon", "coordinates": [[[w, s], [o, s], [o, n], [w, n], [w, s]]]}


def _feature(pfad: str, geom: dict, iso: list[str] | None = None) -> dict:
    props = {"id": pfad.rsplit("/", 1)[-1], "urls": {
        "pbf": f"https://download.geofabrik.de/{pfad}/{pfad.rsplit('/', 1)[-1]}-latest.osm.pbf"}}
    if iso is not None:
        props["iso3166-1:alpha2"] = iso
    return {"type": "Feature", "properties": props, "geometry": geom}


DE = _feature("europe/germany", _rechteck(47.2, 5.8, 55.1, 15.1), ["DE"])
AT = _feature("europe/austria", _rechteck(46.3, 9.5, 49.1, 17.2), ["AT"])
DACH = _feature("europe/dach", _rechteck(45.8, 5.8, 55.1, 17.2), ["DE", "AT", "CH"])
BAYERN = _feature("europe/germany/bayern", _rechteck(47.2, 8.9, 50.6, 13.9))
INDEX = [DE, AT, DACH, BAYERN]


def _ganz(land, pfade):
    return osm.land_ganz_in_region(land, INDEX, pfade, geofabrik.path_from_pbf_url)


# ── Regel ohne Netz ─────────────────────────────────────────────────────


def test_land_gleich_region():
    assert _ganz("DE", ["europe/germany"])


def test_land_in_zusammenfassung():
    assert _ganz("DE", ["europe/dach"])
    assert _ganz("AT", ["europe/dach"])


def test_zusammengesetzte_region_zaehlt_als_ganzes():
    assert _ganz("DE", ["europe/germany", "europe/austria"])


def test_teilregion_reicht_nicht():
    assert not _ganz("DE", ["europe/germany/bayern"])


def test_anderes_land_reicht_nicht():
    assert not _ganz("AT", ["europe/germany"])


def test_zusammenfassung_gilt_nicht_als_das_land():
    # DACH trägt DE unter seinen Codes — als Umriss von Deutschland zählt nur das
    # Feature mit genau ["DE"].
    ohne_de = [AT, DACH]
    assert not osm.land_ganz_in_region("DE", ohne_de, ["europe/austria"], geofabrik.path_from_pbf_url)


def test_unbekannte_region_oder_land():
    assert not _ganz("DE", ["europe/atlantis"])
    assert not _ganz("XX", ["europe/germany"])
    assert not _ganz("DE", [])


def test_knapp_nicht_ganz_darin():
    fast = _feature("europe/fast", _rechteck(47.2, 5.8, 55.1, 15.0))  # 1 % der Breite fehlt
    assert not osm.land_ganz_in_region("DE", [DE, fast], ["europe/fast"], geofabrik.path_from_pbf_url)


# ── Entscheidung mit Index und Konfiguration ─────────────────────────────


@pytest.fixture
def region(monkeypatch):
    from app.api.routes import region as region_routes

    osm_lauf._lokal_cache.clear()
    stand = {"pfade": ["europe/dach"], "abrufe": 0, "fehler": None}
    monkeypatch.setattr(region_routes, "_active_region_paths", lambda: list(stand["pfade"]))

    async def index():
        stand["abrufe"] += 1
        if stand["fehler"]:
            raise stand["fehler"]
        return INDEX

    monkeypatch.setattr(geofabrik, "index_features", index)
    monkeypatch.setattr(overpass, "OVERPASS_MIRRORS", [LOKAL])
    yield stand
    osm_lauf._lokal_cache.clear()


async def test_ohne_eigene_instanz_kein_index(region, monkeypatch):
    monkeypatch.setattr(overpass, "OVERPASS_MIRRORS", [OEFFENTLICH])
    assert not await osm_lauf.lokal_erlaubt("DE")
    assert region["abrufe"] == 0


async def test_mit_eigener_instanz_und_passender_region(region):
    assert await osm_lauf.lokal_erlaubt("DE")
    assert await osm_lauf.lokal_erlaubt("DE")
    assert region["abrufe"] == 1  # gemerkt


async def test_regionswechsel_entscheidet_neu(region):
    assert await osm_lauf.lokal_erlaubt("DE")
    region["pfade"] = ["europe/germany/bayern"]
    assert not await osm_lauf.lokal_erlaubt("DE")


async def test_index_nicht_abrufbar_heisst_oeffentlich(region):
    region["fehler"] = ConnectionError("weg")
    assert not await osm_lauf.lokal_erlaubt("DE")
    region["fehler"] = None
    assert await osm_lauf.lokal_erlaubt("DE")  # nicht als Nein gemerkt


# ── Abruf ────────────────────────────────────────────────────────────────


@pytest.fixture
def abrufe(monkeypatch, region):
    gefragt: list[bool] = []
    antworten = {True: [], False: []}

    async def abrufen(query, timeout=40.0, cache_s=0, lokal_erlaubt=True):
        gefragt.append(lokal_erlaubt)
        return {"elements": antworten[lokal_erlaubt] if len(gefragt) == 1 else []}

    monkeypatch.setattr(overpass, "_post_overpass", abrufen)
    return gefragt, antworten


def _rastanlage(i: int) -> dict:
    return {"type": "way", "id": i, "center": {"lat": 48.0, "lon": 11.0},
            "tags": {"highway": "services", "name": f"Rastanlage {i}"}}


async def test_land_ganz_in_der_region_fragt_die_eigene(abrufe):
    gefragt, antworten = abrufe
    antworten[True] = [_rastanlage(1)]
    kandidaten = await osm_lauf.holen("DE")
    assert len(kandidaten) == 1
    assert gefragt == [True] * len(osm.kacheln("DE"))


async def test_land_teils_ausserhalb_fragt_nur_oeffentlich(abrufe, region):
    gefragt, antworten = abrufe
    region["pfade"] = ["europe/germany/bayern"]
    antworten[False] = [_rastanlage(1)]
    await osm_lauf.holen("DE")
    assert gefragt == [False] * len(osm.kacheln("DE"))


async def test_eigene_ohne_treffer_fragt_oeffentlich_nach(abrufe):
    gefragt, antworten = abrufe
    n = len(osm.kacheln("DE"))
    await osm_lauf.holen("DE")
    assert gefragt == [True] * n + [False] * n


async def test_ohne_oeffentlichen_server_meldet_den_ausweg(region):
    # Nur die eigene Instanz eingetragen, Land nicht ganz in der Region: die Meldung
    # nennt, was fehlt, statt nur die Kartenregion.
    region["pfade"] = ["europe/germany/bayern"]
    with pytest.raises(osm_lauf.ImportFehler) as fehler:
        await osm_lauf.holen("DE")
    assert "--overpass-fallback" in str(fehler.value)
    assert "Abschnitt 1 von" in str(fehler.value)
