"""Linksabbieger im Routing: das Detail wird angefragt, gemiedene Kreuzungen werden verteuert.

Gemieden wird über eine Fläche im Custom Model (Kreis von ``RADIUS_M`` um den
gespeicherten Punkt), darin ``priority`` × ``FAKTOR`` für alles außer
Hauptstraßen. Die Flächen stehen neben denen des Kartengebiets, keine überschreibt
die andere, und kein Faktor liegt über 1 (Landmarks).
"""

import copy
import json
import math
from pathlib import Path
from types import SimpleNamespace

from app.services import linksabbieger as la
from app.services import routing as routing_svc

PUNKTE = [{"lat": 47.94, "lon": 10.83}, {"lat": 47.97, "lon": 10.86}]
ROEMERKESSEL = {"lat": 47.95690, "lon": 10.86201, "name": "B 17"}
_PROBEN = json.loads((Path(__file__).parent / "proben" / "graphhopper_linksabbieger.json").read_text())


def _payload(**kw):
    return routing_svc._payload(PUNKTE, None, "standard", True, **kw)


def test_road_class_link_wird_angefragt():
    assert "road_class_link" in _payload()["details"]


def test_ohne_gemiedene_punkte_keine_flaechen():
    assert "areas" not in _payload().get("custom_model", {})
    assert "areas" not in _payload(meiden=[]).get("custom_model", {})


def test_gemiedener_punkt_wird_kreis_mit_regel():
    p = _payload(meiden=[ROEMERKESSEL])
    f = p["custom_model"]["areas"]["features"]
    assert [x["id"] for x in f] == ["kreuzung_0"]
    ring = f[0]["geometry"]["coordinates"][0]
    assert ring[0] == ring[-1]
    for lon, lat in ring:
        r = la.abstand_m(ROEMERKESSEL["lat"], ROEMERKESSEL["lon"], lat, lon)
        assert math.isclose(r, la.RADIUS_M, rel_tol=0.05), r
    assert {"if": "in_kreuzung_0 && road_class != PRIMARY && road_class != TRUNK && road_class != MOTORWAY",
            "multiply_by": "0.01"} in p["custom_model"]["priority"]


def test_mehrere_punkte_je_eine_flaeche():
    zweiter = {"lat": 47.90, "lon": 10.90, "name": ""}
    p = _payload(meiden=[ROEMERKESSEL, zweiter])
    assert [x["id"] for x in p["custom_model"]["areas"]["features"]] == ["kreuzung_0", "kreuzung_1"]
    assert sum("in_kreuzung_" in r["if"] for r in p["custom_model"]["priority"]) == 2


def test_jede_prioritaet_bleibt_hoechstens_eins():
    p = routing_svc._payload(PUNKTE, {"max_height_m": 3.5, "max_weight_t": 12.0}, "standard", True,
                             gebiet=[_quadrat()], meiden=[ROEMERKESSEL])
    for r in p["custom_model"]["priority"]:
        assert float(r["multiply_by"]) <= 1, r


def _quadrat():
    return {"type": "Polygon", "coordinates": [[[10.0, 47.0], [11.5, 47.0], [11.5, 48.5], [10.0, 48.5], [10.0, 47.0]]]}


def test_kartengebiet_und_kreuzungen_zugleich():
    p = _payload(gebiet=[_quadrat()], meiden=[ROEMERKESSEL])
    ids = [x["id"] for x in p["custom_model"]["areas"]["features"]]
    assert ids == ["kartengebiet", "kreuzung_0"]
    regeln = p["custom_model"]["priority"]
    gebiet = [r for r in regeln if "!in_" in r["if"]]
    assert len(gebiet) == 1 and "kreuzung" not in gebiet[0]["if"]
    assert regeln[0] is gebiet[0]
    kreuzung = next(i for i, r in enumerate(regeln) if "in_kreuzung_0" in r["if"])
    standard = next(i for i, r in enumerate(regeln) if r["if"] == "road_class == TERTIARY")
    assert kreuzung < standard



