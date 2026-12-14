"""Auswertung der Fahrt ohne Datenbank: Abweichungen, Halte, Lücken."""

from datetime import datetime, timedelta, timezone

from app.services.fahrt_auswertung import (
    Plan,
    Punkt,
    abweichungen,
    halte,
    luecken,
    plan_zur_zeit,
    strecke_m,
)

T0 = datetime(2026, 12, 14, 8, 0, tzinfo=timezone.utc)
LAT = 48.0
M_LON = 1 / (111_320 * 0.6691)  # Grad Länge je Meter bei 48° N
M_LAT = 1 / 111_320


def _plan(ab=T0, wegpunkte=None):
    # 20 km nach Osten
    coords = [(11.0 + i * 1000 * M_LON, LAT) for i in range(21)]
    return Plan(ab, coords, wegpunkte or [])


def _fahrt(versatz_m, von_km, bis_km, t_start=T0, schritt_s=30):
    """Punkte alle 200 m, ``versatz_m`` nördlich der Planlinie."""
    out = []
    n = int((bis_km - von_km) * 1000 / 200)
    for i in range(n + 1):
        out.append(
            Punkt(
                t_start + timedelta(seconds=i * schritt_s),
                LAT + versatz_m * M_LAT,
                11.0 + (von_km * 1000 + i * 200) * M_LON,
                None,
            )
        )
    return out


def test_abweichung_ueber_einen_kilometer():
    punkte = _fahrt(0, 0, 2) + _fahrt(400, 2.2, 3.6, T0 + timedelta(minutes=10)) + _fahrt(
        0, 3.8, 5, T0 + timedelta(minutes=20)
    )
    a = abweichungen(punkte, [_plan()])
    assert len(a) == 1
    assert 395 < a[0].max_abstand_m < 405
    assert abs(a[0].km_plan - 2.2) < 0.05
    assert a[0].beginn < a[0].ende


def test_zu_kurze_abweichung_zaehlt_nicht():
    punkte = _fahrt(0, 0, 2) + _fahrt(400, 2.2, 3.0, T0 + timedelta(minutes=10))
    assert abweichungen(punkte, [_plan()]) == []


def test_geringer_abstand_ist_keine_abweichung():
    assert abweichungen(_fahrt(250, 0, 5), [_plan()]) == []


def test_ohne_plan_keine_abweichung():
    assert abweichungen(_fahrt(400, 0, 5), []) == []


def test_luecke_beendet_abweichung():
    a = _fahrt(400, 0, 0.8)
    b = _fahrt(400, 0.8, 1.6, T0 + timedelta(hours=1))
    assert abweichungen(a + b, [_plan()]) == []


def test_zweite_fassung_massgeblich():
    neu = T0 + timedelta(hours=1)
    coords = [(11.0 + i * 1000 * M_LON, LAT + 400 * M_LAT) for i in range(21)]
    zweite = Plan(neu, coords)
    punkte = _fahrt(400, 0, 5, neu + timedelta(minutes=5))
    assert abweichungen(punkte, [_plan(), zweite]) == []
    assert len(abweichungen(punkte, [_plan()])) == 1


def test_plan_zur_zeit():
    a, b = _plan(T0), _plan(T0 + timedelta(hours=1))
    assert plan_zur_zeit([], T0) is None
    assert plan_zur_zeit([a, b], T0 - timedelta(hours=1)) is a
    assert plan_zur_zeit([a, b], T0 + timedelta(minutes=59)) is a
    assert plan_zur_zeit([a, b], T0 + timedelta(hours=2)) is b


def _stand(minuten, dx_m=100.0):
    return [
        Punkt(T0 + timedelta(minutes=m), LAT, 11.0 + (dx_m if m % 2 else 0) * M_LON)
        for m in range(minuten + 1)
    ]


def test_halt_mit_wegpunkt():
    wp = [{"name": "Tankstelle", "lat": LAT + 200 * M_LAT, "lon": 11.0}]
    h = halte(_stand(6), [_plan(wegpunkte=wp)])
    assert len(h) == 1
    assert h[0].dauer_s == 360
    assert h[0].wegpunkt == "Tankstelle"
    assert (h[0].lat, h[0].lon) == (LAT, 11.0)


def test_halt_ohne_naehe_hat_keinen_wegpunkt():
    wp = [{"name": "Fern", "lat": LAT + 800 * M_LAT, "lon": 11.0}]
    assert halte(_stand(6), [_plan(wegpunkte=wp)])[0].wegpunkt is None
    assert halte(_stand(6), [])[0].wegpunkt is None


def test_kurzer_stillstand_ist_kein_halt():
    assert halte(_stand(4), []) == []


def test_fahrt_ohne_halt():
    assert halte(_fahrt(0, 0, 5), []) == []


def test_luecke_und_strecke():
    a = _fahrt(0, 0, 1)
    b = _fahrt(0, 1.2, 2, T0 + timedelta(minutes=40))
    pts = a + b
    l_ = luecken(pts)
    assert len(l_) == 1
    assert l_[0].beginn == a[-1].t and l_[0].ende == b[0].t
    assert abs(strecke_m(pts) - (1000 + 800)) < 30
    assert luecken(a) == []


def test_grosse_planlinie_bleibt_schnell_und_gleich():
    import random
    import time

    from shapely.geometry import Point

    from app.services.fahrt_auswertung import _Linie
    from app.services.fuel import haversine_m

    rnd = random.Random(1)
    coords = [(8.0 + i * 0.0005, 48.0 + 0.05 * ((i // 50) % 2) + rnd.random() * 0.0004) for i in range(20_000)]
    linie = _Linie(Plan(T0, coords))
    punkte = [
        Punkt(T0 + timedelta(seconds=i), 48.0 + rnd.random() * 0.06, 8.0 + rnd.random() * 10, None)
        for i in range(3000)
    ]
    start = time.perf_counter()
    abst = [linie.abstand_m(p) for p in punkte]
    assert time.perf_counter() - start < 2.0
    for p, a in list(zip(punkte, abst))[:50]:
        fuss = linie.linie.interpolate(linie.linie.project(Point(p.lon, p.lat)))
        assert abs(a - haversine_m(p.lon, p.lat, fuss.x, fuss.y)) < 0.01
