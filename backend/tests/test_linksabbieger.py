"""Linksabbiegen über Gegenverkehr: erkannt aus GraphHoppers Anweisungen.

Gemeldet bei einer Sammeltour in Fuchstal: die Route bog bei Römerkessel von der
St 2055 links über die Gegenfahrbahn auf die B 17. Über Bahnhofstraße und LL 6
hätte der Verband am Kreuz über eine Rampe einfädeln können. Die Proben sind
echte Antworten von GraphHopper 10.2 (OSM-Ausschnitt um Fuchstal):

- ``roemerkessel_links``: an Index 73 links von ``secondary`` auf ``primary``,
  keine Rampe — das wird gemeldet;
- ``kreuz_ll6_rampe``: an Index 42 links auf ``trunk``, aber ``road_class_link``
  ist wahr — eine Rampe, das wird nicht gemeldet.
"""

import copy
import json
import math
from pathlib import Path

import pytest

from app.services import linksabbieger as la

_PROBEN = json.loads((Path(__file__).parent / "proben" / "graphhopper_linksabbieger.json").read_text())


def _probe(name: str) -> dict:
    return copy.deepcopy(_PROBEN[name])


def _finden(name: str = "roemerkessel_links", gemieden=(), probe: dict | None = None) -> list[dict]:
    p = probe or _probe(name)
    return la.finden(
        p["instructions"],
        p["details"]["road_class"],
        p["details"]["road_class_link"],
        p["points"]["coordinates"],
        list(gemieden),
    )


def _versetzt(lat: float, lon: float, nord_m: float) -> dict:
    return {"lat": lat + nord_m / 110_540, "lon": lon, "name": "B 17"}


def test_roemerkessel_wird_gemeldet():
    e = _finden()
    assert len(e) == 1
    assert e[0]["strasse"] == "B 17" and e[0]["von_strasse"] == "St 2055"
    assert e[0]["stufe"] == "offen"
    assert abs(e[0]["lat"] - 47.9569) < 0.001 and abs(e[0]["lon"] - 10.8620) < 0.001
    assert e[0]["m"] > 3000 and e[0]["km"] == round(e[0]["m"] / 1000, 1)


def test_links_auf_die_rampe_ist_keine_meldung():
    assert _finden("kreuz_ll6_rampe") == []


@pytest.mark.parametrize("sign", [-1, 0, 1, 2, 3, 6, -98])
def test_nur_links_und_scharf_links(sign):
    p = _probe("roemerkessel_links")
    p["instructions"][3]["sign"] = sign
    assert _finden(probe=p) == []


def test_scharf_links_zaehlt():
    p = _probe("roemerkessel_links")
    p["instructions"][3]["sign"] = -3
    assert len(_finden(probe=p)) == 1


@pytest.mark.parametrize("vorher", ["primary", "trunk", "motorway"])
def test_von_der_hauptstrasse_ist_kein_einbiegen(vorher):
    p = _probe("roemerkessel_links")
    p["details"]["road_class"] = [[0, 5, "service"], [5, 22, "tertiary"], [22, 73, vorher],
                                  [73, 80, "primary"], [80, 85, "trunk"]]
    assert _finden(probe=p) == []


def test_auf_eine_nebenstrasse_ist_kein_einbiegen():
    p = _probe("roemerkessel_links")
    p["details"]["road_class"] = [[0, 22, "tertiary"], [22, 73, "secondary"], [73, 85, "secondary"]]
    assert _finden(probe=p) == []


def test_von_einer_rampe_kommend_ist_keine_meldung():
    p = _probe("roemerkessel_links")
    p["details"]["road_class_link"] = [[0, 22, False], [22, 73, True], [73, 85, False]]
    assert _finden(probe=p) == []


def test_gemiedener_punkt_wird_nicht_umfahrbar():
    nah = _versetzt(47.95690, 10.86201, 25)
    e = _finden(gemieden=[nah])
    assert e[0]["stufe"] == "nicht_umfahrbar"


def test_gemiedener_punkt_weiter_weg_bleibt_offen():
    weit = _versetzt(47.95690, 10.86201, 200)
    assert _finden(gemieden=[weit])[0]["stufe"] == "offen"


@pytest.mark.parametrize("kaputt", [[[5]], [["a", "b", "c"]], [], None, [[73, 80, None]]])
def test_kaputte_details_werden_uebergangen(kaputt):
    p = _probe("roemerkessel_links")
    p["details"]["road_class"] = kaputt
    assert _finden(probe=p) == []


def test_anweisung_ohne_interval_wird_uebergangen():
    p = _probe("roemerkessel_links")
    del p["instructions"][3]["interval"]
    assert _finden(probe=p) == []


def test_text():
    assert la.text({"strasse": "B 17"}) == "Linksabbiegen über Gegenverkehr auf B 17"
    assert la.text({"strasse": ""}) == "Linksabbiegen über Gegenverkehr"
    assert la.text({}) == "Linksabbiegen über Gegenverkehr"


def test_zusammenlegen_ab_dreissig_metern():
    a = {"lat": 47.9569, "lon": 10.8620, "name": "B 17"}
    assert la.zusammenlegen([a, _versetzt(47.9569, 10.8620, 0)]) == [a]
    assert la.zusammenlegen([a, _versetzt(47.9569, 10.8620, 29)]) == [a]
    assert len(la.zusammenlegen([a, _versetzt(47.9569, 10.8620, 31)])) == 2


def test_abstand():
    assert math.isclose(la.abstand_m(47.9569, 10.8620, 47.9569 + 100 / 110_540, 10.8620), 100, rel_tol=0.01)


def test_konstanten_wie_in_der_spec():
    assert (la.RADIUS_M, la.FAKTOR, la.MAX_PUNKTE, la.ZUSAMMEN_M) == (60, "0.01", 50, 30)
