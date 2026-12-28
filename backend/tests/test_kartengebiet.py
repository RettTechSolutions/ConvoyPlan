"""Kartengebiet je Organisation: geplant wird nur in freigeschalteten Ländern.

Die Zusagen:

- Auf dem Hosting-Server gilt ohne Entscheidung Deutschland, auch für
  bestehende Organisationen; selbst gehostet die ganze Region. Demo hat alles.
- Streng: Liegt ein Punkt (Start, Ziel, Wegpunkt) außerhalb, antwortet die
  Berechnung 422 und nennt ihn; liegen alle drin, bekommt GraphHopper das
  Gebiet als Fläche mit Priorität 0 außerhalb — die Route verlässt es nicht.
- Schon das Setzen eines Wegpunkts außerhalb wird abgewiesen.
- Ist ein Umriss weder gespeichert noch bei Geofabrik zu holen, rechnet die
  Berechnung nicht (503), das Setzen lässt durch.
- Freischalten darf nur der Superadmin, und nur Länder aus der Auswahl.

Zuerst die Regeln ohne Datenbank, danach der Weg durch die App.
"""
import uuid
from types import SimpleNamespace

import pytest
from geoalchemy2.shape import from_shape
from shapely.geometry import Point, box, shape
from sqlalchemy import delete

from app.config import settings
from app.database import AsyncSessionLocal
from app.models.convoy import Convoy
from app.models.kartengebiet import KartengebietUmriss, OrganizationKartengebiet
from app.models.organization import Organization
from app.models.user import User
from app.models.waypoint import Waypoint
from app.services import betriebsart, geofabrik
from app.services import kartengebiet as kg
from app.services import routing as routing_svc
from tests.aktionsseite_fixtures import (  # noqa: F401 — Fixtures, per Import aktiviert
    _token,
    aktion,
    client,
    h,
    reset_db_engine,
)

# Ein grobes Rechteck um Deutschland; genügt, um drinnen und draußen zu trennen.
DEUTSCHLAND = box(5.9, 47.3, 15.0, 55.0)
OESTERREICH = box(9.5, 46.4, 17.2, 49.0)
MUENCHEN = (48.14, 11.58)
HAMBURG = (53.55, 9.99)
TIRANA = (41.33, 19.82)


def _geo(g) -> dict:
    return shape(g).__geo_interface__


# ── Regel ────────────────────────────────────────────────────────────────


def test_standard_haengt_an_der_betriebsart():
    assert kg.standard(betriebsart.HOSTING) == ("europe/germany",)
    assert kg.standard(betriebsart.SELFHOST) is None


@pytest.mark.parametrize("art", [betriebsart.SELFHOST, betriebsart.HOSTING])
def test_entscheidung_schlaegt_standard(art):
    assert kg.gilt(kg.Entscheidung(("europe/italy", "europe/austria")), art=art) == (
        "europe/austria",
        "europe/italy",
    )
    # Ausdrücklich die ganze Region ist nicht dasselbe wie keine Entscheidung.
    assert kg.gilt(kg.Entscheidung(None), art=art) is None


def test_demo_hat_die_ganze_region():
    assert kg.gilt(None, demo=True, art=betriebsart.HOSTING) is None
    assert kg.gilt(kg.Entscheidung(("europe/germany",)), demo=True) is None


def _feature(id_, parent, codes, geom, pfad=None):
    props = {"id": id_, "name": id_.title(), "urls": {
        "pbf": f"https://download.geofabrik.de/{pfad or id_}/{id_}-latest.osm.pbf"
    }}
    if parent:
        props["parent"] = parent
    if codes is not None:
        props["iso3166-1:alpha2"] = codes
    return {"type": "Feature", "properties": props, "geometry": _geo(geom)}


