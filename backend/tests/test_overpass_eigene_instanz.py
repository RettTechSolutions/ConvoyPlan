"""Eigene Overpass-Instanz: gefragt wird sie nur, wenn ihre Region passt.

Plan: docs/superpowers/plans/2026-10-09-eigene-overpass-instanz.md. Die
Zusage an den Planer: eine leere Liste heißt „nichts gefunden", nie „die
Instanz hatte eine andere Region geladen". Zuerst die Regel ohne Datei, dann
die Abfragen gegen gestellte Server, zuletzt die Antwort der Routen.
"""

import asyncio
import json

import httpx
import pytest

from app.services import overpass as overpass_svc
from app.services import overpass_lokal

LOKAL = "http://overpass/api/interpreter"
OEFFENTLICH = "https://a.example/i"
REGION = "dach-latest.osm.pbf"


def _status(**felder) -> dict:
    basis = {"version": 1, "zustand": "betrieb", "region": REGION, "stand": "2026-12-16T03:00:00Z"}
    basis.update(felder)
    return basis


# ── Die Regel ─────────────────────────────────────────────────────────


def test_ohne_status_ist_sie_aus():
    z = overpass_lokal.bewerten(None, REGION)
    assert (z.verfuegbar, z.grund) == (False, overpass_lokal.GRUND_AUS)


def test_passende_region_wird_gefragt():
    assert overpass_lokal.bewerten(_status(), REGION).verfuegbar


def test_passende_region_auch_waehrend_eines_imports():
    z = overpass_lokal.bewerten(_status(zustand="import", import_region="berlin-latest.osm.pbf"), REGION)
    assert z.verfuegbar


def test_nach_regionswechsel_baut_sie_und_wird_nicht_gefragt():
    status = _status(zustand="import", import_region="bayern-latest.osm.pbf")
    z = overpass_lokal.bewerten(status, "bayern-latest.osm.pbf")
    assert (z.verfuegbar, z.grund) == (False, overpass_lokal.GRUND_IMPORT)


def test_andere_region_ohne_import():
    z = overpass_lokal.bewerten(_status(), "bayern-latest.osm.pbf")
    assert (z.verfuegbar, z.grund) == (False, overpass_lokal.GRUND_REGION)


def test_erster_import_gescheitert():
    z = overpass_lokal.bewerten({"zustand": "fehler", "region": ""}, REGION)
    assert (z.verfuegbar, z.grund) == (False, overpass_lokal.GRUND_FEHLER)


def test_erster_import_laeuft():
    z = overpass_lokal.bewerten({"zustand": "import", "region": ""}, REGION)
    assert z.grund == overpass_lokal.GRUND_IMPORT


def test_jeder_grund_hat_eine_meldung():
    for grund in (
        overpass_lokal.GRUND_AUS,
        overpass_lokal.GRUND_IMPORT,
        overpass_lokal.GRUND_REGION,
        overpass_lokal.GRUND_FEHLER,
        overpass_lokal.GRUND_AUSSERHALB,
    ):
        assert overpass_lokal.MELDUNG[grund]


def test_eigene_wird_am_host_erkannt():
    assert overpass_lokal.ist_lokal(LOKAL)
    assert overpass_lokal.ist_lokal("http://overpass:80/api/interpreter")
    assert not overpass_lokal.ist_lokal("https://overpass-api.de/api/interpreter")
    assert not overpass_lokal.ist_lokal(OEFFENTLICH)


def test_kennung_wechselt_mit_region_und_stand():
    a = overpass_lokal.bewerten(_status(), REGION).kennung
    b = overpass_lokal.bewerten(_status(stand="2026-12-17T03:00:00Z"), REGION).kennung
    c = overpass_lokal.bewerten(_status(region="x.osm.pbf"), "x.osm.pbf").kennung
    assert len({a, b, c}) == 3


# ── Abfragen ──────────────────────────────────────────────────────────