def test_ausnahme_und_kreuzungen_zugleich():
    """Die Zufahrt-Ausnahme (services/zufahrt.py) schreibt ebenfalls Flächen; keine
    überschreibt die andere, und die Ausnahmeregeln nennen die Kreuzung nicht."""
    p = routing_svc._payload(
        PUNKTE, {"max_weight_t": 12.0}, "standard", True, meiden=[ROEMERKESSEL], ausnahmen=[_quadrat()]
    )
    ids = [x["id"] for x in p["custom_model"]["areas"]["features"]]
    assert ids == ["ausnahme_0", "kreuzung_0"]
    regeln = p["custom_model"]["priority"]
    assert any("!in_ausnahme_0" in r["if"] for r in regeln)
    assert not any("ausnahme" in r["if"] and "kreuzung" in r["if"] for r in regeln)
    assert sum("in_kreuzung_0" in r["if"] for r in regeln) == 1

# ── calculate_route mit gestelltem GraphHopper ───────────────────────────────


class _Antwort:
    def __init__(self, body, status_code=200):
        self._body = body
        self.status_code = status_code
        self.is_success = status_code < 400
        self.text = str(body)

    def json(self):
        return self._body


def _graphhopper(probe: str, gesendet: list):
    p = copy.deepcopy(_PROBEN[probe])
    body = {"paths": [{
        "distance": 5011.0, "time": 274_000, "points": p["points"],
        "details": p["details"], "instructions": p["instructions"],
    }]}

    class _Client:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, json):
            gesendet.append(json)
            return _Antwort(body)

    return SimpleNamespace(AsyncClient=_Client)


async def test_liste_aus_der_antwort(monkeypatch):
    gesendet: list = []
    monkeypatch.setattr(routing_svc, "httpx", _graphhopper("roemerkessel_links", gesendet))
    daten = await routing_svc.calculate_route(PUNKTE, None, "standard")
    assert [e["strasse"] for e in daten["linksabbieger"]] == ["B 17"]
    assert daten["linksabbieger"][0]["stufe"] == "offen"
    assert "areas" not in gesendet[0].get("custom_model", {})
    # Die gespeicherten Anweisungen bleiben schmal (kein interval).
    assert all("interval" not in i for i in daten["instructions"])


async def test_rampe_ergibt_leere_liste(monkeypatch):
    monkeypatch.setattr(routing_svc, "httpx", _graphhopper("kreuz_ll6_rampe", []))
    daten = await routing_svc.calculate_route(PUNKTE, None, "standard")
    assert daten["linksabbieger"] == []


async def test_gemiedener_punkt_reist_mit_und_wird_bewertet(monkeypatch):
    gesendet: list = []
    monkeypatch.setattr(routing_svc, "httpx", _graphhopper("roemerkessel_links", gesendet))
    nah = {"lat": ROEMERKESSEL["lat"] + 25 / 110_540, "lon": ROEMERKESSEL["lon"], "name": "B 17"}
    daten = await routing_svc.calculate_route(PUNKTE, None, "standard", meiden=[nah])
    assert [x["id"] for x in gesendet[0]["custom_model"]["areas"]["features"]] == ["kreuzung_0"]
    assert daten["linksabbieger"][0]["stufe"] == "nicht_umfahrbar"


async def test_gemiedener_punkt_reist_auch_im_zweiten_durchlauf_mit(monkeypatch):
    """Ein Graph ohne max_weight lehnt die erste Anfrage ab; die Wiederholung ohne
    Gewicht muss die Kreuzung trotzdem meiden."""
    p = copy.deepcopy(_PROBEN["roemerkessel_links"])
    antworten = [
        _Antwort({"message": "Cannot find encoded value max_weight"}, 400),
        _Antwort({"paths": [{"distance": 5011.0, "time": 274_000, "points": p["points"],
                             "details": p["details"], "instructions": p["instructions"]}]}),
    ]
    gesendet: list = []

    class _Client:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, json):
            gesendet.append(json)
            return antworten.pop(0)

    monkeypatch.setattr(routing_svc, "httpx", SimpleNamespace(AsyncClient=_Client))
    await routing_svc.calculate_route(PUNKTE, {"max_weight_t": 12.0}, "standard", meiden=[ROEMERKESSEL])
    assert len(gesendet) == 2
    for anfrage in gesendet:
        assert [x["id"] for x in anfrage["custom_model"]["areas"]["features"]] == ["kreuzung_0"]
