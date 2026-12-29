"""Lkw-Verbote und Zufahrtsbeschränkungen: gemieden beim Routing, gezeigt danach.

Gemeldet bei einer Sammeltour mit einem 12-Tonner im Oberland: die Route nahm
die TÖL 5 zwischen Penzberg und Gaißach und An der Osterleite in Bad Tölz
(beide ``hgv=no``) und führte durch die Altstadt von Murnau über die
Lederergasse (``motor_vehicle=destination``). Der Graph kannte weder ``hgv``
noch ``road_access`` — der Verband fuhr wie ein Pkw.

Die Zusagen:

- ein Lkw-Verbot gilt, wenn das schwerste Fahrzeug **über 3,5 t** wiegt:
  ``hgv=no`` sperrt, „Anlieger/Lieferverkehr frei" wird stark gemieden;
- ein Verband bis 3,5 t (MTW) bekommt keine Lkw-Regel, ohne Gewicht auch nicht —
  die Liste sagt dann ``unbekannt`` statt ``frei``;
- Zufahrtsbeschränkungen (Anlieger, Privatweg …) meidet **jeder** Verband;
- was die Route trotzdem befährt, steht in der Liste, mit Stelle und Länge,
  und wird gespeichert, im Marschbefehl und im Roadbook gedruckt;
- kennt der Graph ``hgv``/``road_access`` nicht, wird ohne geroutet statt gar
  nicht, und die Liste bleibt „nicht ermittelt" (``None``, nicht ``[]``);
- das Custom Model senkt kein Gewicht (Landmarks, ``test_routing_landmarks.py``).
"""

import re
import uuid
from types import SimpleNamespace

import pytest
from geoalchemy2.shape import from_shape
from httpx import ASGITransport, AsyncClient
from shapely.geometry import Point
from sqlalchemy import delete

from app.api.deps import get_current_user, get_token_data
from app.database import AsyncSessionLocal, engine
from app.main import app
from app.models.convoy import Convoy, ConvoyVehicle
from app.models.organization import Organization, UserOrganization
from app.models.route import Route
from app.models.user import User
from app.models.vehicle import Vehicle
from app.services import durchfahrtsverbote as dv
from app.services import pdf as pdf_svc
from app.services import roadbook as roadbook_svc
from app.services import route_steps
from app.services import routing as routing_svc

COORDS = [[11.0, 47.80], [11.0, 47.81], [11.0, 47.82], [11.0, 47.83]]
KM = [round(m / 1000, 1) for m in route_steps.cumulative_m(COORDS)]


# ── Die Regel ────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("gewicht, lkw", [(None, None), (3.5, False), (3.6, True), (12.0, True)])
def test_lkw_ist_ueber_dreieinhalb_tonnen(gewicht, lkw):
    assert dv.ist_lkw(gewicht) is lkw


def test_lkw_verbot_steht_mit_stelle_und_laenge_in_der_liste():
    [e] = dv.verbote([[1, 3, "no"]], [], COORDS, 12.0)
    assert e["art"] == "lkw" and e["wert"] == "no" and e["stufe"] == "betroffen"
    assert e["km"] == KM[1]
    assert (e["lat"], e["lon"]) == (47.81, 11.0)
    assert e["laenge_m"] == round(route_steps.cumulative_m(COORDS)[3] - route_steps.cumulative_m(COORDS)[1])
    assert e["linie"] == [[11.0, 47.81], [11.0, 47.82], [11.0, 47.83]]


@pytest.mark.parametrize("gewicht, stufe", [(12.0, "betroffen"), (3.5, "frei"), (None, "unbekannt")])
def test_lkw_verbot_gilt_nur_ueber_dreieinhalb_tonnen(gewicht, stufe):
    [e] = dv.verbote([[0, 1, "destination"]], [], COORDS, gewicht)
    assert e["stufe"] == stufe


@pytest.mark.parametrize("gewicht", [12.0, 3.5, None])
def test_zufahrtsbeschraenkung_gilt_fuer_jeden(gewicht):
    [e] = dv.verbote([], [[0, 1, "destination"]], COORDS, gewicht)
    assert (e["art"], e["stufe"]) == ("zufahrt", "betroffen")


