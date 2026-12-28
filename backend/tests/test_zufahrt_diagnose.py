"""Unerreichbare Punkte: Ursache nennen, Ausweichstelle vorschlagen, Ausnahme zulassen.

Gemeldet: eine Sammeltour mit 12 t. Der Wegpunkt an einer Schule lag hinter einer
3,5-t-Grenze ohne „Anlieger frei“, jede Zufahrt war gesperrt, und die Meldung
zählte nur auf, was alles sperren *könnte*. Die Zusagen:

- die 422 nennt den Punkt, die Sperre und ihre Stelle, dazu die nächste
  erreichbare Stelle (``vorschlag``);
- eine Ausnahme (Sondergenehmigung) gibt nur die gebrochenen Abschnitte der
  kürzesten Zufahrt frei — hinein und hinaus —, und nur, wenn es ohne sie nicht geht;
- die Höhe ist nicht ausnahmefähig (``ausnahme_moeglich`` false);
- ohne Ausnahme bleibt die Anfrage an GraphHopper bytegleich.

Der Graph ist gestellt (``_Insel``): S → A → B → W → B → A → Z, das Stück A–B trägt
die Sperre, W liegt dahinter.
"""

import uuid
from types import SimpleNamespace

import pytest
from geoalchemy2.shape import from_shape
from httpx import ASGITransport, AsyncClient
from shapely.geometry import Point
from sqlalchemy import delete, select

from app.api.deps import get_current_user, get_org_context, get_token_data
from app.database import AsyncSessionLocal, engine
from app.main import app
from app.models.audit_log import AuditLog
from app.models.convoy import Convoy, ConvoyVehicle
from app.models.organization import Organization, UserOrganization
from app.models.route import Route
from app.models.user import User
from app.models.vehicle import Vehicle
from app.models.waypoint import Waypoint
from app.services import routing as routing_svc
from app.services import zufahrt

S = [11.00, 47.90]
A = [11.10, 47.94]
B = [11.10, 47.95]
W = [11.10, 47.96]
Z = [11.20, 48.00]


class _Antwort:
    def __init__(self, status, body):
        self.status_code = status
        self.is_success = status < 400
        self._body = body
        self.text = str(body)

    def json(self):
        return self._body


def _keine():
    return _Antwort(400, {"message": "Connection between locations not found"})


def _pfad(coords, details=None):
    return _Antwort(200, {"paths": [{
        "distance": 1000.0 * (len(coords) - 1), "time": 60_000,
        "points": {"type": "LineString", "coordinates": coords},
        "details": details or {}, "instructions": [],
    }]})


class _Insel:
    """GraphHopper mit einem Punkt W hinter einer Sperre auf dem Stück A–B.

    ``sperre``: welche Regel das Stück sperrt — ``gewicht`` (3,5 t) oder
    ``hoehe`` (3,5 m). Gesperrt ist W, solange die harte Regel ohne Fläche der
    Ausnahme in der Anfrage steht."""

    def __init__(self, sperre="gewicht"):
        self.sperre = sperre
        self.gesendet: list[dict] = []

    def _gesperrt(self, payload):
        regeln = payload.get("custom_model", {}).get("priority", [])
        for r in regeln:
            if r["multiply_by"] != "0":
                continue
            if self.sperre == "gewicht" and r["if"].startswith(("max_weight <", "(max_weight <")):
                return "!in_ausnahme" not in r["if"]
            if self.sperre == "hoehe" and r["if"].startswith("max_height <"):
                return True
        return False

    def antwort(self, payload):
        self.gesendet.append(payload)
        pts = payload["points"]
        if W in pts and self._gesperrt(payload):
            return _keine()
        coords: list = [pts[0]]
        details: dict[str, list] = {}
        for a, b in zip(pts, pts[1:]):
            if b == W:
                stueck = [A, B, W]
            elif a == W:
                stueck = [B, A, b]
            else:
                stueck = [b]
            start = len(coords) - 1
            coords += stueck
            if W in (a, b):
                # Das Stück A–B: hinein an Index start+1..start+2, hinaus start+1..start+2.
                von = start + 1 if b == W else start + 1
                feld = "max_weight" if self.sperre == "gewicht" else "max_height"
                details.setdefault(feld, []).append([von, von + 1, 3.5])
        return _pfad(coords, details)

    def httpx(self):
        insel = self

        class _Client:
            def __init__(self, *a, **k):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False

            async def post(self, url, json):
                return insel.antwort(json)

        return SimpleNamespace(AsyncClient=_Client)


