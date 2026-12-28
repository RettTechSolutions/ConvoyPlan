"""Fahrplan der Fähre eintragen und sehen, wer an Bord ist — durch die App."""
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from geoalchemy2.shape import from_shape
from shapely.geometry import LineString, Point
from sqlalchemy import delete, select

from app.database import AsyncSessionLocal
from app.models.convoy import Convoy, ConvoyVehicle
from app.models.route import Route
from app.models.share_link import ConvoyShareLink
from app.models.vehicle_position import VehiclePosition
from app.models.waypoint import Waypoint
from app.services import share_links
from app.services import ueberfahrt as svc
from tests.aktionsseite_fixtures import aktion, client, h, reset_db_engine  # noqa: F401
from tests.test_ueberfahrt import COORDS, _faehre

H = timedelta(hours=1)


def ortszeit(t: datetime) -> str:
    return t.astimezone(svc.ORTSZEIT).replace(tzinfo=None).isoformat(timespec="seconds")


@pytest.fixture
async def see(aktion):  # noqa: F811
    async with AsyncSessionLocal() as db:
        db.add(Route(convoy_id=aktion.convoy_id, geometry=from_shape(LineString(COORDS), srid=4326),
                     distance_m=286_000, duration_s=12 * 3600, faehren=[_faehre()]))
        await db.commit()
    yield aktion
    async with AsyncSessionLocal() as db:
        await db.execute(delete(VehiclePosition).where(VehiclePosition.convoy_id == aktion.convoy_id))
        await db.commit()


async def _position(aktion, fahrzeug, t, lon):  # noqa: F811
    async with AsyncSessionLocal() as db:
        await db.merge(VehiclePosition(convoy_id=aktion.convoy_id, vehicle_id=fahrzeug, lat=50.0, lon=lon,
                                       speed_kmh=20, recorded_at=t))
        await db.commit()


def _url(a, fahrzeug=None):
    return f"/api/convoys/{a.convoy_id}/" + (f"vehicles/{fahrzeug}/ueberfahrt" if fahrzeug else "ueberfahrten")


async def _eintragen(client, a, **felder):  # noqa: F811
    return await client.put(_url(a), json=[{"nr": 0, **felder}], headers=h(a.admin))


async def test_fahrplan_eintragen_und_an_bord_sehen(see, client):  # noqa: F811
    jetzt = datetime.now(timezone.utc)
    await _position(see, see.spitze, jetzt - 3 * H, 1.0)
    await _position(see, see.schluss, jetzt - timedelta(minutes=1), 0.5)
    r = await _eintragen(client, see, name="  Bari–Durrës ", schiff="", mmsi="247000001",
                         ab=ortszeit(jetzt - 2 * H), an=ortszeit(jetzt + 6 * H))
    assert r.status_code == 200, r.text
    d = r.json()
    [ue] = d["ueberfahrten"]
    assert (ue["name"], ue["schiff"], ue["mmsi"], ue["ab_quelle"]) == ("Bari–Durrës", None, "247000001", "eingetragen")
    assert ue["dauer_s"] == 8 * 3600 and ue["linie"][0] == [1.0, 50.0]
    # Nur die Spitze: Der Schluss fährt noch auf den Hafen zu.
    [f] = d["fahrzeuge"]
    assert f["vehicle_id"] == str(see.spitze) and f["geschaetzt"] and f["quelle"] == "automatisch"
    assert abs(datetime.fromisoformat(f["an"]) - (jetzt + 6 * H)) < timedelta(seconds=2)
    # Die gespeicherte Position bleibt die echte.
    async with AsyncSessionLocal() as db:
        p = await db.get(VehiclePosition, (see.convoy_id, see.spitze))
        assert p.lon == 1.0


async def test_von_hand_und_zurueck_auf_automatisch(see, client):  # noqa: F811
    jetzt = datetime.now(timezone.utc)
    await _position(see, see.spitze, jetzt - 3 * H, 1.0)
    await _eintragen(client, see, ab=ortszeit(jetzt - 2 * H))

    r = await client.put(_url(see, see.spitze), json={"nr": 0, "an_bord": False}, headers=h(see.admin))
    assert r.json()["fahrzeuge"] == [] and r.json()["von_hand"] == {str(see.spitze): False}
    r = await client.put(_url(see, see.spitze), json={"an_bord": None}, headers=h(see.admin))
    assert len(r.json()["fahrzeuge"]) == 1 and r.json()["von_hand"] == {}
    r = await client.put(_url(see, see.schluss), headers=h(see.admin),
                         json={"nr": 0, "an_bord": True, "ab": ortszeit(jetzt - H)})
    f = {x["vehicle_id"]: x for x in r.json()["fahrzeuge"]}[str(see.schluss)]
    assert f["quelle"] == "manuell" and abs(datetime.fromisoformat(f["ab"]) - (jetzt - H)) < timedelta(seconds=2)


