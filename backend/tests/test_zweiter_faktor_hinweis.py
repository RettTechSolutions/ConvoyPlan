"""Hinweis auf den zweiten Faktor nach dem Login.

Wer sich nur mit Passwort anmeldet, bekommt im Portal einen Dialog, über den
sich ein Passkey oder eine Authenticator-App einrichten lässt. Ob er fällig ist,
entscheidet ``services/zweiter_faktor.py``; ``/api/auth/me`` meldet es, und
``POST /api/auth/zweiter-faktor/spaeter`` stellt ihn für sieben Tage zurück.
Spec: ``docs/superpowers/specs/2026-12-09-zweiter-faktor-hinweis-design.md``.
"""
from datetime import UTC, datetime, timedelta

import pytest

from app.services import zweiter_faktor

JETZT = datetime(2026, 12, 9, 12, tzinfo=UTC)


# ── Die Regel, ohne Datenbank ─────────────────────────────────────────────────

@pytest.mark.parametrize(
    "mfa,passkeys,erwartet",
    [(False, 0, False), (True, 0, True), (False, 1, True), (True, 2, True)],
)
def test_vorhanden(mfa, passkeys, erwartet):
    assert zweiter_faktor.vorhanden(mfa, passkeys) is erwartet


def test_ohne_faktor_faellig():
    assert zweiter_faktor.hinweis_faellig(vorhanden=False, is_demo=False, hinweis_bis=None, jetzt=JETZT)


def test_demo_nie():
    assert not zweiter_faktor.hinweis_faellig(vorhanden=False, is_demo=True, hinweis_bis=None, jetzt=JETZT)


def test_zurueckgestellt_nicht_faellig():
    assert not zweiter_faktor.hinweis_faellig(
        vorhanden=False, is_demo=False, hinweis_bis=JETZT + timedelta(seconds=1), jetzt=JETZT
    )


def test_zurueckstellung_abgelaufen_wieder_faellig():
    assert zweiter_faktor.hinweis_faellig(vorhanden=False, is_demo=False, hinweis_bis=JETZT, jetzt=JETZT)


def test_vorhanden_schlaegt_alles():
    assert not zweiter_faktor.hinweis_faellig(vorhanden=True, is_demo=False, hinweis_bis=None, jetzt=JETZT)


def test_zurueckstellen_sind_sieben_tage():
    assert zweiter_faktor.zurueckgestellt_bis(JETZT) == JETZT + timedelta(days=7)
