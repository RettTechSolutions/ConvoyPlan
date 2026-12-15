"""Gemiedene Kreuzungen am Konvoi, Linksabbieger an der Route — durch die App.

Gesetzt wird per ``PUT /api/convoys/{id}`` (``gemiedene_kreuzungen``, ``[]`` leert,
weglassen ändert nichts); jede Berechnung nimmt die Punkte mit und speichert die
Liste an der Route. ``None`` an der Route heißt: nicht ermittelt (alte Route).
"""
import copy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from geoalchemy2.shape import from_shape
from shapely.geometry import LineString, Point
from sqlalchemy import delete, select, update

from app.database import AsyncSessionLocal, engine
from app.mcp import tools_read
from app.models.convoy import Convoy
from app.models.organization import UserOrganization
from app.models.route import Route
from app.models.user import User
from app.services import routing as routing_svc
from app.services import wiederherstellung
from tests.aktionsseite_fixtures import _token, aktion, client, h, reset_db_engine  # noqa: F401

_PROBEN = json.loads((Path(__file__).parent / "proben" / "graphhopper_linksabbieger.json").read_text())
ROEMERKESSEL = {"lat": 47.9569, "lon": 10.86201, "name": "B 17"}


class _Antwort:
    status_code = 200
    is_success = True

    def __init__(self, body):
        self._body = body
        self.text = str(body)

    def json(self):
        return self._body


def _graphhopper(gesendet: list):
    p = copy.deepcopy(_PROBEN["roemerkessel_links"])
    body = {"paths": [{"distance": 5011.0, "time": 274_000, "points": p["points"],
                       "details": p["details"], "instructions": p["instructions"]}]}

    class _Client:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, json):
            gesendet.append(json)
            return _Antwort(body)

    return SimpleNamespace(AsyncClient=_Client)


@pytest.fixture(autouse=True)
async def frische_engine():
    """Verbindungen eines vorigen Moduls hängen an dessen Event-Loop; die Fixture
    ``aktion`` bräuchte sie schon beim Aufbau (in der CI: „attached to a different loop“)."""
    await engine.dispose()
    yield


@pytest.fixture
async def konvoi(aktion):
    """Konvoi mit Start und Ziel in Fuchstal, dazu ein Beobachter."""
    async with AsyncSessionLocal() as db:
        await db.execute(update(Convoy).where(Convoy.id == aktion.convoy_id).values(
            start_point=from_shape(Point(10.8312, 47.9417), srid=4326),
            end_point=from_shape(Point(10.8567, 47.9708), srid=4326),
        ))
        beob = User(email=f"la-be-{aktion.org_id.hex[:8]}@test.invalid", hashed_password="x")
        db.add(beob)
        await db.flush()
        db.add(UserOrganization(user_id=beob.id, organization_id=aktion.org_id, role="beobachter"))
        await db.commit()
        aktion.users.append(beob.id)
        aktion.beobachter = _token(beob.id, beob.token_version, role="beobachter",
                                   org_id=str(aktion.org_id), org_slug="x")
    yield aktion
    async with AsyncSessionLocal() as db:
        await db.execute(delete(Route).where(Route.convoy_id == aktion.convoy_id))
        await db.commit()


async def _put(client, k, body, token=None):
    return await client.put(f"/api/convoys/{k.convoy_id}", json=body, headers=h(token or k.admin))


async def _berechnen(client, k, monkeypatch, gesendet=None):
    monkeypatch.setattr(routing_svc, "httpx", _graphhopper(gesendet if gesendet is not None else []))
    r = await client.post(f"/api/convoys/{k.convoy_id}/calculate-route", headers=h(k.admin))
    assert r.status_code == 200, r.text
    return r.json()


async def test_berechnung_speichert_die_liste(client, konvoi, monkeypatch):
    berechnet = await _berechnen(client, konvoi, monkeypatch)
    assert [(e["strasse"], e["stufe"]) for e in berechnet["linksabbieger"]] == [("B 17", "offen")]
    geladen = await client.get(f"/api/convoys/{konvoi.convoy_id}/route", headers=h(konvoi.admin))
    assert geladen.json()["linksabbieger"] == berechnet["linksabbieger"]


async def test_standard_ist_leer(client, konvoi):
    r = await client.get(f"/api/convoys/{konvoi.convoy_id}", headers=h(konvoi.admin))
    assert r.json()["gemiedene_kreuzungen"] == []