def test_laender_sind_kinder_eines_kontinents_ohne_zusammenfassungen():
    features = [
        _feature("europe", None, None, box(-10, 35, 30, 70), "europe"),
        _feature("germany", "europe", ["DE"], DEUTSCHLAND, "europe/germany"),
        _feature("austria", "europe", ["AT"], OESTERREICH, "europe/austria"),
        _feature("dach", "europe", ["DE", "AT", "CH"], box(5, 45, 17, 55), "europe/dach"),
        _feature("switzerland", "europe", ["CH"], box(6, 45.8, 10.5, 47.8), "europe/switzerland"),
        _feature("bayern", "germany", None, box(9, 47, 14, 50), "europe/germany/bayern"),
        # Mehrere Codes, aber keiner einzeln: ein Land.
        _feature("cyprus-north", "europe", ["CY", "XC"], box(32, 34.5, 34.6, 35.7), "europe/cyprus-north"),
    ]
    laender = kg.laender_im_index(features, geofabrik.path_from_pbf_url)
    pfade = {land.pfad for land in laender}
    assert pfade == {"europe/germany", "europe/austria", "europe/switzerland", "europe/cyprus-north"}
    assert {land.name for land in laender} >= {"Deutschland", "Österreich", "Schweiz"}


def test_auswaehlbar_ist_nur_was_in_der_region_liegt():
    laender = [
        kg.Land("europe/germany", "Deutschland", _geo(DEUTSCHLAND)),
        kg.Land("europe/austria", "Österreich", _geo(OESTERREICH)),
        # Ragt nur mit einem schmalen Streifen herein.
        kg.Land("europe/poland", "Polen", _geo(box(14.9, 49, 24, 55))),
        kg.Land("europe/italy", "Italien", _geo(box(6.6, 36.6, 18.5, 47.1))),
    ]
    region = [_geo(DEUTSCHLAND), _geo(OESTERREICH)]
    assert [land.pfad for land in kg.auswaehlbar(laender, region)] == [
        "europe/germany", "europe/austria",
    ]


def test_gebiet_enthaelt_was_drin_liegt_und_etwas_puffer():
    g = kg.gebiet_bauen(("europe/germany",), {"europe/germany": ("Deutschland", _geo(DEUTSCHLAND))})
    assert g.enthaelt(*MUENCHEN)
    assert g.enthaelt(*HAMBURG)
    assert not g.enthaelt(*TIRANA)
    # Knapp jenseits der (vereinfachten) Grenze zählt noch: ~500 m.
    assert g.enthaelt(47.3 - 0.005, 11.0)
    assert not g.enthaelt(47.3 - 0.05, 11.0)
    assert g.namen_text() == "Deutschland"


def test_routingflaeche_umschliesst_alles_was_die_pruefung_besteht():
    """Sonst bestünde ein Punkt die Prüfung, und GraphHopper fände ihn trotzdem
    außerhalb der Fläche — keine Route ohne erkennbaren Grund."""
    zackig = Point(10, 50).buffer(3, quad_segs=64)
    g = kg.gebiet_bauen(("x/y",), {"x/y": ("Y", _geo(zackig))})
    geprueft = zackig.buffer(kg.PRUEF_PUFFER)
    [polygon] = g.routing
    assert polygon["type"] == "Polygon"
    assert shape(polygon).contains(geprueft)


def test_inseln_werden_einzelne_flaechen():
    """Ein Polygon je Teil statt eines MultiPolygons: das nimmt GraphHopper in
    ``areas`` in jeder Fassung an."""
    festland_und_insel = DEUTSCHLAND.union(box(7.8, 54.1, 7.95, 54.25).buffer(0)).union(box(0, 0, 1, 1))
    g = kg.gebiet_bauen(("x/y",), {"x/y": ("Y", _geo(festland_und_insel))})
    assert len(g.routing) == 2
    assert {p["type"] for p in g.routing} == {"Polygon"}
    assert g.enthaelt(0.5, 0.5)


def test_fehlender_umriss_ist_unbekannt():
    with pytest.raises(kg.KartengebietUnbekannt):
        kg.gebiet_bauen(("europe/germany",), {})