PUNKTE = [{"lon": S[0], "lat": S[1]}, {"lon": W[0], "lat": W[1]}, {"lon": Z[0], "lat": Z[1]}]
ZWOELF_T = {"max_weight_t": 12.0}


def _kontext(vp=ZWOELF_T):
    return routing_svc._Kontext(PUNKTE, vp, "standard", None, True, True)


# ── Regeln ohne Netz ─────────────────────────────────────────────────────────


def test_anlieger_frei_ist_keine_gebrochene_sperre():
    details = {
        "max_weight": [[0, 1, 3.5], [1, 2, 7.5], [2, 3, 30.0]],
        "max_weight_except": [[1, 2, "destination"]],
    }
    ab = zufahrt.gesperrte_abschnitte(details, ZWOELF_T, {zufahrt.GEWICHT})
    assert [(a["von"], a["wert"]) for a in ab] == [(0, 3.5)]


def test_lkw_verbot_gilt_erst_ueber_dreieinhalb_tonnen():
    details = {"hgv": [[0, 1, "no"]], "road_access": [[1, 2, "NO"]]}
    alle = {zufahrt.LKW, zufahrt.ZUFAHRT}
    assert [a["klasse"] for a in zufahrt.gesperrte_abschnitte(details, {"max_weight_t": 3.5}, alle)] == ["zufahrt"]
    assert [a["klasse"] for a in zufahrt.gesperrte_abschnitte(details, ZWOELF_T, alle)] == ["lkw", "zufahrt"]


def test_lkw_verbot_auf_einer_servicestrasse_ist_keine_gebrochene_sperre():
    # Dort meidet das Custom Model nur (Pkw-Spur am Fähranleger).
    details = {
        "hgv": [[0, 4, "no"]],
        "road_class": [[0, 1, "primary"], [1, 3, "service"], [3, 6, "tertiary"]],
    }
    ab = zufahrt.gesperrte_abschnitte(details, ZWOELF_T, {zufahrt.LKW})
    assert [(a["von"], a["bis"]) for a in ab] == [(0, 1), (3, 4)]


def test_korridor_ein_kreis_je_teilstueck_um_dessen_mitte():
    coords = [S, A, B, W]
    kreise = zufahrt.korridor(coords, [{"von": 1, "bis": 2}, {"von": 1, "bis": 3}])
    assert len(kreise) == 2  # A–B einmal, B–W einmal
    ring = kreise[0]["coordinates"][0]
    mitte_lon = sum(p[0] for p in ring[:-1]) / (len(ring) - 1)
    mitte_lat = sum(p[1] for p in ring[:-1]) / (len(ring) - 1)
    assert mitte_lon == pytest.approx(11.10, abs=1e-6)
    assert mitte_lat == pytest.approx(47.945, abs=1e-6)
    # Kein Knoten liegt im Kreis: eine Nachbarkante an A oder B wird nicht frei.
    breite = max(p[1] for p in ring) - min(p[1] for p in ring)
    assert breite < 0.0001


def test_hoehe_und_gebiet_sind_nicht_ausnahmefaehig():
    assert zufahrt.HOEHE not in zufahrt.AUSNAHMEFAEHIG
    assert zufahrt.GEBIET not in zufahrt.AUSNAHMEFAEHIG


def test_ohne_ausnahme_bleibt_die_anfrage_wie_sie_war():
    vp = {"max_height_m": 3.8, "max_weight_t": 12.0}
    alt = routing_svc._payload(PUNKTE, vp, "standard", True, True, None, True)
    leer = routing_svc._payload(PUNKTE, vp, "standard", True, True, None, True, ausnahmen=[])
    assert alt == leer
    assert "areas" not in alt["custom_model"]


# ── Diagnose und Ausnahme gegen den gestellten Graphen ───────────────────────


