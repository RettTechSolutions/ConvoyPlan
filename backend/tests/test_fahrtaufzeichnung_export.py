"""Fahrtaufzeichnung: GPX und PDF-Fahrtbericht (Task 7)."""
from datetime import datetime, timedelta, timezone

from zoneinfo import ZoneInfo

import gpxpy
import pytest
from sqlalchemy import update

from app.config import settings
from app.database import AsyncSessionLocal
from app.models.convoy import Convoy
from app.models.fahrtaufzeichnung import FahrtPunkt
from app.models.fahrtaufzeichnung import FahrtPlan
from app.services import fahrt_auswertung as ausw
from app.services import pdf as pdf_svc
from app.services.export import build_fahrt_gpx
from tests.aktionsseite_fixtures import aktion, client, h, reset_db_engine  # noqa: F401
from tests.test_fahrtaufzeichnung_api import _daten_anlegen, fahrt, rollen  # noqa: F401

T0 = datetime(2026, 12, 14, 8, 0, tzinfo=timezone.utc)
PLAN = ausw.Plan(T0, [(10.0, 50.0), (10.0, 50.1)], [{"name": "Rast", "lat": 50.05, "lon": 10.0}])


def _punkte(minuten, quelle=None):
    return [ausw.Punkt(T0 + timedelta(minutes=m), 50.0 + m * 0.001, 10.0, quelle) for m in minuten]


@pytest.fixture
def gedruckt(monkeypatch):
    """Jeder Text, den das PDF setzt (cell, multi_cell, Tabellenzellen), als ein Text."""
    texte: list[str] = []
    cell, multi_cell = pdf_svc._PDF.cell, pdf_svc._PDF.multi_cell

    def _cell(self, w=None, h=None, text="", *a, **k):
        texte.append(str(text).strip())
        return cell(self, w, h, text, *a, **k)

    def _multi_cell(self, w, h=None, text="", *a, **k):
        texte.append(str(text).strip())
        return multi_cell(self, w, h, text, *a, **k)

    monkeypatch.setattr(pdf_svc._PDF, "cell", _cell)
    monkeypatch.setattr(pdf_svc._PDF, "multi_cell", _multi_cell)

    return texte


def _text(texte: list[str]) -> str:
    return " ".join(" ".join(texte).split())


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
    assert [t.name for t in gpx.tracks][:2] == ["Geplant (ab 14.12. 09:00)", "Geplant (ab 14.12. 10:00)"]


# ── Endpunkte ────────────────────────────────────────────────────────────────

FUNKLOCH = "gepufferte Positionen erscheinen zeitlich gestaucht"


async def test_gpx_endpunkt(client, fahrt):
    await _daten_anlegen(fahrt)
    r = await client.get(f"/api/convoys/{fahrt.convoy_id}/export/fahrt.gpx", headers=h(fahrt.planer))
    assert r.status_code == 200, r.text
    gpx = gpxpy.parse(r.text)
    assert [t.name for t in gpx.tracks] == ["Geplant", "LKW 1"]
    assert "attachment" in r.headers["content-disposition"]


async def test_pdf_ohne_kachelserver_nennt_inhalt(client, fahrt, monkeypatch, gedruckt):
    monkeypatch.setattr(settings, "roadbook_tile_url", "")
    await _daten_anlegen(fahrt)
    r = await client.get(f"/api/convoys/{fahrt.convoy_id}/export/fahrtbericht.pdf", headers=h(fahrt.planer))
    assert r.status_code == 200, r.text
    assert r.content.startswith(b"%PDF")
    text = _text(gedruckt)
    assert "LKW 1" in text and "Abweichungen" in text
    assert FUNKLOCH in text  # Telefonpunkte (quelle NULL)


async def test_pdf_nur_tracker_ohne_funkloch_hinweis(client, fahrt, monkeypatch, gedruckt):
    monkeypatch.setattr(settings, "roadbook_tile_url", "")
    await _daten_anlegen(fahrt)
    async with AsyncSessionLocal() as db:
        await db.execute(update(FahrtPunkt).where(FahrtPunkt.convoy_id == fahrt.convoy_id).values(quelle="tracker"))
        await db.commit()
    r = await client.get(f"/api/convoys/{fahrt.convoy_id}/export/fahrtbericht.pdf", headers=h(fahrt.admin))
    assert r.status_code == 200
    assert FUNKLOCH not in _text(gedruckt)
    assert "LKW 1" in _text(gedruckt)


async def test_pdf_ohne_plan_sagt_es(client, fahrt, monkeypatch, gedruckt):
    monkeypatch.setattr(settings, "roadbook_tile_url", "")
    await _daten_anlegen(fahrt, mit_plan=False)
    r = await client.get(f"/api/convoys/{fahrt.convoy_id}/export/fahrtbericht.pdf", headers=h(fahrt.admin))
    assert r.status_code == 200
    assert "keine geplante Route zur Fahrt" in _text(gedruckt)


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