async def test_ohne_eintrag_gilt_der_zeitplan(see, client):  # noqa: F811
    async with AsyncSessionLocal() as db:
        (await db.get(Convoy, see.convoy_id)).start_time = datetime(2026, 12, 28, 18, 0)
        await db.commit()
    [ue] = (await client.get(_url(see), headers=h(see.admin))).json()["ueberfahrten"]
    # 12 h Reise, davon 8 h auf See: je 2 h Land davor und danach.
    ab = datetime.fromisoformat(ue["ab"]).astimezone(svc.ORTSZEIT).replace(tzinfo=None)
    assert ue["ab_quelle"] == "zeitplan" and abs(ab - datetime(2026, 12, 28, 20, 0)) < timedelta(minutes=2)
    assert ue["ab_eingetragen"] is None


@pytest.mark.parametrize("lon", [0.999, 1.002])
async def test_halt_am_hafen_zaehlt_zur_abfahrt(see, client, lon):  # noqa: F811
    # Die Lage am Anleger trifft den Anfang der Fährlinie nie genau.
    async with AsyncSessionLocal() as db:
        (await db.get(Convoy, see.convoy_id)).start_time = datetime(2026, 12, 28, 18, 0)
        db.add(Waypoint(convoy_id=see.convoy_id, name="Hafen", type="stop", hold_duration_min=120, order_index=0,
                        location=from_shape(Point(lon, 50.0), srid=4326)))
        await db.commit()
    [ue] = (await client.get(_url(see), headers=h(see.admin))).json()["ueberfahrten"]
    ab = datetime.fromisoformat(ue["ab"]).astimezone(svc.ORTSZEIT).replace(tzinfo=None)
    assert abs(ab - datetime(2026, 12, 28, 22, 0)) < timedelta(minutes=2)


async def test_neue_route_behaelt_die_angaben_und_ohne_faehre_ist_niemand_an_bord(see, client):  # noqa: F811
    jetzt = datetime.now(timezone.utc)
    await _position(see, see.spitze, jetzt - 3 * H, 1.0)
    await _eintragen(client, see, name="Grimaldi", ab=ortszeit(jetzt - 2 * H))

    async def faehren(wert):
        async with AsyncSessionLocal() as db:
            (await db.scalar(select(Route).where(Route.convoy_id == see.convoy_id))).faehren = wert
            await db.commit()
        return (await client.get(_url(see), headers=h(see.admin))).json()

    assert await faehren([]) == {"ueberfahrten": [], "fahrzeuge": [], "von_hand": {}}
    d = await faehren([{**_faehre(), "lat": 50.003}])
    assert d["ueberfahrten"][0]["name"] == "Grimaldi" and len(d["fahrzeuge"]) == 1


async def test_nur_im_laufenden_konvoi(see, client):  # noqa: F811
    jetzt = datetime.now(timezone.utc)
    await _position(see, see.spitze, jetzt - 3 * H, 1.0)
    await _eintragen(client, see, ab=ortszeit(jetzt - 2 * H))
    async with AsyncSessionLocal() as db:
        (await db.get(Convoy, see.convoy_id)).status = "completed"
        await db.commit()
    assert (await client.get(_url(see), headers=h(see.admin))).json()["fahrzeuge"] == []


@pytest.mark.parametrize("felder", [
    {"ab": "2026-12-28T22:00", "an": "2026-12-28T21:00"},
    {"ab": "2026-12-28T22:00", "an": "2027-01-05T21:00"},
    {"mmsi": "12345"},
    {"art": "zeppelin"},
])
async def test_unplausible_angaben(see, client, felder):  # noqa: F811
    assert (await _eintragen(client, see, **felder)).status_code == 422