def test_payload_sperrt_ausserhalb_des_gebiets():
    gebiet = [_geo(DEUTSCHLAND)]
    ohne = routing_svc._payload([{"lat": 1, "lon": 2}] * 2, None, "schnell", True)
    assert "areas" not in ohne.get("custom_model", {})
    mit = routing_svc._payload([{"lat": 1, "lon": 2}] * 2, None, "schnell", True, gebiet=gebiet)
    cm = mit["custom_model"]
    [flaeche] = cm["areas"]["features"]
    assert flaeche["id"] == kg.AREA_ID
    assert flaeche["geometry"] == gebiet[0]
    assert cm["priority"][0] == {"if": f"!in_{kg.AREA_ID}", "multiply_by": "0"}
    # Priorität 0 hebt Gewichte nur an — verträgt sich mit den Landmarks.
    assert mit.get("lm.disable") is None


def test_payload_mit_inseln_sperrt_nur_was_in_keiner_flaeche_liegt():
    gebiet = [_geo(DEUTSCHLAND), _geo(box(7.8, 54.1, 7.95, 54.25))]
    cm = routing_svc._payload([{"lat": 1, "lon": 2}] * 2, None, "schnell", True, gebiet=gebiet)["custom_model"]
    assert [f["id"] for f in cm["areas"]["features"]] == ["kartengebiet_0", "kartengebiet_1"]
    assert cm["priority"][0] == {
        "if": "!in_kartengebiet_0 && !in_kartengebiet_1", "multiply_by": "0",
    }


# ── Durch die App ────────────────────────────────────────────────────────


@pytest.fixture
def hosting(monkeypatch):
    monkeypatch.setattr(settings, "instance_mode", "hosting")


@pytest.fixture
async def umrisse():
    """Deutschland und Österreich als abgelegte Umrisse."""
    async with AsyncSessionLocal() as db:
        await db.execute(
            delete(KartengebietUmriss).where(
                KartengebietUmriss.pfad.in_(["europe/germany", "europe/austria"])
            )
        )
        db.add_all([
            KartengebietUmriss(pfad="europe/germany", name="Deutschland", geometrie=_geo(DEUTSCHLAND)),
            KartengebietUmriss(pfad="europe/austria", name="Österreich", geometrie=_geo(OESTERREICH)),
        ])
        await db.commit()
    kg.vergessen()
    yield
    async with AsyncSessionLocal() as db:
        await db.execute(
            delete(KartengebietUmriss).where(
                KartengebietUmriss.pfad.in_(["europe/germany", "europe/austria"])
            )
        )
        await db.commit()
    kg.vergessen()


@pytest.fixture
async def chef():
    async with AsyncSessionLocal() as db:
        u = User(email=f"kg-su-{uuid.uuid4().hex[:8]}@test.invalid", hashed_password="x", is_superadmin=True)
        db.add(u)
        await db.commit()
        token = _token(u.id, u.token_version, is_superadmin=True)
        uid = u.id
    yield token
    async with AsyncSessionLocal() as db:
        await db.execute(delete(User).where(User.id == uid))
        await db.commit()


@pytest.fixture
async def org(aktion):
    """Die Organisation aus ``aktion``, danach ohne Wegpunkte und Entscheidung."""
    yield aktion
    async with AsyncSessionLocal() as db:
        await db.execute(delete(Waypoint).where(Waypoint.convoy_id == aktion.convoy_id))
        await db.execute(
            delete(OrganizationKartengebiet).where(OrganizationKartengebiet.organization_id == aktion.org_id)
        )
        await db.commit()


async def _strecke(aktion, start, ziel) -> None:
    async with AsyncSessionLocal() as db:
        convoy = await db.get(Convoy, aktion.convoy_id)
        convoy.start_point = from_shape(Point(start[1], start[0]), srid=4326)
        convoy.end_point = from_shape(Point(ziel[1], ziel[0]), srid=4326)
        await db.commit()