@pytest.mark.parametrize("wert", ["missing", "yes", "designated", None, "unsinn"])
def test_was_kein_lkw_verbot_ist_steht_nicht_drin(wert):
    assert dv.verbote([[0, 1, wert]], [], COORDS, 12.0) == []


@pytest.mark.parametrize("wert", ["yes", "other", None])
def test_was_keine_zufahrtsbeschraenkung_ist_steht_nicht_drin(wert):
    assert dv.verbote([], [[0, 1, wert]], COORDS, 12.0) == []


def test_kaputte_eintraege_werden_uebergangen():
    assert dv.verbote([["x", 1, "no"], [0], None], [[1, 2]], COORDS, 12.0) == []


def test_in_fahrtrichtung_lkw_vor_zufahrt_an_derselben_stelle():
    liste = dv.verbote([[2, 3, "no"], [0, 1, "delivery"]], [[2, 3, "destination"]], COORDS, 12.0)
    assert [(e["km"], e["art"], e["wert"]) for e in liste] == [
        (KM[0], "lkw", "delivery"), (KM[2], "lkw", "no"), (KM[2], "zufahrt", "destination"),
    ]


def test_hinweispflichtig_ist_alles_ausser_frei():
    liste = dv.verbote([[0, 1, "no"]], [[1, 2, "private"]], COORDS, 3.5)
    assert [(e["art"], e["stufe"]) for e in dv.hinweispflichtig(liste)] == [("zufahrt", "betroffen")]


def test_jeder_wert_hat_einen_text():
    for wert in dv.HGV_WERTE:
        assert dv.text("lkw", wert) != wert
    for wert in dv.ZUFAHRT_WERTE:
        assert dv.text("zufahrt", wert) != wert


# ── Anfrage an GraphHopper ───────────────────────────────────────────────────


class _Antwort:
    def __init__(self, status, body):
        self.status_code = status
        self.is_success = status < 400
        self._body = body
        self.text = str(body)

    def json(self):
        return self._body


def _pfad(details):
    return {"paths": [{
        "distance": 3300.0, "time": 240_000,
        "points": {"type": "LineString", "coordinates": COORDS},
        "details": details, "instructions": [],
    }]}


def _graphhopper(antworten: list, gesendet: list):
    class _Client:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, json):
            gesendet.append(json)
            return antworten[min(len(gesendet), len(antworten)) - 1]

    return SimpleNamespace(AsyncClient=_Client)


PUNKTE = [{"lat": 47.80, "lon": 11.0}, {"lat": 47.83, "lon": 11.0}]


def _regeln(anfrage):
    return anfrage["custom_model"]["priority"]


async def test_ein_lkw_meidet_lkw_verbote_und_anliegerstrassen(monkeypatch):
    gesendet: list = []
    monkeypatch.setattr(routing_svc, "httpx", _graphhopper(
        [_Antwort(200, _pfad({"hgv": [[1, 2, "no"]], "road_access": [[2, 3, "destination"]]}))], gesendet,
    ))
    daten = await routing_svc.calculate_route(PUNKTE, {"max_weight_t": 12.0})

    [anfrage] = gesendet
    assert {"hgv", "road_access"} <= set(anfrage["details"])
    regeln = _regeln(anfrage)
    assert {"if": "hgv == NO && road_class != SERVICE", "multiply_by": "0"} in regeln
    assert {"if": routing_svc._LKW_MEIDEN, "multiply_by": "0.05"} in regeln
    assert {"if": "hgv == DISCOURAGED", "multiply_by": "0.3"} in regeln
    assert {"if": "road_access == NO", "multiply_by": "0"} in regeln
    assert {"if": routing_svc._ZUFAHRT_MEIDEN, "multiply_by": "0.05"} in regeln
    assert daten["hgv_details"] == [[1, 2, "no"]]
    assert daten["road_access_details"] == [[2, 3, "destination"]]