async def test_meiden_per_put_und_neu_berechnen(client, konvoi, monkeypatch):
    r = await _put(client, konvoi, {"gemiedene_kreuzungen": [ROEMERKESSEL]})
    assert r.status_code == 200, r.text
    assert r.json()["gemiedene_kreuzungen"] == [ROEMERKESSEL]
    gesendet: list = []
    berechnet = await _berechnen(client, konvoi, monkeypatch, gesendet)
    assert [f["id"] for f in gesendet[0]["custom_model"]["areas"]["features"]] == ["kreuzung_0"]
    # Die gestellte Antwort biegt trotzdem dort ab: nicht umfahrbar.
    assert berechnet["linksabbieger"][0]["stufe"] == "nicht_umfahrbar"


async def test_doppelte_punkte_werden_zusammengelegt(client, konvoi):
    nah = {**ROEMERKESSEL, "lat": ROEMERKESSEL["lat"] + 10 / 110_540, "name": "doppelt"}
    r = await _put(client, konvoi, {"gemiedene_kreuzungen": [ROEMERKESSEL, nah]})
    assert r.json()["gemiedene_kreuzungen"] == [ROEMERKESSEL]


async def test_leeren_mit_leerer_liste(client, konvoi):
    await _put(client, konvoi, {"gemiedene_kreuzungen": [ROEMERKESSEL]})
    r = await _put(client, konvoi, {"name": "Umbenannt"})
    assert r.json()["gemiedene_kreuzungen"] == [ROEMERKESSEL]
    # ``null`` ist kein Leeren: das Feld bleibt, wie es war.
    r = await _put(client, konvoi, {"gemiedene_kreuzungen": None})
    assert r.status_code == 200, r.text
    assert r.json()["gemiedene_kreuzungen"] == [ROEMERKESSEL]
    r = await _put(client, konvoi, {"gemiedene_kreuzungen": []})
    assert r.json()["gemiedene_kreuzungen"] == []


@pytest.mark.parametrize("liste", [
    [{"lat": 91, "lon": 10.0}],
    [{"lat": 47.0, "lon": 181}],
    [{"lat": 47.0, "lon": 10.0, "name": "x" * 121}],
    [{"lat": 47.0, "lon": 10.0, "unbekannt": 1}],
    [None],
    [{"lat": 47.0 + i / 100, "lon": 10.0} for i in range(51)],
])
async def test_unsinn_ist_422(client, konvoi, liste):
    r = await _put(client, konvoi, {"gemiedene_kreuzungen": liste})
    assert r.status_code == 422, r.text


async def test_beobachter_darf_nicht_meiden(client, konvoi):
    r = await _put(client, konvoi, {"gemiedene_kreuzungen": [ROEMERKESSEL]}, token=konvoi.beobachter)
    assert r.status_code == 403
    async with AsyncSessionLocal() as db:
        assert (await db.get(Convoy, konvoi.convoy_id)).gemiedene_kreuzungen == []


async def test_alte_route_ohne_liste_ist_none(client, konvoi):
    async with AsyncSessionLocal() as db:
        db.add(Route(convoy_id=konvoi.convoy_id, distance_m=5000, duration_s=300,
                     geometry=from_shape(LineString([(10.83, 47.94), (10.86, 47.97)]), srid=4326)))
        await db.commit()
    r = await client.get(f"/api/convoys/{konvoi.convoy_id}/route", headers=h(konvoi.admin))
    assert r.status_code == 200, r.text
    assert r.json()["linksabbieger"] is None


async def test_mcp_liest_die_liste(client, konvoi, monkeypatch):
    await _berechnen(client, konvoi, monkeypatch)
    async with AsyncSessionLocal() as db:
        route = (await db.execute(select(Route).where(Route.convoy_id == konvoi.convoy_id))).scalar_one()
    assert route.linksabbieger[0]["strasse"] == "B 17"
    quelle = Path(tools_read.__file__).read_text()
    assert '"linksabbieger": route.linksabbieger' in quelle


def test_alter_wiederherstellungspunkt_ohne_feld():
    # Ein Punkt von vor 0095 kennt das Feld nicht: es bleibt weg, und die
    # Vorgabe der Spalte greift (``[]``, nie NULL).
    daten = wiederherstellung.zeile_zurueck(Convoy, {"name": "Alt"})
    assert "gemiedene_kreuzungen" not in daten
    spalte = Convoy.__table__.c.gemiedene_kreuzungen
    assert not spalte.nullable and spalte.server_default is not None
    assert spalte.default.arg(None) == []