@pytest.fixture
def graphhopper(monkeypatch):
    """Nimmt jede Anfrage entgegen und findet keine Verbindung — genug, um den
    Payload zu sehen und die Meldung zu prüfen, ohne eine Route nachzubauen."""
    gesendet: list[dict] = []

    class _Antwort:
        status_code = 400
        is_success = False
        text = "Connection between locations not found"

        def json(self):
            return {"message": self.text}

    class _Client:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, json):
            gesendet.append(json)
            return _Antwort()

    monkeypatch.setattr(routing_svc, "httpx", SimpleNamespace(AsyncClient=_Client))
    return gesendet


async def _berechnen(client, aktion):
    return await client.post(f"/api/convoys/{aktion.convoy_id}/calculate-route", headers=h(aktion.admin))


async def test_selbst_gehostet_ist_nichts_gesperrt(org, client, graphhopper):
    aktion = org
    await _strecke(aktion, MUENCHEN, TIRANA)
    r = await _berechnen(client, aktion)
    assert r.status_code == 422
    assert "Kartengebiet" not in r.json()["detail"]
    assert "areas" not in graphhopper[0].get("custom_model", {})
    stand = (await client.get("/api/org/kartengebiet", headers=h(aktion.fahrer))).json()
    assert stand == {"laender": None, "entschieden": False, "umriss": None}


async def test_hosting_bestand_ist_auf_deutschland_beschraenkt(org, client, hosting, umrisse, graphhopper):
    aktion = org
    await _strecke(aktion, MUENCHEN, TIRANA)
    r = await _berechnen(client, aktion)
    assert r.status_code == 422
    assert "Das Ziel liegt außerhalb des Kartengebiets" in r.json()["detail"]
    assert "Deutschland" in r.json()["detail"]
    # GraphHopper wurde gar nicht erst gefragt.
    assert graphhopper == []


async def test_hosting_innerhalb_rechnet_mit_sperrflaeche(org, client, hosting, umrisse, graphhopper):
    aktion = org
    await _strecke(aktion, MUENCHEN, HAMBURG)
    r = await _berechnen(client, aktion)
    # Keine Verbindung (gestellt) — die Meldung nennt das Kartengebiet als Grund.
    assert r.status_code == 422
    assert "Kartengebiet der Organisation (Deutschland)" in r.json()["detail"]
    cm = graphhopper[0]["custom_model"]
    assert cm["priority"][0] == {"if": "!in_kartengebiet", "multiply_by": "0"}
    [flaeche] = cm["areas"]["features"]
    assert flaeche["geometry"]["type"] == "Polygon"
    assert shape(flaeche["geometry"]).contains(Point(MUENCHEN[1], MUENCHEN[0]))


async def test_wegpunkt_ausserhalb_wird_genannt(org, client, hosting, umrisse, graphhopper):
    aktion = org
    await _strecke(aktion, MUENCHEN, HAMBURG)
    async with AsyncSessionLocal() as db:
        db.add(Waypoint(
            convoy_id=aktion.convoy_id, name="Wien", order_index=0,
            location=from_shape(Point(16.37, 48.21), srid=4326),
        ))
        await db.commit()
    r = await _berechnen(client, aktion)
    assert r.status_code == 422
    assert "Wegpunkt „Wien“ liegt außerhalb" in r.json()["detail"]


async def test_wegpunkt_setzen_ausserhalb_wird_abgewiesen(org, client, hosting, umrisse):
    aktion = org
    pfad = f"/api/convoys/{aktion.convoy_id}/waypoints"
    r = await client.post(pfad, json={"name": "Tirana", "lat": TIRANA[0], "lon": TIRANA[1]}, headers=h(aktion.admin))
    assert r.status_code == 422
    assert "Wegpunkt „Tirana“" in r.json()["detail"]
    r = await client.post(pfad, json={"name": "Hamburg", "lat": HAMBURG[0], "lon": HAMBURG[1]}, headers=h(aktion.admin))
    assert r.status_code == 201, r.text
    wp = r.json()["id"]
    r = await client.put(f"{pfad}/{wp}", json={"lat": TIRANA[0], "lon": TIRANA[1]}, headers=h(aktion.admin))
    assert r.status_code == 422
    # Nur umbenennen geht immer.
    r = await client.put(f"{pfad}/{wp}", json={"name": "HH"}, headers=h(aktion.admin))
    assert r.status_code == 200