async def test_unbekannte_ueberfahrt_und_rechte(see, client):  # noqa: F811
    r = await client.put(_url(see), json=[{"nr": 3}], headers=h(see.admin))
    assert r.status_code == 409
    # Ohne jede Zeit weiß niemand, wo das Schiff ist.
    r = await client.put(_url(see, see.spitze), json={"nr": 0, "an_bord": True}, headers=h(see.admin))
    assert r.status_code == 422
    r = await client.put(_url(see, uuid.uuid4()), json={"an_bord": None}, headers=h(see.admin))
    assert r.status_code == 404
    assert (await client.get(_url(see), headers=h(see.fahrer))).status_code == 200
    for url, body in ((_url(see), []), (_url(see, see.spitze), {"an_bord": None})):
        assert (await client.put(url, json=body, headers=h(see.fahrer))).status_code == 403
    async with AsyncSessionLocal() as db:
        assert (await db.get(ConvoyVehicle, (see.convoy_id, see.spitze))).ueberfahrt is None


async def _link(a, scope="driver", **felder) -> str:
    slug = f"u{uuid.uuid4().hex[:7]}"
    async with AsyncSessionLocal() as db:
        db.add(ConvoyShareLink(convoy_id=a.convoy_id, slug=slug, scope=scope, created_by_id=a.users[0], **felder))
        await db.commit()
    return slug


@pytest.mark.parametrize("scope", ["driver", "track"])
async def test_fahrer_und_lese_link_sehen_wer_an_bord_ist(see, client, scope):  # noqa: F811
    jetzt = datetime.now(timezone.utc)
    await _position(see, see.spitze, jetzt - 3 * H, 1.0)
    await _eintragen(client, see, name="Bari–Durrës", schiff="Rigel", mmsi="247000001",
                     ab=ortszeit(jetzt - 2 * H), an=ortszeit(jetzt + 6 * H))
    slug = await _link(see, scope)
    assert (await client.get(f"/api/track/{slug}")).json()["hat_ueberfahrt"] is True
    r = await client.get(f"/api/track/{slug}/ueberfahrten")
    assert r.status_code == 200, r.text
    # Feld für Feld: Was hier dazukommt, liest jeder mit dem Link.
    assert set(r.json()) == {"ueberfahrten", "fahrzeuge"}
    [ue] = r.json()["ueberfahrten"]
    assert set(ue) == {"nr", "km", "laenge_km", "von_m", "bis_m", "linie", "art", "name", "schiff", "ab", "an"}
    # Dieselbe Antwort wie in der Tracking-Ansicht, ohne ``quelle``: Ob die Führung
    # „an Bord" von Hand gesetzt hat, geht den Link nichts an.
    [f] = r.json()["fahrzeuge"]
    assert set(f) == {"vehicle_id", "nr", "ab", "an", "geschaetzt", "ueberfaellig"}
    [intern] = (await client.get(_url(see), headers=h(see.admin))).json()["fahrzeuge"]
    assert intern.pop("quelle") == "automatisch" and f == intern
    assert [f["vehicle_id"] for f in r.json()["fahrzeuge"]] == [str(see.spitze)]
    # Die Abfrage alle 30 s ist kein Zugriff: gezählt ist nur das Öffnen.
    async with AsyncSessionLocal() as db:
        link = await db.scalar(select(ConvoyShareLink).where(ConvoyShareLink.slug == slug))
        assert link.access_count == 1


async def test_link_ohne_faehre(see, client):  # noqa: F811
    async with AsyncSessionLocal() as db:
        (await db.scalar(select(Route).where(Route.convoy_id == see.convoy_id))).faehren = None
        await db.commit()
    slug = await _link(see)
    assert (await client.get(f"/api/track/{slug}")).json()["hat_ueberfahrt"] is False
    assert (await client.get(f"/api/track/{slug}/ueberfahrten")).json() == {"ueberfahrten": [], "fahrzeuge": []}


async def test_link_mit_passwort_oder_widerrufen(see, client):  # noqa: F811
    slug = await _link(see, password_hash=share_links.hash_password("geheim"))
    url = f"/api/track/{slug}/ueberfahrten"
    assert (await client.get(url)).status_code == 401
    fremd = share_links.issue_session_token("anderer1")
    assert (await client.get(url, headers={"X-Track-Token": fremd})).status_code == 401
    token = share_links.issue_session_token(slug)
    assert (await client.get(url, headers={"X-Track-Token": token})).status_code == 200
    widerrufen = await _link(see, revoked=True)
    assert (await client.get(f"/api/track/{widerrufen}/ueberfahrten")).status_code == 404