@pytest.mark.parametrize("params", [{"max_weight_t": 3.5}, {"max_height_m": 2.5}, None])
async def test_bis_dreieinhalb_tonnen_oder_ohne_gewicht_keine_lkw_regel(monkeypatch, params):
    gesendet: list = []
    monkeypatch.setattr(routing_svc, "httpx", _graphhopper([_Antwort(200, _pfad({}))], gesendet))
    await routing_svc.calculate_route(PUNKTE, params)

    regeln = _regeln(gesendet[0])
    assert not any("hgv" in r["if"] for r in regeln)
    # Anlieger ist auch ein MTW nicht.
    assert {"if": routing_svc._ZUFAHRT_MEIDEN, "multiply_by": "0.05"} in regeln
    # Gemeldet wird trotzdem — die Liste sagt dann „frei" bzw. „unbekannt".
    assert {"hgv", "road_access"} <= set(gesendet[0]["details"])


def test_die_pkw_spur_am_faehranleger_wird_gemieden_statt_gesperrt():
    """Kamenari–Lepetane: vor der Fähre sind die Spuren getrennt gemappt, die
    für Lkw mit ``motorcar=no``, die für Pkw mit ``hgv=no``. Das Profil ``car``
    darf nur auf die Pkw-Spur; war auch die gesperrt, führte die Route eines
    12-Tonners 42 km um die Bucht statt über die Fähre."""
    regeln = routing_svc._zufahrtsregeln({"max_weight_t": 12.0})
    assert {"if": "hgv == NO && road_class == SERVICE", "multiply_by": "0.1"} in regeln
    # Jede andere Straße mit Lkw-Verbot bleibt gesperrt.
    assert [r["if"] for r in regeln if r["multiply_by"] == "0" and "hgv" in r["if"]] == [
        "hgv == NO && road_class != SERVICE"
    ]


def test_die_regeln_nennen_nur_werte_die_graphhopper_kennt():
    # Hgv und RoadAccess in GraphHopper 10.2 — ein unbekannter Wert ließe jede
    # Anfrage mit „Cannot compile expression" scheitern.
    hgv = {"MISSING", "YES", "DESIGNATED", "DESTINATION", "DELIVERY", "DISCOURAGED", "AGRICULTURAL", "NO"}
    road_access = {"YES", "DESTINATION", "CUSTOMERS", "DELIVERY", "FORESTRY", "AGRICULTURAL", "PRIVATE", "OTHER", "NO"}
    for r in routing_svc._zufahrtsregeln({"max_weight_t": 12.0}):
        for teil in re.split(r"\|\||&&", r["if"]):
            name, wert = (s.strip() for s in re.split(r"[=!]=", teil))
            assert wert in {"hgv": hgv, "road_access": road_access, "road_class": {"SERVICE"}}[name], r
    assert {w.upper() for w in dv.HGV_WERTE} <= hgv
    assert {w.upper() for w in dv.ZUFAHRT_WERTE} <= road_access


@pytest.mark.parametrize("meldung", [
    "Cannot find the path details: [hgv, road_access]",
    "Cannot compile expression: 'hgv' not available",
    "Encoded value road_access not found",
])
async def test_ohne_hgv_im_graphen_wird_ohne_geroutet(monkeypatch, meldung):
    gesendet: list = []
    monkeypatch.setattr(routing_svc, "httpx", _graphhopper(
        [_Antwort(400, {"message": meldung}), _Antwort(200, _pfad({"max_weight": [[1, 2, 7.5]]}))], gesendet,
    ))
    daten = await routing_svc.calculate_route(PUNKTE, {"max_height_m": 3.5, "max_weight_t": 12.0})

    assert len(gesendet) == 2
    zweite = gesendet[1]
    assert "hgv" not in zweite["details"] and "road_access" not in zweite["details"]
    assert not any("hgv" in r["if"] or "road_access" in r["if"] for r in _regeln(zweite))
    # Höhe und Gewicht sperren weiter.
    assert {"if": "max_height < 3.5", "multiply_by": "0"} in _regeln(zweite)
    assert daten["max_weight_details"] == [[1, 2, 7.5]]
    assert daten["hgv_details"] is None and daten["road_access_details"] is None