async def test_ziel_setzen_ausserhalb_wird_abgewiesen(org, client, hosting, umrisse):
    aktion = org
    r = await client.put(
        f"/api/convoys/{aktion.convoy_id}",
        json={"end_point": {"lat": TIRANA[0], "lon": TIRANA[1]}},
        headers=h(aktion.admin),
    )
    assert r.status_code == 422
    assert "Das Ziel liegt" in r.json()["detail"]


async def test_demo_hat_die_ganze_region(org, client, hosting, umrisse, graphhopper):
    aktion = org
    async with AsyncSessionLocal() as db:
        (await db.get(Organization, aktion.org_id)).is_demo = True
        await db.commit()
    await _strecke(aktion, MUENCHEN, TIRANA)
    await _berechnen(client, aktion)
    assert "areas" not in graphhopper[0].get("custom_model", {})


async def test_superadmin_schaltet_frei(org, client, chef, hosting, umrisse, graphhopper):
    aktion = org
    url = f"/api/admin/kartengebiete/organizations/{aktion.org_id}"
    r = await client.put(url, json={"laender": ["europe/germany", "europe/austria"]}, headers=h(chef))
    assert r.status_code == 200, r.text
    assert [(land["pfad"], land["name"]) for land in r.json()["laender"]] == [
        ("europe/austria", "Österreich"), ("europe/germany", "Deutschland"),
    ]
    assert r.json()["entschieden"] is True

    stand = (await client.get("/api/org/kartengebiet", headers=h(aktion.fahrer))).json()
    assert {land["pfad"] for land in stand["laender"]} == {"europe/austria", "europe/germany"}
    assert stand["umriss"]["geometry"]["type"] == "MultiPolygon"

    # Wien liegt jetzt drin.
    await _strecke(aktion, MUENCHEN, (48.21, 16.37))
    r = await _berechnen(client, aktion)
    assert "außerhalb" not in r.json()["detail"]

    # Ganze Region: keine Fläche mehr.
    r = await client.put(url, json={"laender": None}, headers=h(chef))
    assert r.json()["laender"] is None
    await _strecke(aktion, MUENCHEN, TIRANA)
    graphhopper.clear()
    await _berechnen(client, aktion)
    assert "areas" not in graphhopper[0].get("custom_model", {})

    # Zurück auf den Standard.
    r = await client.put(url, json={"standard": True}, headers=h(chef))
    assert r.json()["entschieden"] is False
    assert [land["pfad"] for land in r.json()["laender"]] == ["europe/germany"]

    liste = (await client.get("/api/admin/kartengebiete/organizations", headers=h(chef))).json()
    zeile = next(z for z in liste if z["organization_id"] == str(aktion.org_id))
    assert [land["pfad"] for land in zeile["laender"]] == ["europe/germany"]


async def test_nicht_jedes_land_und_nicht_keins(org, client, chef, umrisse, hosting):
    aktion = org
    url = f"/api/admin/kartengebiete/organizations/{aktion.org_id}"
    r = await client.put(url, json={"laender": ["europe/atlantis"]}, headers=h(chef))
    assert r.status_code == 422
    r = await client.put(url, json={"laender": []}, headers=h(chef))
    assert r.status_code == 422


async def test_nur_der_superadmin(org, client, hosting):
    aktion = org
    url = f"/api/admin/kartengebiete/organizations/{aktion.org_id}"
    r = await client.put(url, json={"laender": None}, headers=h(aktion.admin))
    assert r.status_code in (401, 403)


