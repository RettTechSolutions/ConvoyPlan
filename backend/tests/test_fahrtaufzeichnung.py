"""Fahrtaufzeichnung: Regeln ohne Datenbank (Annahme und Ausdünnung)."""
import math
from datetime import datetime, timedelta, timezone

from app.services import fahrtaufzeichnung as fa

JETZT = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)
T0 = datetime(2026, 12, 14, 10, 0, tzinfo=timezone.utc)
LAT, LON = 48.0, 11.0
M_PRO_GRAD_LAT = 111_195.0


def nord(m: float) -> float:
    return LAT + m / M_PRO_GRAD_LAT


def ost(m: float) -> float:
    return LON + m / (M_PRO_GRAD_LAT * math.cos(math.radians(LAT)))


# ── annehmen ───────────────────────────────────────────────────────────────

def test_annehmen_schalter_aus():
    assert not fa.annehmen("active", False, None, JETZT, JETZT)


def test_annehmen_planung_nein_laufend_ja():
    assert not fa.annehmen("planning", True, None, JETZT, JETZT)
    assert fa.annehmen("active", True, None, JETZT, JETZT)
    assert fa.annehmen("running", True, None, JETZT, JETZT)


def test_annehmen_nach_abschluss_nur_fixes_davor():
    ende = JETZT - timedelta(hours=2)
    assert fa.annehmen("completed", True, ende, ende - timedelta(minutes=1), JETZT)
    assert not fa.annehmen("completed", True, ende, ende + timedelta(minutes=1), JETZT)


def test_annehmen_nachlauf_24h():
    ende = JETZT - timedelta(hours=25)
    assert not fa.annehmen("completed", True, ende, ende - timedelta(minutes=1), JETZT)


def test_annehmen_abgeschlossen_ohne_zeitpunkt():
    assert not fa.annehmen("completed", True, None, JETZT, JETZT)


# ── noetig ─────────────────────────────────────────────────────────────────

def test_erster_punkt():
    assert fa.noetig(None, None, T0, LAT, LON)


def test_unter_mindestzeit():
    letzter = (T0, LAT, LON)
    assert not fa.noetig(None, letzter, T0 + timedelta(seconds=4), nord(500), LON)


def test_abstand_grenze():
    letzter = (T0, LAT, LON)
    t = T0 + timedelta(seconds=30)
    assert not fa.noetig(None, letzter, t, nord(49), LON)
    assert fa.noetig(None, letzter, t, nord(51), LON)


def test_kursaenderung_loest_aus():
    vorletzter = (T0 - timedelta(seconds=30), nord(-100), LON)
    letzter = (T0, LAT, LON)
    t = T0 + timedelta(seconds=10)
    # 20 m, ca. 30° Kursänderung: nach Norden, dann nach Nord-Ost
    lat = nord(20 * math.cos(math.radians(30)))
    lon = ost(20 * math.sin(math.radians(30)))
    assert fa.noetig(vorletzter, letzter, t, lat, lon)


def test_enge_kurve_unter_kurs_ab_m_nicht():
    vorletzter = (T0 - timedelta(seconds=30), nord(-100), LON)
    letzter = (T0, LAT, LON)
    t = T0 + timedelta(seconds=10)
    assert not fa.noetig(vorletzter, letzter, t, LAT, ost(10))  # 90°, aber nur 10 m


def test_ohne_vorletzten_keine_kursregel():
    letzter = (T0, LAT, LON)
    t = T0 + timedelta(seconds=10)
    assert not fa.noetig(None, letzter, t, nord(20), LON)


def test_stand_nach_300s():
    letzter = (T0, LAT, LON)
    assert not fa.noetig(None, letzter, T0 + timedelta(seconds=299), nord(5), LON)
    assert fa.noetig(None, letzter, T0 + timedelta(seconds=300), nord(5), LON)


def test_verspaetet_nie_ausgeduennt():
    letzter = (T0, LAT, LON)
    assert fa.noetig(None, letzter, T0 - timedelta(seconds=1), LAT, LON)
    assert fa.noetig(None, letzter, T0, LAT, LON)
