"""Aktionsseite: eine Ankunft bleibt eine, auch wenn der Konvoi weiterfährt.

Gemeldet am 29.12.2026: Eine Gruppe war in Pogradec, fuhr weiter und zurück. Die Seite
zeigte „Macht Pause“, 100 km daneben, und „noch 143 km“ nach Pogradec.
"""
from datetime import datetime, timedelta, timezone

import pytest

from app.services import aktionsseite as a

T0 = datetime(2026, 12, 29, 6, 0, tzinfo=timezone.utc)
START, ZIEL = (48.0, 10.0), (48.0, 12.0)
ROUTE = a.strecke([(10.0, 48.0), (12.0, 48.0)])


class Fahrt:
    """Verlauf aus Etappen, ein Punkt je Minute, Halte alle fünf."""

    def __init__(self, ort):
        self.t, self.ort, self.punkte = T0, ort, [a.Punkt(T0, *ort)]

    def nach(self, ort, km_je_min=1.2):
        n = max(round(a.abstand_m(*self.ort, *ort) / 1000 / km_je_min), 1)
        for i in range(1, n + 1):
            self.t += timedelta(minutes=1)
            self.punkte.append(a.Punkt(self.t, *(v + (z - v) * i / n for v, z in zip(self.ort, ort))))
        self.ort = ort
        return self

    def steht(self, minuten):
        for _ in range(minuten // 5):
            self.t += timedelta(minutes=5)
            self.punkte.append(a.Punkt(self.t, *self.ort))
        return self

    def stand(self, stich=None, jetzt=None, ziel=ZIEL, **kw):
        k, stich = [a.Kandidat(True, 0, self.punkte)], stich or self.t
        wie = dict(jetzt=jetzt or max(stich, self.t), route=kw.pop("route", ROUTE), schluessel=b"x")
        self.lg = a.lage(k, stich, ziel, **wie, **kw)
        return a.konvoi(k, stich, ziel, lg=self.lg, **wie)


def _kurz(s):
    return s["status"], s["returning"]


def test_auf_dem_rueckweg():
    f = Fahrt(START).nach(ZIEL)
    assert f.stand()["returning"] is False
    f.steht(60)
    assert _kurz(f.stand()) == ("angekommen", False)
    f.nach((48.0, 11.2))
    s = f.stand()
    assert _kurz(s) == ("unterwegs", True)
    # Er fährt sichtbar: genau, und die Linie reicht bis zu ihm.
    assert s["position"]["coarse"] is False and s["trail"][-1] == [11.2, 48.0]
    # Auch die Rast unterwegs ist keine zum Ziel mehr.
    f.steht(60)
    assert _kurz(f.stand()) == ("pause", True)


def test_vor_der_ankunft_nicht():
    f = Fahrt(START).nach((48.0, 11.0))
    assert _kurz(f.stand()) == ("unterwegs", False)
    assert _kurz(f.steht(60).stand()) == ("pause", False)


def test_nur_durchgefahren_ist_nicht_angekommen():
    f = Fahrt(START).nach(ZIEL).nach((48.6, 12.0))
    assert _kurz(f.stand()) == ("unterwegs", False)


def test_mehrere_kurze_stopps_am_ziel_zaehlen():
    f = Fahrt(START).nach(ZIEL)
    for ort in ((48.01, 12.0), (48.0, 12.01), (47.99, 12.0)):
        f.steht(10).nach(ort)
    assert not any(a.abstand_m(h.lat, h.lon, *ZIEL) < 3000 for h in a.halte(f.punkte, f.t))
    assert _kurz(f.nach((48.0, 11.0)).stand()) == ("unterwegs", True)


def test_ein_ausreisser_unterbricht_den_aufenthalt_nicht():
    f = Fahrt(START).nach(ZIEL).steht(15)
    f.punkte.append(a.Punkt(f.t + timedelta(minutes=2), 48.2, 12.2))
    f.steht(15).nach((48.0, 11.0))
    assert _kurz(f.stand()) == ("unterwegs", True)


def test_im_schutzbereich_des_ziels_bleibt_er_angekommen():
    """Kurz nach der Abfahrt stand er als „Pause“ auf einem Parkplatz weitab."""
    f = Fahrt(START).nach(ZIEL).steht(60)
    am_ziel, abfahrt = f.stand(), f.t
    f.nach((48.0, 11.0))
    s = f.stand(abfahrt + timedelta(minutes=6))
    assert a.abstand_m(f.lg.punkte[-1].lat, f.lg.punkte[-1].lon, *ZIEL) > a.ANKUNFT_RADIUS_M
    assert _kurz(s) == ("angekommen", False)
    for feld in ("trail", "gap", "driven_km"):
        assert s[feld] == am_ziel[feld], feld
    assert (s["position"]["lat"], s["position"]["lon"]) == (am_ziel["position"]["lat"], am_ziel["position"]["lon"])


def test_auf_der_anfahrt_noch_nicht_angekommen():
    f = Fahrt(START).nach(ZIEL)
    da = f.t
    f.steht(60)
    assert _kurz(f.stand(da - timedelta(minutes=6))) == ("pause", False)


def test_fotos_nach_der_abfahrt():
    """Die Übergabe bleibt zu sehen, ein Foto von danach wartet."""
    f = Fahrt(START).nach(ZIEL).steht(60)
    abfahrt = f.t
    f.nach((48.0, 11.9)).steht(60)
    stich = f.t
    f.stand(stich)
    wie = dict(jetzt=f.t, route=ROUTE, schluessel=b"x", lg=f.lg)
    assert f.lg.angekommen and f.lg.verlassen is not None
    assert a.beitrag_sichtbar([], abfahrt - timedelta(minutes=30), stich, ZIEL, **wie)
    assert not a.beitrag_sichtbar([], stich - timedelta(minutes=30), stich, ZIEL, **wie)


def test_neues_ziel_zaehlt_neu():
    f = Fahrt(START).nach(ZIEL).steht(60).nach((48.0, 11.0))
    assert _kurz(f.stand(ziel=(48.0, 10.5))) == ("unterwegs", False)


def test_rundfahrt_erst_nach_der_runde():
    route = a.strecke([(10.0, 48.0), (12.0, 48.0), (10.0, 48.0)])
    f = Fahrt(START).steht(60).nach((48.0, 10.8))
    assert _kurz(f.stand(ziel=START, route=route)) == ("unterwegs", False)
    f.nach(ZIEL).nach(START).steht(60)
    assert _kurz(f.stand(ziel=START, route=route)) == ("angekommen", False)
    assert _kurz(f.nach((48.0, 10.8)).stand(ziel=START, route=route)) == ("unterwegs", True)


@pytest.mark.parametrize(("weiter", "erwartet"), [
    ((47.95, 12.06), ("angekommen", False)),  # noch im Schutzbereich des Ziels
    ((48.0, 11.0), ("pause", True)),
])
def test_erst_nach_der_ankunft_geteilt(weiter, erwartet):
    """Der gemeldete Fall: Der Halt begann vor dem Teilen, und der Stamm fährt woandershin."""
    stamm = a.strecke([(10.0, 48.0), (10.5, 48.0), (10.5, 49.5)])
    f = Fahrt(START).nach(ZIEL).steht(120)
    geteilt = f.t - timedelta(minutes=5)
    f.nach(weiter).steht(60)
    herkunft = a.Herkunft(
        [a.Zweig(None, stamm, (49.5, 10.5)), a.Zweig(geteilt, ROUTE, ZIEL, None, ZIEL, True)], ZIEL, [])
    s = f.stand(stern=ZIEL, herkunft=herkunft)
    assert _kurz(s) == erwartet
    if s["status"] == "angekommen":
        assert (s["position"]["lat"], s["position"]["lon"]) == ZIEL