async def test_ohne_umriss_rechnet_nichts_aber_setzen_geht(org, client, hosting, graphhopper, monkeypatch):
    aktion = org
    async with AsyncSessionLocal() as db:
        await db.execute(delete(KartengebietUmriss).where(KartengebietUmriss.pfad == "europe/germany"))
        await db.commit()
    kg.vergessen()

    async def weg(pfade):
        raise ConnectionError("Geofabrik-Index ist gerade nicht abrufbar")

    monkeypatch.setattr(geofabrik, "region_outlines", weg)
    await _strecke(aktion, MUENCHEN, HAMBURG)
    r = await _berechnen(client, aktion)
    assert r.status_code == 503
    assert graphhopper == []
    r = await client.post(
        f"/api/convoys/{aktion.convoy_id}/waypoints",
        json={"name": "Tirana", "lat": TIRANA[0], "lon": TIRANA[1]},
        headers=h(aktion.admin),
    )
    assert r.status_code == 201


async def test_fehlender_umriss_wird_nachgeladen_und_abgelegt(org, client, hosting, graphhopper, monkeypatch):
    aktion = org
    async with AsyncSessionLocal() as db:
        await db.execute(delete(KartengebietUmriss).where(KartengebietUmriss.pfad == "europe/germany"))
        await db.commit()
    kg.vergessen()

    async def index(pfade):
        return {"europe/germany": _geo(DEUTSCHLAND)}

    async def regionen():
        return []

    monkeypatch.setattr(geofabrik, "region_outlines", index)
    monkeypatch.setattr(geofabrik, "list_regions", regionen)
    await _strecke(aktion, MUENCHEN, TIRANA)
    r = await _berechnen(client, aktion)
    assert r.status_code == 422
    assert "Deutschland" in r.json()["detail"]
    async with AsyncSessionLocal() as db:
        zeile = await db.get(KartengebietUmriss, "europe/germany")
        assert zeile is not None and zeile.name == "Deutschland"
        await db.delete(zeile)
        await db.commit()
    kg.vergessen()


async def test_auswahl_aus_dem_index(client, chef, monkeypatch, hosting):
    features = [
        _feature("europe", None, None, box(-10, 35, 30, 70), "europe"),
        _feature("germany", "europe", ["DE"], DEUTSCHLAND, "europe/germany"),
        _feature("austria", "europe", ["AT"], OESTERREICH, "europe/austria"),
        _feature("dach", "europe", ["DE", "AT", "CH"], box(5, 45, 17.5, 55.5), "europe/dach"),
        _feature("switzerland", "europe", ["CH"], box(6, 45.8, 10.5, 47.8), "europe/switzerland"),
        _feature("spain", "europe", ["ES"], box(-9, 36, 3, 43.8), "europe/spain"),
    ]

    async def index():
        return features

    from app.api.routes import region

    monkeypatch.setattr(geofabrik, "index_features", index)
    monkeypatch.setattr(region, "_active_region_paths", lambda: ["europe/dach"])
    try:
        r = await client.get("/api/admin/kartengebiete/auswahl", headers=h(chef))
        assert r.status_code == 200, r.text
        assert {land["pfad"] for land in r.json()["laender"]} == {
            "europe/germany", "europe/austria", "europe/switzerland",
        }
        async with AsyncSessionLocal() as db:
            assert await db.get(KartengebietUmriss, "europe/austria") is not None
    finally:
        async with AsyncSessionLocal() as db:
            await db.execute(
                delete(KartengebietUmriss).where(
                    KartengebietUmriss.pfad.in_(["europe/germany", "europe/austria", "europe/switzerland"])
                )
            )
            await db.commit()
        kg.vergessen()


# ── Adresssuche ──────────────────────────────────────────────────────────


@pytest.fixture
def anbieter(monkeypatch):
    """Adresssuche ohne Netz: München, Tirana, Hamburg — in dieser Reihenfolge."""
    from app.services import geocoding as geo_svc

    angefragt: list[int] = []

    async def suche(q, here_key, limit=6):
        angefragt.append(limit)
        return {"provider": "photon", "results": [
            {"lat": MUENCHEN[0], "lon": MUENCHEN[1], "primary": "München", "secondary": ""},
            {"lat": TIRANA[0], "lon": TIRANA[1], "primary": "Tirana", "secondary": "Albanien"},
            {"lat": HAMBURG[0], "lon": HAMBURG[1], "primary": "Hamburg", "secondary": ""},
        ]}

    monkeypatch.setattr(geo_svc, "search", suche)
    return angefragt