async def test_diagnose_nennt_punkt_sperre_stelle_und_ausweichstelle(monkeypatch):
    insel = _Insel("gewicht")
    monkeypatch.setattr(routing_svc, "httpx", insel.httpx())
    befund = await routing_svc.diagnose(_kontext())

    [punkt] = befund["punkte"]
    assert punkt["index"] == 1
    assert punkt["ursache"] == zufahrt.GEWICHT
    assert punkt["wert"] == 3.5
    assert punkt["vorschlag"] == {"lat": A[1], "lon": A[0]}
    assert punkt["stelle"] == {"lat": A[1], "lon": A[0]}
    assert punkt["ausnahme_moeglich"] is True
    assert befund["abschnitte"] == []


async def test_hinter_einer_zu_niedrigen_bruecke_hilft_keine_ausnahme(monkeypatch):
    insel = _Insel("hoehe")
    monkeypatch.setattr(routing_svc, "httpx", insel.httpx())
    befund = await routing_svc.diagnose(_kontext({"max_height_m": 3.8, "max_weight_t": 12.0}))

    [punkt] = befund["punkte"]
    assert punkt["ursache"] == zufahrt.HOEHE
    assert punkt["ausnahme_moeglich"] is False
    assert punkt["vorschlag"] == {"lat": A[1], "lon": A[0]}


async def test_ausnahme_gibt_nur_die_zufahrt_frei(monkeypatch):
    insel = _Insel("gewicht")
    monkeypatch.setattr(routing_svc, "httpx", insel.httpx())
    daten = await routing_svc.calculate_route(PUNKTE, ZWOELF_T, "standard", ausnahmen=[1])

    assert daten["ausnahmen_genutzt"] == [1]
    letzte = insel.gesendet[-1]["custom_model"]
    ids = [f["id"] for f in letzte["areas"]["features"]]
    # Hinein und hinaus je ein Kreis um die Mitte von A–B.
    assert ids == ["ausnahme_0", "ausnahme_1"]
    hart = [r for r in letzte["priority"] if r["multiply_by"] == "0" and "max_weight" in r["if"]]
    assert hart == [{
        "if": "(max_weight < 12.0 && max_weight_except != DESTINATION) && !in_ausnahme_0 && !in_ausnahme_1",
        "multiply_by": "0",
    }]
    # Die übrigen harten Sperren bleiben unberührt.
    assert {"if": "road_access == NO && !in_ausnahme_0 && !in_ausnahme_1", "multiply_by": "0"} not in letzte["priority"]
    assert {"if": "(road_access == NO) && !in_ausnahme_0 && !in_ausnahme_1", "multiply_by": "0"} in letzte["priority"]


async def test_ausnahme_wird_nicht_gebraucht_wenn_es_ohne_geht(monkeypatch):
    insel = _Insel("gewicht")
    monkeypatch.setattr(routing_svc, "httpx", insel.httpx())
    # Ein Verband ohne Gewicht kommt regulär an W heran.
    daten = await routing_svc.calculate_route(PUNKTE, {"max_height_m": 3.0}, "standard", ausnahmen=[1])
    assert daten["ausnahmen_genutzt"] == []
    assert len(insel.gesendet) == 1
    assert "areas" not in insel.gesendet[0].get("custom_model", {})


# ── Durch die App ────────────────────────────────────────────────────────────


@pytest.fixture(autouse=True)
async def reset_db_engine():
    """Jeder Test hat seine eigene Event-Loop; der Pool darf keine Verbindung mitnehmen."""
    yield
    await engine.dispose()


