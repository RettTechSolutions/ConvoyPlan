"""Meldezeit: aus ``alter_ms`` den Zeitpunkt der Abgabe rechnen und Überholtes erkennen."""
from datetime import datetime, timedelta, timezone

import pytest

from app.services.meldezeit import abgegeben, ueberholt

JETZT = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)


def test_ohne_feld_ist_jetzt():
    assert abgegeben({}, JETZT) == JETZT


def test_alter_wird_abgezogen():
    assert abgegeben({"alter_ms": 41_200}, JETZT) == JETZT - timedelta(milliseconds=41_200)


@pytest.mark.parametrize("grenze", [0, 86_400_000])
def test_die_grenzen_gelten(grenze):
    assert abgegeben({"alter_ms": grenze}, JETZT) == JETZT - timedelta(milliseconds=grenze)


@pytest.mark.parametrize("roh", [-1, 86_400_001, "5", 1.5, True, False, None])
def test_ungueltig(roh):
    assert abgegeben({"alter_ms": roh}, JETZT) is None


def test_ueberholt_nur_wenn_aelter_als_der_stand():
    assert ueberholt(JETZT - timedelta(seconds=1), JETZT) is True
    assert ueberholt(JETZT, JETZT) is False
    assert ueberholt(JETZT, None) is False