async def test_adresssuche_blendet_treffer_ausserhalb_aus(org, client, hosting, umrisse, anbieter):
    r = await client.get("/api/geocode/search", params={"q": "stadt", "limit": 2}, headers=h(org.admin))
    assert r.status_code == 200, r.text
    daten = r.json()
    assert [t["primary"] for t in daten["results"]] == ["München", "Hamburg"]
    assert daten["ausgeblendet"] == 1
    assert daten["kartengebiet"] == "Deutschland"
    # Beim Anbieter mehr angefragt, damit nach dem Filtern genug übrig bleiben.
    assert anbieter == [4]


async def test_adresssuche_ohne_beschraenkung_filtert_nicht(org, client, anbieter):
    r = await client.get("/api/geocode/search", params={"q": "stadt", "limit": 6}, headers=h(org.admin))
    daten = r.json()
    assert [t["primary"] for t in daten["results"]] == ["München", "Tirana", "Hamburg"]
    assert daten["ausgeblendet"] == 0
    assert daten["kartengebiet"] is None
    assert anbieter == [6]


async def test_adresssuche_ohne_umriss_filtert_nicht(org, client, hosting, anbieter, monkeypatch):
    async with AsyncSessionLocal() as db:
        await db.execute(delete(KartengebietUmriss).where(KartengebietUmriss.pfad == "europe/germany"))
        await db.commit()
    kg.vergessen()

    async def weg(pfade):
        raise ConnectionError("Geofabrik-Index ist gerade nicht abrufbar")

    monkeypatch.setattr(geofabrik, "region_outlines", weg)
    r = await client.get("/api/geocode/search", params={"q": "stadt"}, headers=h(org.admin))
    assert r.status_code == 200
    assert len(r.json()["results"]) == 3


async def test_koordinate_in_der_adresssuche(org, client, hosting, umrisse, monkeypatch):
    """Ohne Anbieter und ohne HERE-Budget; das Kartengebiet gilt trotzdem."""
    from app.services import geocoding as geo_svc

    async def verboten(*a, **k):
        raise AssertionError("kein HERE-Budget für eine Koordinate")

    async def key(db):
        return "key"

    monkeypatch.setattr(geo_svc, "resolve_here_key", key)
    monkeypatch.setattr(geo_svc, "reserve_here_quota", verboten)

    async def fragen(punkt):
        r = await client.get(
            "/api/geocode/search", params={"q": f"{punkt[0]}, {punkt[1]}"}, headers=h(org.admin),
        )
        assert r.status_code == 200, r.text
        return r.json()

    drin = await fragen(MUENCHEN)
    assert drin["provider"] == "koordinate"
    assert [(t["lat"], t["lon"]) for t in drin["results"]] == [MUENCHEN]
    assert drin["ausgeblendet"] == 0

    draussen = await fragen(TIRANA)
    assert draussen["results"] == []
    assert draussen["ausgeblendet"] == 1


# ── Leitstellen-Liste ────────────────────────────────────────────────────