async def test_pdf_nennt_abweichung_und_luecke(client, fahrt, monkeypatch, gedruckt):
    monkeypatch.setattr(settings, "roadbook_tile_url", "")
    t0 = datetime.now(timezone.utc) - timedelta(hours=2)
    async with AsyncSessionLocal() as db:
        await db.execute(update(Convoy).where(Convoy.id == fahrt.convoy_id).values(fahrt_aufzeichnen=True))
        db.add(FahrtPlan(convoy_id=fahrt.convoy_id, gueltig_ab=t0,
                         geojson={"type": "LineString", "coordinates": [[10.0, 50.0], [10.0, 50.1]]},
                         distance_m=11000, duration_s=600, wegpunkte=[]))
        # ~3,5 km neben dem Plan, 3 km Weg; danach 30 min ohne Position.
        zeiten = [0, 1, 2, 3, 33]
        for m, lat in zip(zeiten, (50.0, 50.01, 50.02, 50.03, 50.04)):
            db.add(FahrtPunkt(convoy_id=fahrt.convoy_id, vehicle_id=fahrt.spitze, fahrzeug_name="LKW 1",
                              recorded_at=t0 + timedelta(minutes=m), lat=lat, lon=10.05))
        await db.commit()
    r = await client.get(f"/api/convoys/{fahrt.convoy_id}/export/fahrtbericht.pdf", headers=h(fahrt.admin))
    assert r.status_code == 200
    j = (await client.get(f"/api/convoys/{fahrt.convoy_id}/fahrt", headers=h(fahrt.admin))).json()
    assert len(j["abweichungen"]) >= 1 and len(j["luecken"]) == 1
    text = _text(gedruckt)
    assert "Keine Abweichungen" not in text and "Keine Lücken" not in text
    ab, lk = j["abweichungen"][0], j["luecken"][0]
    zone = ZoneInfo("Europe/Berlin")
    assert datetime.fromisoformat(ab["beginn"]).astimezone(zone).strftime("%d.%m.%Y %H:%M") in text
    assert datetime.fromisoformat(lk["ende"]).astimezone(zone).strftime("%d.%m.%Y %H:%M") in text


# ── PDF, rein ────────────────────────────────────────────────────────────────


def _bericht(monkeypatch, gedruckt, abweichung_ende):
    """Ein Bericht aus gestellten Daten; gibt Text und alle Füllfarben (RGB 0–255) zurück."""
    import re
    import zlib

    from types import SimpleNamespace

    from app.schemas.fahrt import FahrtAbweichung, FahrtAntwort, FahrtFahrzeug
    from app.services import fahrtbericht
    from app.services.fahrtaufzeichnung import FahrtDaten, FahrzeugSpur, SpurPunkt

    spur = FahrzeugSpur(None, "LKW 1", None, [SpurPunkt(T0, 50.0, 10.0, "tracker"),
                                               SpurPunkt(T0 + timedelta(hours=20), 50.1, 10.0, "tracker")])
    antwort = FahrtAntwort(
        aufzeichnen=True,
        fahrzeuge=[FahrtFahrzeug(vehicle_id=None, name="LKW 1", farbe=None, punkte=[],
                                 anfang=T0, ende=T0 + timedelta(hours=20), strecke_m=11000)],
        abweichungen=[FahrtAbweichung(vehicle_id=None, name="LKW 1", beginn=T0 + timedelta(hours=14),
                                      ende=abweichung_ende, max_abstand_m=3000, km_plan=4.0)],
    )
    pdf = fahrtbericht.generate_fahrtbericht(
        SimpleNamespace(name="Konvoi"), "Org", FahrtDaten(True, [], [spur]), antwort, None, T0,
    )
    # Füllfarben stehen als ``r g b rg`` (0–1) in den Inhaltsströmen.
    farben = set()
    for strom in re.findall(rb"stream\r?\n(.*?)endstream", pdf, re.S):
        try:
            inhalt = zlib.decompress(strom)
        except zlib.error:
            continue
        for r, g, b in re.findall(rb"([\d.]+) ([\d.]+) ([\d.]+) rg", inhalt):
            farben.add(tuple(round(float(x) * 255) for x in (r, g, b)))
    return _text(gedruckt), farben


def test_pdf_farbe_als_farbfeld_und_dauer(monkeypatch, gedruckt):
    from app.services.fahrtbericht import PALETTE

    text, farben = _bericht(monkeypatch, gedruckt, T0 + timedelta(hours=15))
    assert PALETTE[0] in farben
    assert "#dc2626" not in text
    assert "Dauer" in text and "Fahrzeit" not in text


def test_pdf_abweichung_bis_mit_datum_ueber_mitternacht(monkeypatch, gedruckt):
    # Beginn 14.12. 23:00 Ortszeit, Ende 15.12. 00:30.
    text, _ = _bericht(monkeypatch, gedruckt, T0 + timedelta(hours=15, minutes=30))
    assert "14.12.2026 23:00" in text and "15.12.2026 00:30" in text


def test_pdf_abweichung_bis_am_selben_tag_nur_uhrzeit(monkeypatch, gedruckt):
    # Beginn 23:00, Ende 23:40 Ortszeit.
    text, _ = _bericht(monkeypatch, gedruckt, T0 + timedelta(hours=14, minutes=40))
    assert "14.12.2026 23:00" in text
    assert "14.12.2026 23:40" not in text and "23:40" in text