@pytest.fixture
def instanz(monkeypatch, tmp_path):
    """Gestellte Server; die eigene Instanz liest ihren Zustand aus einer Datei."""
    datei = tmp_path / "status.json"
    region = {"soll": REGION}
    gefragt: list[str] = []
    laufend = {"jetzt": 0, "hoechstens": 0}
    verzoegerung = {"s": 0.0}

    def schreiben(status: dict | None) -> None:
        if status is None:
            datei.unlink(missing_ok=True)
        else:
            datei.write_text(json.dumps(status))

    class _Client:
        def __init__(self, *a, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, data=None, headers=None):
            gefragt.append(url)
            laufend["jetzt"] += 1
            laufend["hoechstens"] = max(laufend["hoechstens"], laufend["jetzt"])
            try:
                if verzoegerung["s"]:
                    await asyncio.sleep(verzoegerung["s"])
                return httpx.Response(
                    200, json={"elements": [{"type": "node", "id": len(gefragt)}]},
                    request=httpx.Request("POST", url),
                )
            finally:
                laufend["jetzt"] -= 1

    monkeypatch.setattr(overpass_svc.httpx, "AsyncClient", _Client)
    monkeypatch.setattr(overpass_svc, "OVERPASS_MIRRORS", [LOKAL, OEFFENTLICH])
    monkeypatch.setattr(overpass_svc, "_WARTEN_S", ())
    monkeypatch.setattr(overpass_lokal.settings, "overpass_status_path", str(datei))
    monkeypatch.setattr(overpass_lokal, "_region_soll", lambda: region["soll"])
    schreiben(_status())

    class _Stand:
        pass

    s = _Stand()
    s.schreiben = schreiben
    s.region = region
    s.gefragt = gefragt
    s.laufend = laufend
    s.verzoegerung = verzoegerung
    return s


async def test_passende_region_fragt_die_eigene(instanz):
    await overpass_svc._post_overpass("q")
    assert instanz.gefragt == [LOKAL]
    assert overpass_svc.last_check()["quelle"] == "eigene"


async def test_im_neuaufbau_geht_es_zum_oeffentlichen(instanz):
    instanz.region["soll"] = "bayern-latest.osm.pbf"
    instanz.schreiben(_status(zustand="import", import_region="bayern-latest.osm.pbf"))
    await overpass_svc._post_overpass("q")
    assert instanz.gefragt == [OEFFENTLICH]
    assert overpass_svc.last_check()["quelle"] == "a.example"


async def test_nur_die_eigene_und_sie_baut_kommt_mit_grund(instanz, monkeypatch):
    monkeypatch.setattr(overpass_svc, "OVERPASS_MIRRORS", [LOKAL])
    instanz.region["soll"] = "bayern-latest.osm.pbf"
    instanz.schreiben(_status(zustand="import", import_region="bayern-latest.osm.pbf"))
    with pytest.raises(overpass_svc.OverpassNichtBereit) as fehler:
        await overpass_svc._post_overpass("q", cache_s=60)
    assert fehler.value.grund == overpass_lokal.GRUND_IMPORT
    assert instanz.gefragt == []  # nie eine leere Liste aus der falschen Region
    assert overpass_svc.last_check()["status"] == "building"


async def test_nur_die_eigene_ohne_status(instanz, monkeypatch):
    monkeypatch.setattr(overpass_svc, "OVERPASS_MIRRORS", [LOKAL])
    instanz.schreiben(None)
    with pytest.raises(overpass_svc.OverpassNichtBereit) as fehler:
        await overpass_svc._post_overpass("q")
    assert fehler.value.grund == overpass_lokal.GRUND_AUS


async def test_ohne_lokal_erlaubt_nur_oeffentlich(instanz):
    await overpass_svc._post_overpass("q", lokal_erlaubt=False)
    assert instanz.gefragt == [OEFFENTLICH]


