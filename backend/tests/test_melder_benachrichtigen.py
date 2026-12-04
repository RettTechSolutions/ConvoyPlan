"""Der Melder erfährt per Mail, was aus seiner Meldung wird.

Regeln ohne Datenbank und SMTP zuerst (``services/melder_benachrichtigung.py``),
danach durch die App mit echter Datenbank und gestelltem Versand.
Design: docs/superpowers/specs/2026-12-04-melder-benachrichtigen-design.md
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.config import settings
from app.models.feedback import FeedbackReport
from app.services import melder_benachrichtigung as mb

JETZT = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)


@pytest.fixture
def hosting(monkeypatch):
    monkeypatch.setattr(settings, "instance_mode", "hosting")


@pytest.fixture
def selfhost(monkeypatch):
    monkeypatch.setattr(settings, "instance_mode", "selfhost")


def _bericht(**felder) -> FeedbackReport:
    werte = dict(
        id=uuid.uuid4(),
        kind="bug",
        title="Route rechnet nicht neu",
        description="Nach dem Speichern bleibt die alte Route stehen.",
        status="neu",
        reporter_email="melder@feuerwehr-beispiel.de",
        benachrichtigen=True,
    )
    werte.update(felder)
    return FeedbackReport(**werte)


# ── Regeln ───────────────────────────────────────────────────────────────────


def test_relevanter_stand_gesichtet_ohne_antwort_ist_none():
    assert mb.relevanter_stand("gesichtet", None) is None
    assert mb.relevanter_stand("neu", "  ") is None


def test_relevanter_stand_erledigt():
    assert mb.relevanter_stand("erledigt", None) == "erledigt:-"


def test_antwort_allein_reicht():
    stand = mb.relevanter_stand("gesichtet", "Danke!")
    assert stand is not None and stand.startswith("-:")
    assert stand != mb.relevanter_stand("gesichtet", "Danke, erledigt!")


def test_alle_relevanten_status():
    assert mb.MELDEN_BEI == ("geplant", "in_arbeit", "erledigt", "abgelehnt", "duplikat")


def test_vormerken_setzt_wartezeit(hosting):
    b = _bericht(status="geplant", benachrichtigung_fehler="gesperrt")
    mb.vormerken(b, JETZT)
    assert b.benachrichtigung_faellig_at == JETZT + timedelta(minutes=5)
    assert b.benachrichtigung_fehler is None
    assert mb.zustand(b) == "vorgemerkt"


def test_vormerken_gleicher_stand_nicht(hosting):
    b = _bericht(status="geplant", benachrichtigt_stand=mb.relevanter_stand("geplant", None))
    mb.vormerken(b, JETZT)
    assert b.benachrichtigung_faellig_at is None


def test_vormerken_zurueck_auf_neu_hebt_auf(hosting):
    b = _bericht(status="geplant")
    mb.vormerken(b, JETZT)
    b.status = "neu"
    mb.vormerken(b, JETZT)
    assert b.benachrichtigung_faellig_at is None


def test_abbestellt_und_ohne_adresse(hosting):
    a = _bericht(status="erledigt", benachrichtigen=False)
    mb.vormerken(a, JETZT)
    assert a.benachrichtigung_faellig_at is None
    assert mb.zustand(a) == "abbestellt"

    o = _bericht(status="erledigt", reporter_email=None)
    mb.vormerken(o, JETZT)
    assert o.benachrichtigung_faellig_at is None
    assert mb.zustand(o) == "keine_adresse"


def test_selfhost_merkt_nichts_vor(selfhost):
    b = _bericht(status="erledigt")
    mb.vormerken(b, JETZT)
    assert b.benachrichtigung_faellig_at is None
    assert mb.zustand(b) == "aus"


def test_zustand_gesendet_und_fehler(hosting):
    assert mb.zustand(_bericht(benachrichtigt_at=JETZT)) == "gesendet"
    assert mb.zustand(_bericht(benachrichtigt_at=JETZT, benachrichtigung_fehler="unzustellbar")) == "unzustellbar"
    assert mb.zustand(_bericht()) == "keine"