async def test_ein_ganz_alter_graph_verliert_gewicht_und_lkw_regel_nacheinander(monkeypatch):
    gesendet: list = []
    monkeypatch.setattr(routing_svc, "httpx", _graphhopper([
        _Antwort(400, {"message": "Cannot find the path details: [max_weight, max_weight_except]"}),
        _Antwort(400, {"message": "Cannot find the path details: [hgv]"}),
        _Antwort(200, _pfad({})),
    ], gesendet))
    daten = await routing_svc.calculate_route(PUNKTE, {"max_weight_t": 12.0})
    assert len(gesendet) == 3
    assert daten["max_weight_details"] is None and daten["hgv_details"] is None


# ── Marschbefehl und Roadbook ────────────────────────────────────────────────


@pytest.fixture
def gedruckt(monkeypatch):
    texte: list[str] = []
    orig_cell, orig_multi = pdf_svc._PDF.cell, pdf_svc._PDF.multi_cell

    def _cell(self, w=None, h=None, text="", *a, **k):
        texte.append(str(text))
        return orig_cell(self, w, h, text, *a, **k)

    def _multi_cell(self, w, h=None, text="", *a, **k):
        texte.append(str(text))
        return orig_multi(self, w, h, text, *a, **k)

    monkeypatch.setattr(pdf_svc._PDF, "cell", _cell)
    monkeypatch.setattr(pdf_svc._PDF, "multi_cell", _multi_cell)
    return texte


def _drucken(eintraege, gewicht_t):
    pdf = pdf_svc._PDF()
    pdf.add_page()
    pdf_svc._durchfahrtsverbote(pdf, eintraege, gewicht_t, 180)
    bytes(pdf.output())


def test_marschbefehl_druckt_was_die_route_nicht_umfahren_konnte(gedruckt):
    _drucken(dv.verbote([[1, 3, "no"]], [[0, 1, "destination"]], COORDS, 12.0), 12.0)
    assert "Lkw-Verbot" in gedruckt
    assert "Nur Anlieger" in gedruckt
    assert any("km" in t for t in gedruckt)


def test_marschbefehl_laesst_nicht_geltende_lkw_verbote_weg(gedruckt):
    _drucken(dv.verbote([[1, 3, "no"]], [], COORDS, 3.5), 3.5)
    assert "Lkw-Verbot" not in gedruckt
    assert any("kein bekanntes Lkw-Verbot" in t for t in gedruckt)


def test_marschbefehl_ohne_fahrzeuggewicht_sagt_das(gedruckt):
    _drucken(dv.verbote([[1, 3, "no"]], [], COORDS, None), None)
    assert "Lkw-Verbot" in gedruckt
    assert any("Kein Fahrzeuggewicht erfasst" in t for t in gedruckt)


def test_roadbook_setzt_die_stelle_als_hinweiszeile():
    route = SimpleNamespace(durchfahrtsverbote=(
        dv.verbote([[1, 3, "no"]], [[0, 1, "private"]], COORDS, 12.0)
        + dv.verbote([[2, 3, "destination"]], [], COORDS, 3.5)  # gilt nicht: frei
    ))
    zeilen = roadbook_svc.hinweis_rows(route)
    assert [(z.symbol, z.text, z.stufe) for z in zeilen] == [
        ("⊘", "Privatweg", "warnung"), ("⊘", "Lkw-Verbot", "warnung"),
    ]


def test_das_symbol_steht_in_der_schrift():
    from fontTools.ttLib import TTFont

    assert ord("⊘") in TTFont(pdf_svc._FONT_REGULAR).getBestCmap()


# ── Durch die App ────────────────────────────────────────────────────────────


@pytest.fixture(autouse=True)
async def reset_db_engine():
    yield
    await engine.dispose()