async def test_ohne_lokal_erlaubt_und_ohne_oeffentlichen(instanz, monkeypatch):
    monkeypatch.setattr(overpass_svc, "OVERPASS_MIRRORS", [LOKAL])
    with pytest.raises(overpass_svc.OverpassNichtBereit) as fehler:
        await overpass_svc._post_overpass("q", lokal_erlaubt=False)
    assert fehler.value.grund == overpass_lokal.GRUND_AUSSERHALB
    assert instanz.gefragt == []


async def test_neuer_stand_fragt_neu_statt_aus_dem_speicher(instanz):
    await overpass_svc._post_overpass("q", cache_s=3600)
    await overpass_svc._post_overpass("q", cache_s=3600)
    assert instanz.gefragt == [LOKAL]
    instanz.schreiben(_status(stand="2026-12-17T03:00:00Z"))
    await overpass_svc._post_overpass("q", cache_s=3600)
    assert instanz.gefragt == [LOKAL, LOKAL]


async def test_antwort_der_alten_region_kommt_nach_dem_wechsel_nicht_zurueck(instanz):
    await overpass_svc._post_overpass("q", cache_s=3600)
    # Wechsel: die neue Region ist fertig, eine gleichlautende Abfrage darf
    # nicht die Antwort von vorher bekommen.
    instanz.region["soll"] = "bayern-latest.osm.pbf"
    instanz.schreiben(_status(region="bayern-latest.osm.pbf"))
    await overpass_svc._post_overpass("q", cache_s=3600)
    assert instanz.gefragt == [LOKAL, LOKAL]


async def test_eigene_darf_mehr_als_zwei_zugleich(instanz, monkeypatch):
    monkeypatch.setattr(overpass_lokal.settings, "overpass_local_slots", 4)
    instanz.verzoegerung["s"] = 0.02
    await asyncio.gather(*(overpass_svc._post_overpass(f"q{i}") for i in range(8)))
    assert instanz.laufend["hoechstens"] == 4


async def test_oeffentlicher_bleibt_bei_zwei(instanz, monkeypatch):
    monkeypatch.setattr(overpass_svc, "OVERPASS_MIRRORS", [OEFFENTLICH])
    instanz.verzoegerung["s"] = 0.02
    await asyncio.gather(*(overpass_svc._post_overpass(f"q{i}") for i in range(6)))
    assert instanz.laufend["hoechstens"] == 2


async def test_probe_meldet_den_neuaufbau_als_pause(instanz, monkeypatch):
    monkeypatch.setattr(overpass_svc, "OVERPASS_MIRRORS", [LOKAL])
    monkeypatch.setattr(
        overpass_svc, "_last_check", {"status": "unknown", "latency_ms": None, "checked_at": None}
    )
    instanz.region["soll"] = "bayern-latest.osm.pbf"
    instanz.schreiben(_status(zustand="import", import_region="bayern-latest.osm.pbf"))
    stand = await overpass_svc.probe()
    assert stand["status"] == "building"
    assert stand["detail"] == overpass_lokal.MELDUNG[overpass_lokal.GRUND_IMPORT]
    assert instanz.gefragt == []


def test_zustand_liest_die_datei(tmp_path, monkeypatch):
    datei = tmp_path / "status.json"
    datei.write_text("kein json")
    monkeypatch.setattr(overpass_lokal.settings, "overpass_status_path", str(datei))
    monkeypatch.setattr(overpass_lokal, "_region_soll", lambda: REGION)
    assert overpass_lokal.zustand().grund == overpass_lokal.GRUND_AUS
    datei.write_text(json.dumps(_status()))
    assert overpass_lokal.zustand().verfuegbar


# ── Antwort an den Planer ──────────────────────────────────────────────


async def test_rastplatz_import_nennt_den_grund():
    from app.services import rastplatz_osm_lauf as osm_lauf

    text = osm_lauf.fehlertext(overpass_svc.OverpassNichtBereit(overpass_lokal.GRUND_AUSSERHALB))
    assert "öffentlichen Overpass-Server" in text