@pytest.fixture
async def tour():
    marker = uuid.uuid4().hex[:8]
    async with AsyncSessionLocal() as db:
        user = User(email=f"zf-{marker}@test.invalid", hashed_password="x", is_active=True)
        db.add(user)
        await db.flush()
        org = Organization(name=f"Org {marker}", slug=f"org-{marker}", owner_id=user.id)
        db.add(org)
        await db.flush()
        db.add(UserOrganization(user_id=user.id, organization_id=org.id, role="planer"))
        convoy = Convoy(
            name=f"Sammeltour {marker}", owner_id=user.id, organization_id=org.id,
            start_point=from_shape(Point(*S), srid=4326),
            end_point=from_shape(Point(*Z), srid=4326),
        )
        lkw = Vehicle(name=f"Lkw {marker}", weight_kg=12000, owner_id=user.id)
        db.add_all([convoy, lkw])
        await db.flush()
        schule = Waypoint(
            convoy_id=convoy.id, name="Mädchenrealschule", order_index=0,
            location=from_shape(Point(*W), srid=4326),
        )
        db.add_all([ConvoyVehicle(convoy_id=convoy.id, vehicle_id=lkw.id, position=0), schule])
        await db.commit()
        ids = SimpleNamespace(
            user_id=user.id, org_id=org.id, convoy_id=convoy.id, vehicle_id=lkw.id, waypoint_id=schule.id,
        )
        nutzer, organisation = user, org

    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=ids.user_id, is_superadmin=False)
    app.dependency_overrides[get_token_data] = lambda: SimpleNamespace(user_id=str(ids.user_id), is_demo=False)
    app.dependency_overrides[get_org_context] = lambda: (nutzer, organisation, "planer")
    yield ids
    app.dependency_overrides.clear()

    async with AsyncSessionLocal() as db:
        await db.execute(delete(AuditLog).where(AuditLog.org_id == ids.org_id))
        await db.execute(delete(Route).where(Route.convoy_id == ids.convoy_id))
        await db.execute(delete(Waypoint).where(Waypoint.convoy_id == ids.convoy_id))
        await db.execute(delete(ConvoyVehicle).where(ConvoyVehicle.convoy_id == ids.convoy_id))
        await db.execute(delete(Convoy).where(Convoy.id == ids.convoy_id))
        await db.execute(delete(Vehicle).where(Vehicle.id == ids.vehicle_id))
        await db.execute(delete(UserOrganization).where(UserOrganization.organization_id == ids.org_id))
        await db.execute(delete(Organization).where(Organization.id == ids.org_id))
        await db.execute(delete(User).where(User.id == ids.user_id))
        await db.commit()


def _client():
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def test_die_meldung_nennt_den_wegpunkt_und_die_ausnahme_hilft(tour, monkeypatch):
    insel = _Insel("gewicht")
    monkeypatch.setattr(routing_svc, "httpx", insel.httpx())
    base = f"/api/convoys/{tour.convoy_id}"
    async with _client() as client:
        gescheitert = await client.post(f"{base}/calculate-route")
        gesetzt = await client.put(f"{base}/waypoints/{tour.waypoint_id}", json={"zufahrt_ausnahme": True})
        berechnet = await client.post(f"{base}/calculate-route")

    assert gescheitert.status_code == 422
    detail = gescheitert.json()["detail"]
    assert "Wegpunkt „Mädchenrealschule“ ist mit dem Verband nicht erreichbar" in detail["message"]
    assert "Gewichtsgrenze von 3,5 t" in detail["message"]
    [punkt] = detail["diagnose"]["punkte"]
    assert punkt["waypoint_id"] == str(tour.waypoint_id)
    assert punkt["art"] == "wegpunkt"
    assert punkt["ausnahme_moeglich"] is True
    assert punkt["ausnahme_gesetzt"] is False
    assert punkt["vorschlag"] == {"lat": A[1], "lon": A[0]}

    assert gesetzt.status_code == 200, gesetzt.text
    assert gesetzt.json()["zufahrt_ausnahme"] is True
    assert berechnet.status_code == 200, berechnet.text
    assert berechnet.json()["routing_params"]["zufahrt_ausnahmen"] == ["Mädchenrealschule"]

    async with AsyncSessionLocal() as db:
        protokoll = (await db.execute(
            select(AuditLog).where(AuditLog.org_id == tour.org_id, AuditLog.action == "waypoint.zufahrt_ausnahme")
        )).scalars().all()
    assert [p.detail["an"] for p in protokoll] == [True]


async def test_ausnahme_fuer_das_ziel_am_konvoi(tour, monkeypatch):
    async with _client() as client:
        geaendert = await client.put(f"/api/convoys/{tour.convoy_id}", json={"ziel_zufahrt_ausnahme": True})
    assert geaendert.status_code == 200, geaendert.text
    assert geaendert.json()["ziel_zufahrt_ausnahme"] is True
    assert geaendert.json()["start_zufahrt_ausnahme"] is False
