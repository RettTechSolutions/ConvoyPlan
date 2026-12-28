"""Koordinaten im Suchfeld: der Punkt selbst, nicht was ein Geocoder daraus macht.

Gemeldet mit „42.08748, 19.50783" (bei Shkodër): Die Eingabe ging als Text an den
Anbieter, dessen Treffer lagen irgendwo, und das Kartengebiet blendete sie aus —
„liegen nur außerhalb des Kartengebiets", obwohl Albanien freigeschaltet war.
"""
import pytest

from app.services import geocoding as geo


@pytest.mark.parametrize("eingabe", [
    "42.08748, 19.50783",
    "42.08748,19.50783",
    " 42.08748 19.50783 ",
    "42.08748; 19.50783",
    "(42.08748, 19.50783)",
    "42,08748, 19,50783",
    "42,08748 19,50783",
    "42.08748° N, 19.50783° E",
    "N 42.08748 E 19.50783",
    "42.08748 N 19.50783 O",
    "19.50783 E, 42.08748 N",
    "42°05'14.93\"N 19°30'28.19\"E",
    "42° 5′ 14,93″ N, 19° 30′ 28,19″ O",
    "42°05.2488'N 19°30.4698'E",
])
def test_schreibweisen(eingabe):
    lat, lon = geo.koordinate_lesen(eingabe)
    assert lat == pytest.approx(42.08748, abs=1e-5)
    assert lon == pytest.approx(19.50783, abs=1e-5)


def test_sued_und_west_sind_negativ():
    assert geo.koordinate_lesen("33.5 S, 70.25 W") == (-33.5, -70.25)
    assert geo.koordinate_lesen("-33.5, -70.25") == (-33.5, -70.25)


@pytest.mark.parametrize("eingabe", [
    "",
    "Shkodër",
    "10115 Berlin",
    "Hauptstraße 12.5 13.5",
    "12 14",               # Hausnummern, keine Koordinate
    "42.08748",
    "42.08748,",
    "95.5, 19.5",          # keine Breite
    "42.5, 190.5",         # keine Länge
    "42.5 N, 19.5 N",
    "42.5 N, 19.5",        # halb beschriftet: nicht raten
    "42°75'10\"N 19°30'28\"E",
    "42.08748, 19.50783, 12.5",
    "1.2.3.4",
])
def test_keine_koordinate(eingabe):
    assert geo.koordinate_lesen(eingabe) is None


async def test_koordinate_fragt_keinen_anbieter(monkeypatch):
    def verboten(*a, **k):
        raise AssertionError("eine Koordinate braucht keinen Geocoder")

    monkeypatch.setattr(geo.httpx, "AsyncClient", verboten)
    assert await geo.search("42.08748, 19.50783", "key") == {
        "provider": "koordinate",
        "results": [{"lat": 42.08748, "lon": 19.50783,
                     "primary": "42.08748, 19.50783", "secondary": "Koordinate"}],
    }
