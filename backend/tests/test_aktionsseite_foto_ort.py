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


def test_halt_in_der_vorbeifahrt_zaehlt_mit_seiner_ganzen_dauer():
    # Halt von 10 bis 17 Uhr, der erste Fix liegt zufällig am nächsten; um
    # 19 Uhr noch einmal vorbei. Das Foto von 16:50 ist vom Halt.
    zehn = T0 + timedelta(hours=2)
    x = (48.5, 12.0)
    halt = [
        a.Punkt(zehn + timedelta(minutes=m), x[0] + (0.0005 if m else 0.0), x[1])
        for m in range(0, 7 * 60 + 1, 5)
    ]
    weg = [a.Punkt(zehn + timedelta(hours=8), 48.5, 12.1)]
    nochmal = [a.Punkt(zehn + timedelta(hours=9), *x)]
    f = halt + weg + nochmal
    aufnahme = zehn + timedelta(hours=6, minutes=50)
    assert _bestimmen(f, gps=x, alter_s=_alter(f, aufnahme)) == (aufnahme, "gps")


def test_doppelt_befahren_aufnahmezeit_waehlt_die_spaetere_fahrt():
    f = _hin_und_zurueck()
    rueckfahrt = f[89]
    assert _bestimmen(f, gps=_ort(rueckfahrt), alter_s=_alter(f, f[92].t)) == (rueckfahrt.t, "gps")


def test_in_fahrt_gewinnt_gps_ueber_eine_ungenaue_uhr():
    f = _fahrt()
    assert _bestimmen(f, gps=_ort(f[30]), alter_s=_alter(f, f[35].t)) == (f[30].t, "gps")


@pytest.mark.parametrize(("ueber_s", "quelle"), [(0, "aufnahme"), (1, "eingang")])
def test_grenze_verlauf_nah_genug(ueber_s, quelle):
    f = _fahrt()
    jetzt = f[-1].t + timedelta(minutes=40)
    aufnahme = f[-1].t + a.BEITRAG_NAEHE + timedelta(seconds=ueber_s)
    t, woher = _bestimmen(f, jetzt=jetzt, alter_s=(jetzt - aufnahme).total_seconds())
    assert (t, woher) == (aufnahme if quelle == "aufnahme" else jetzt, quelle)


@pytest.mark.parametrize(
    ("alter_s", "fehler"),
    [
        (timedelta(days=14).total_seconds(), None),
        (timedelta(days=14).total_seconds() + 1, ZU_ALT),
        (-120, None),
        (-121, ZUKUNFT),
    ],
)
def test_grenzen_des_alters(alter_s, fehler):
    f = _fahrt()
    if fehler is None:
        _bestimmen(f, alter_s=alter_s)
        return
    with pytest.raises(o.FotoZeitFehler) as geworfen:
        _bestimmen(f, alter_s=alter_s)
    assert str(geworfen.value) == fehler


def test_weg_ohne_die_punkte_im_stand():
    """Acht Stunden am Rastplatz sind auf der Karte ein Punkt."""
    halt = [a.Punkt(T0 - timedelta(minutes=m), 48.0, 12.0) for m in range(480, 0, -5)]
    weg, hier = o.weg_und_stelle([*halt, a.Punkt(T0, 48.0, 12.1)], T0, 3600)
    assert weg == [(48.0, 12.0), (48.0, 12.1)]
    assert hier == (48.0, 12.0)


def test_stelle_ist_die_an_die_das_foto_ohne_gps_kommt():
    punkte = [a.Punkt(T0 - timedelta(minutes=m), 48.0, 12.0 + (60 - m) / 100) for m in range(60, -1, -2)]
    for alter in (0, 90, 1000, 3000):
        t, quelle = o.ort_bestimmen(punkte, T0, alter_s=alter, gps=None, aktiv_seit=None)
        assert quelle == "aufnahme"
        assert o.weg_und_stelle(punkte, T0, alter)[1] == a.stelle_zur_zeit(punkte, t)


@pytest.mark.parametrize("alter", [-3600, 15 * 86400])
def test_unmoegliches_alter_hat_keine_stelle(alter):
    assert o.weg_und_stelle([a.Punkt(T0, 48.0, 12.0)], T0, alter) == ([(48.0, 12.0)], None)


def test_anderer_weg_nur_abseits_des_eigenen():
    eigener = _fahrt()
    parallel = [a.Punkt(p.t, p.lat + 0.01, p.lon) for p in eigener]  # rund 1,1 km daneben
    dort = _ort(parallel[30])
    # Das GPS des Fotos kann danebenliegen; eine Wahl von Hand meint die gezeichnete Linie.
    assert o.anderer_weg(eigener, [parallel], dort, von_hand=False) is None
    assert o.anderer_weg(eigener, [[], parallel], dort, von_hand=True) == 1
    assert o.anderer_weg(eigener, [parallel], _ort(eigener[30]), von_hand=True) is None
    assert o.anderer_weg([], [parallel], dort, von_hand=False) == 0
    assert o.anderer_weg(eigener, [parallel], (50.0, 12.0), von_hand=True) is None
    assert o.anderer_weg(eigener, [], (50.0, 12.0), von_hand=True) is None