@pytest.fixture
async def leitstellen(org):
    """Globale Leitstellen drinnen, draußen und knapp über der Grenze, dazu eine
    eigene im Ausland und eine globale ohne Gebiet."""
    from app.models.leitstelle import Leitstelle

    marker = uuid.uuid4().hex[:6]
    zeilen = {
        "muenchen": Leitstelle(name=f"ILS München {marker}", anrufgruppe="1",
                               geometry=from_shape(box(11.3, 48.0, 11.8, 48.3), srid=4326)),
        "tirana": Leitstelle(name=f"Tirana {marker}", anrufgruppe="2",
                             geometry=from_shape(box(19.6, 41.2, 20.0, 41.5), srid=4326)),
        # Ragt nur mit gut 9 % seiner Fläche ins Gebiet (DEUTSCHLAND endet bei 15,0° O).
        "grenze": Leitstelle(name=f"Grenzland {marker}", anrufgruppe="3",
                             geometry=from_shape(box(14.9, 48.0, 16.0, 49.0), srid=4326)),
        "ohne": Leitstelle(name=f"Ohne Gebiet {marker}", anrufgruppe="4"),
        "eigen": Leitstelle(name=f"Eigene in Tirana {marker}", anrufgruppe="5", org_id=org.org_id,
                            status="local",
                            geometry=from_shape(box(19.6, 41.2, 20.0, 41.5), srid=4326)),
    }
    async with AsyncSessionLocal() as db:
        db.add_all(zeilen.values())
        await db.commit()
        namen = {k: v.name for k, v in zeilen.items()}
        ids = [v.id for v in zeilen.values()]
    yield namen
    async with AsyncSessionLocal() as db:
        await db.execute(delete(Leitstelle).where(Leitstelle.id.in_(ids)))
        await db.commit()


async def _sichtbare(client, org, pfad="/api/org/leitstellen/") -> set[str]:
    r = await client.get(pfad, headers=h(org.admin))
    assert r.status_code == 200, r.text
    daten = r.json()
    if isinstance(daten, dict):  # GeoJSON
        return {f["properties"]["name"] for f in daten["features"]}
    return {z["name"] for z in daten}


async def test_leitstellen_liste_zeigt_nur_das_kartengebiet(org, client, hosting, umrisse, leitstellen):
    sichtbar = await _sichtbare(client, org)
    assert leitstellen["muenchen"] in sichtbar
    assert leitstellen["tirana"] not in sichtbar
    # Berührt das Gebiet, liegt aber überwiegend draußen.
    assert leitstellen["grenze"] not in sichtbar
    # Ohne Gebiet lässt sich nichts sagen; die eigene hat die Organisation bewusst angelegt.
    assert leitstellen["ohne"] in sichtbar
    assert leitstellen["eigen"] in sichtbar


async def test_leitstellen_karte_zeigt_nur_das_kartengebiet(org, client, hosting, umrisse, leitstellen):
    sichtbar = await _sichtbare(client, org, "/api/org/leitstellen/geojson")
    assert leitstellen["muenchen"] in sichtbar
    assert leitstellen["eigen"] in sichtbar
    assert leitstellen["tirana"] not in sichtbar
    assert leitstellen["grenze"] not in sichtbar


async def test_leitstellen_ohne_beschraenkung_alle(org, client, leitstellen):
    sichtbar = await _sichtbare(client, org)
    assert set(leitstellen.values()) <= sichtbar


async def test_leitstellen_freigeschaltetes_land_kommt_dazu(org, client, chef, hosting, umrisse, leitstellen):
    # Österreich (9,5–17,2° O) deckt das Grenzland ganz ab.
    r = await client.put(
        f"/api/admin/kartengebiete/organizations/{org.org_id}",
        json={"laender": ["europe/germany", "europe/austria"]}, headers=h(chef),
    )
    assert r.status_code == 200
    sichtbar = await _sichtbare(client, org)
    assert leitstellen["grenze"] in sichtbar
    assert leitstellen["tirana"] not in sichtbar


async def test_leitstellen_ohne_umriss_ungefiltert(org, client, hosting, leitstellen, monkeypatch):
    async with AsyncSessionLocal() as db:
        await db.execute(delete(KartengebietUmriss).where(KartengebietUmriss.pfad == "europe/germany"))
        await db.commit()
    kg.vergessen()

    async def weg(pfade):
        raise ConnectionError("Geofabrik-Index ist gerade nicht abrufbar")

    monkeypatch.setattr(geofabrik, "region_outlines", weg)
    assert set(leitstellen.values()) <= await _sichtbare(client, org)
