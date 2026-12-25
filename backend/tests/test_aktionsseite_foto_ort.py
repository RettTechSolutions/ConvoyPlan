"""Foto-Link: GPS oder Alter eines Fotos ergeben einen Zeitpunkt an der Strecke.

Der Ort eines Beitrags kommt immer aus dem Verlauf. Die Angaben des Fotos
wählen nur, an welchem Zeitpunkt nachgesehen wird — und was nicht von
unterwegs sein kann, wird mit Begründung abgelehnt.

Spec: docs/superpowers/specs/2026-12-25-foto-link-design.md, „Ort und Zeit".
Ohne Datenbank und Uhr.
"""
from datetime import datetime, timedelta, timezone

import pytest

from app.services import aktionsseite as a
from app.services import aktionsseite_foto_ort as o

T0 = datetime(2026, 12, 27, 8, 0, tzinfo=timezone.utc)
VOR_DER_ABFAHRT = "Das Foto ist von vor der Abfahrt. Hier gehen nur Fotos von unterwegs."
ZU_ALT = "Das Foto ist zu alt für diese Karte."
ZUKUNFT = "Die Uhrzeit des Fotos liegt in der Zukunft. Bitte die Uhr am Telefon prüfen."


def _fahrt(minuten=60) -> list[a.Punkt]:
    """Ein Punkt je Minute nach Osten, ~0,74 km je Minute."""
    return [a.Punkt(T0 + timedelta(minutes=i), 48.5, 12.0 + i * 0.01) for i in range(minuten)]


def _hin_und_zurueck() -> list[a.Punkt]:
    """60 Minuten nach Osten, dann dieselbe Straße zurück."""
    hin = _fahrt()
    zurueck = [
        a.Punkt(T0 + timedelta(minutes=60 + i), p.lat, p.lon) for i, p in enumerate(reversed(hin))
    ]
    return hin + zurueck


def _ort(p: a.Punkt) -> tuple[float, float]:
    return p.lat, p.lon


def _bestimmen(punkte, *, jetzt=None, alter_s=None, gps=None, aktiv_seit=None):
    return o.ort_bestimmen(
        punkte, jetzt or punkte[-1].t, alter_s=alter_s, gps=gps, aktiv_seit=aktiv_seit
    )


def _alter(punkte, t) -> float:
    return (punkte[-1].t - t).total_seconds()


def test_gps_an_der_strecke_gewinnt():
    f = _fahrt()
    assert _bestimmen(f, gps=_ort(f[30]), alter_s=_alter(f, f[50].t)) == (f[30].t, "gps")


def test_gps_weit_weg_zaehlt_nicht():
    f = _fahrt()
    daneben = (f[30].lat + 0.045, f[30].lon)  # ~5 km nördlich
    assert _bestimmen(f, gps=daneben, alter_s=_alter(f, f[50].t)) == (f[50].t, "aufnahme")


def test_doppelt_befahren_entscheidet_die_aufnahmezeit():
    f = _hin_und_zurueck()
    hinfahrt = f[30]
    assert _bestimmen(f, gps=_ort(hinfahrt), alter_s=_alter(f, f[33].t)) == (hinfahrt.t, "gps")


def test_doppelt_befahren_ohne_zeit_letzte_vorbeifahrt():
    f = _hin_und_zurueck()
    rueckfahrt = f[89]  # derselbe Ort wie f[30]
    assert _ort(rueckfahrt) == _ort(f[30])
    assert _bestimmen(f, gps=_ort(f[30])) == (rueckfahrt.t, "gps")


def test_gps_nie_auf_einen_punkt_vor_der_abfahrt():
    f = _fahrt()
    # Ohne Aufnahmezeit wird nicht abgelehnt, der Punkt vom Hof zählt nur nicht.
    assert _bestimmen(f, gps=_ort(f[0]), aktiv_seit=f[20].t) == (f[-1].t, "eingang")
    assert _bestimmen(f, gps=_ort(f[19]), aktiv_seit=f[20].t) == (f[20].t, "gps")


def test_nur_aufnahmezeit():
    f = _fahrt()
    assert _bestimmen(f, alter_s=600) == (f[-1].t - timedelta(seconds=600), "aufnahme")


def test_verlauf_fehlt_zur_aufnahmezeit():
    # Etwa ein Tracker, der gebündelt nachliefert: kein Fehler, Rückfall.
    f = _fahrt()
    jetzt = f[-1].t + timedelta(minutes=40)
    assert _bestimmen(f, jetzt=jetzt, alter_s=20 * 60) == (jetzt, "eingang")


def test_ohne_alles():
    f = _fahrt()
    assert _bestimmen(f) == (f[-1].t, "eingang")
    assert _bestimmen([], jetzt=T0) == (T0, "eingang")
    assert _bestimmen([], jetzt=T0, alter_s=60, gps=(48.5, 12.0)) == (T0, "eingang")


def test_uhr_leicht_vor():
    f = _fahrt()
    assert _bestimmen(f, alter_s=-60) == _bestimmen(f, alter_s=0) == (f[-1].t, "aufnahme")
    with pytest.raises(o.FotoZeitFehler) as fehler:
        _bestimmen(f, alter_s=-600)
    assert str(fehler.value) == ZUKUNFT


def test_vor_der_abfahrt():
    f = _fahrt()
    for gps in (None, _ort(f[40])):
        with pytest.raises(o.FotoZeitFehler) as fehler:
            _bestimmen(f, alter_s=_alter(f, f[10].t), gps=gps, aktiv_seit=f[20].t)
        assert str(fehler.value) == VOR_DER_ABFAHRT


def test_aelter_als_der_verlauf():
    f = _fahrt()
    with pytest.raises(o.FotoZeitFehler) as fehler:
        _bestimmen(f, alter_s=timedelta(days=15).total_seconds(), gps=_ort(f[30]))
    assert str(fehler.value) == ZU_ALT


def test_unbrauchbares_alter_ist_keins():
    # ``float("nan")`` kommt durch die Formularprüfung und darf nicht abstürzen.
    f = _fahrt()
    assert _bestimmen(f, alter_s=float("nan")) == (f[-1].t, "eingang")