@pytest.fixture
async def verband():
    """Ein 12-Tonner und ein MTW — der Lkw entscheidet."""
    marker = uuid.uuid4().hex[:8]
    async with AsyncSessionLocal() as db:
        user = User(email=f"lv-{marker}@test.invalid", hashed_password="x", is_active=True)
        db.add(user)
        await db.flush()
        org = Organization(name=f"Org {marker}", slug=f"org-{marker}", owner_id=user.id)
        db.add(org)
        await db.flush()
        db.add(UserOrganization(user_id=user.id, organization_id=org.id, role="planer"))
        convoy = Convoy(
            name=f"Sammeltour {marker}", owner_id=user.id, organization_id=org.id,
            start_point=from_shape(Point(*COORDS[0]), srid=4326),
            end_point=from_shape(Point(*COORDS[-1]), srid=4326),
        )
        lkw = Vehicle(name=f"Lkw {marker}", height_cm=340, weight_kg=12000, owner_id=user.id)
        mtw = Vehicle(name=f"MTW {marker}", height_cm=250, weight_kg=3500, owner_id=user.id)
        db.add_all([convoy, lkw, mtw])
        await db.flush()
        db.add_all([
            ConvoyVehicle(convoy_id=convoy.id, vehicle_id=mtw.id, position=0),
            ConvoyVehicle(convoy_id=convoy.id, vehicle_id=lkw.id, position=1),
        ])
        await db.commit()
        ids = SimpleNamespace(user_id=user.id, org_id=org.id, convoy_id=convoy.id, vehicle_ids=[lkw.id, mtw.id])

    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=ids.user_id, is_superadmin=False)
    app.dependency_overrides[get_token_data] = lambda: SimpleNamespace(user_id=str(ids.user_id), is_demo=False)
    yield ids
    app.dependency_overrides.clear()

    async with AsyncSessionLocal() as db:
        await db.execute(delete(Route).where(Route.convoy_id == ids.convoy_id))
        await db.execute(delete(ConvoyVehicle).where(ConvoyVehicle.convoy_id == ids.convoy_id))
        await db.execute(delete(Convoy).where(Convoy.id == ids.convoy_id))
        await db.execute(delete(Vehicle).where(Vehicle.id.in_(ids.vehicle_ids)))
        await db.execute(delete(UserOrganization).where(UserOrganization.organization_id == ids.org_id))
        await db.execute(delete(Organization).where(Organization.id == ids.org_id))
        await db.execute(delete(User).where(User.id == ids.user_id))
        await db.commit()


def _client():
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def test_berechnung_meidet_und_speichert_die_liste(verband, monkeypatch):
    gesendet: list = []
    monkeypatch.setattr(routing_svc, "httpx", _graphhopper(
        [_Antwort(200, _pfad({"hgv": [[0, 1, "yes"], [1, 2, "destination"]],
                               "road_access": [[2, 3, "destination"]]}))],
        gesendet,
    ))
    async with _client() as client:
        berechnet = await client.post(f"/api/convoys/{verband.convoy_id}/calculate-route")
        geladen = await client.get(f"/api/convoys/{verband.convoy_id}/route")

    assert berechnet.status_code == 200, berechnet.text
    assert {"if": "hgv == NO && road_class != SERVICE", "multiply_by": "0"} in _regeln(gesendet[0])
    liste = berechnet.json()["durchfahrtsverbote"]
    assert [(e["km"], e["art"], e["wert"], e["stufe"]) for e in liste] == [
        (KM[1], "lkw", "destination", "betroffen"), (KM[2], "zufahrt", "destination", "betroffen"),
    ]
    assert geladen.json()["durchfahrtsverbote"] == liste


async def test_alter_graph_heisst_nicht_ermittelt(verband, monkeypatch):
    monkeypatch.setattr(routing_svc, "httpx", _graphhopper(
        [_Antwort(400, {"message": "Cannot find the path details: [hgv, road_access]"}), _Antwort(200, _pfad({}))],
        [],
    ))
    async with _client() as client:
        berechnet = await client.post(f"/api/convoys/{verband.convoy_id}/calculate-route")
    assert berechnet.status_code == 200, berechnet.text
    assert berechnet.json()["durchfahrtsverbote"] is None


async def test_ohne_verbindung_nennt_die_meldung_das_lkw_verbot(verband, monkeypatch):
    monkeypatch.setattr(routing_svc, "httpx", _graphhopper(
        [_Antwort(400, {"message": "Connection between locations not found"})], [],
    ))
    async with _client() as client:
        antwort = await client.post(f"/api/convoys/{verband.convoy_id}/calculate-route")
    assert antwort.status_code == 422
    assert "Lkw-Verbot" in antwort.json()["detail"]
