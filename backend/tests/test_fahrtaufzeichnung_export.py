"""Fahrtaufzeichnung: GPX und PDF-Fahrtbericht (Task 7)."""
import shutil
import subprocess
from datetime import datetime, timedelta, timezone

import gpxpy
import pytest
from sqlalchemy import update

from app.config import settings
from app.database import AsyncSessionLocal
from app.models.convoy import Convoy
from app.models.fahrtaufzeichnung import FahrtPunkt
from app.services import fahrt_auswertung as ausw
from app.services.export import build_fahrt_gpx
from tests.aktionsseite_fixtures import aktion, client, h, reset_db_engine  # noqa: F401
from tests.test_fahrtaufzeichnung_api import _daten_anlegen, fahrt, rollen  # noqa: F401

T0 = datetime(2026, 12, 14, 8, 0, tzinfo=timezone.utc)
PLAN = ausw.Plan(T0, [(10.0, 50.0), (10.0, 50.1)], [{"name": "Rast", "lat": 50.05, "lon": 10.0}])


def _punkte(minuten, quelle=None):
    return [ausw.Punkt(T0 + timedelta(minutes=m), 50.0 + m * 0.001, 10.0, quelle) for m in minuten]


def _pdf_text(inhalt: bytes) -> str:
    if shutil.which("pdftotext") is None:
        pytest.skip("pdftotext fehlt")
    text = subprocess.run(
        ["pdftotext", "-", "-"], input=inhalt, capture_output=True, check=True
    ).stdout.decode()
    return " ".join(text.split())  # Zeilenumbrüche des Satzes ignorieren


# ── GPX ──────────────────────────────────────────────────────────────────────


def test_gpx_tracks_zeiten_und_luecke():
    xml = build_fahrt_gpx("Konvoi", [PLAN], [("LKW 1", _punkte([0, 1, 2, 30, 31])), ("MTW", _punkte([0, 1]))])
    gpx = gpxpy.parse(xml)
    namen = [t.name for t in gpx.tracks]
    assert namen == ["Geplant", "LKW 1", "MTW"]
    lkw = gpx.tracks[1]
    assert [len(s.points) for s in lkw.segments] == [3, 2]  # Lücke > 10 min = neues Segment
    assert all(p.time is not None for s in lkw.segments for p in s.points)
    assert [w.name for w in gpx.waypoints] == ["Rast"]


def test_gpx_mehrere_plaene_tragen_den_beginn():
    spaeter = ausw.Plan(T0 + timedelta(hours=1), [(10.0, 50.0), (10.1, 50.1)], [])
    gpx = gpxpy.parse(build_fahrt_gpx("K", [PLAN, spaeter], [("A", _punkte([0]))]))
    assert [t.name for t in gpx.tracks][:2] == ["Geplant (ab 08:00)", "Geplant (ab 09:00)"]


# ── Endpunkte ────────────────────────────────────────────────────────────────

FUNKLOCH = "gepufferte Positionen erscheinen zeitlich gestaucht"


async def test_gpx_endpunkt(client, fahrt):
    await _daten_anlegen(fahrt)
    r = await client.get(f"/api/convoys/{fahrt.convoy_id}/export/fahrt.gpx", headers=h(fahrt.planer))
    assert r.status_code == 200, r.text
    gpx = gpxpy.parse(r.text)
    assert [t.name for t in gpx.tracks] == ["Geplant", "LKW 1"]
    assert "attachment" in r.headers["content-disposition"]


async def test_pdf_ohne_kachelserver_nennt_inhalt(client, fahrt, monkeypatch):
    monkeypatch.setattr(settings, "roadbook_tile_url", "")
    await _daten_anlegen(fahrt)
    r = await client.get(f"/api/convoys/{fahrt.convoy_id}/export/fahrtbericht.pdf", headers=h(fahrt.planer))
    assert r.status_code == 200, r.text
    assert r.content.startswith(b"%PDF")
    text = _pdf_text(r.content)
    assert "LKW 1" in text and "Abweichungen" in text
    assert FUNKLOCH in text  # Telefonpunkte (quelle NULL)


async def test_pdf_nur_tracker_ohne_funkloch_hinweis(client, fahrt, monkeypatch):
    monkeypatch.setattr(settings, "roadbook_tile_url", "")
    await _daten_anlegen(fahrt)
    async with AsyncSessionLocal() as db:
        await db.execute(update(FahrtPunkt).where(FahrtPunkt.convoy_id == fahrt.convoy_id).values(quelle="tracker"))
        await db.commit()
    r = await client.get(f"/api/convoys/{fahrt.convoy_id}/export/fahrtbericht.pdf", headers=h(fahrt.admin))
    assert r.status_code == 200
    assert FUNKLOCH not in _pdf_text(r.content)


async def test_pdf_ohne_plan_sagt_es(client, fahrt, monkeypatch):
    monkeypatch.setattr(settings, "roadbook_tile_url", "")
    await _daten_anlegen(fahrt, mit_plan=False)
    r = await client.get(f"/api/convoys/{fahrt.convoy_id}/export/fahrtbericht.pdf", headers=h(fahrt.admin))
    assert r.status_code == 200
    assert "keine geplante Route zur Fahrt" in _pdf_text(r.content)


async def test_ohne_punkte_404(client, fahrt):
    async with AsyncSessionLocal() as db:
        await db.execute(update(Convoy).where(Convoy.id == fahrt.convoy_id).values(fahrt_aufzeichnen=True))
        await db.commit()
    for pfad in ("fahrt.gpx", "fahrtbericht.pdf"):
        r = await client.get(f"/api/convoys/{fahrt.convoy_id}/export/{pfad}", headers=h(fahrt.admin))
        assert r.status_code == 404
        assert r.json()["detail"] == "Noch keine Fahrt aufgezeichnet"


async def test_beobachter_403(client, fahrt):
    await _daten_anlegen(fahrt)
    for pfad in ("fahrt.gpx", "fahrtbericht.pdf"):
        r = await client.get(f"/api/convoys/{fahrt.convoy_id}/export/{pfad}", headers=h(fahrt.beobachter))
        assert r.status_code == 403
