"""Was der Fahrer-Link nach dem Teilen ausliefert.

Eine alte App fragt ohne ``fahrzeug`` und muss ihr Fahrzeug trotzdem finden. Mit
``fahrzeug`` kommt, was dessen Gruppe fährt. Von den anderen Gruppen steht nur da, was
man zur Auswahl braucht: Ihre Änderungen hört die Verbindung nicht.
"""
import uuid
from datetime import datetime, timezone

import pytest

from app.api.routes.track import _build_payload
from app.database import AsyncSessionLocal
from app.models.convoy import ConvoyVehicle
from app.models.route import Route
from app.models.share_link import ConvoyShareLink
from app.models.vehicle_position import VehiclePosition
from app.services import gruppen, share_links
from tests.aktionsseite_fixtures import aktion, client, h, reset_db_engine  # noqa: F401
from tests.test_fahrtaufzeichnung_api import rollen  # noqa: F401
from tests.test_konvoi_teilen import _konvoi, _setzen, stamm  # noqa: F401
from tests.test_konvoi_teilen_kanal import geteilt, verband  # noqa: F401
from tests.test_tracker_geraete import _einloesen, ohne_lizenz  # noqa: F401
from tests.test_ueberfahrt import COORDS, _faehre

ALARM = datetime(2026, 12, 28, 8, 0, tzinfo=timezone.utc)
LINIE = "SRID=4326;LINESTRING(" + ", ".join(f"{c[0]} {c[1]}" for c in COORDS) + ")"


@pytest.fixture
async def gemeldet(geteilt):  # noqa: F811
    """In jeder Gruppe ein Fahrzeug mit Position und allem, was eine Besatzung meldet."""
    a = geteilt
    for konvoi, fahrzeug, lon in ((a.convoy_id, a.spitze, 11.1), (a.gruppe, a.schluss, 11.9)):
        await _setzen(
            ConvoyVehicle, (ConvoyVehicle.convoy_id == konvoi) & (ConvoyVehicle.vehicle_id == fahrzeug),
            vehicle_status="breakdown", status_changed_at=ALARM, alarm_quittiert_at=ALARM, alarm_quittiert_von="ELW",
            staerke_soll_mannschaften=8, staerke_ist_mannschaften=5, betriebsstoff_fuellstand=70,
            betriebsstoff_gemeldet_at=ALARM, tracker_uebersteuert_at=ALARM,
        )
        async with AsyncSessionLocal() as db:
            db.add(VehiclePosition(convoy_id=konvoi, vehicle_id=fahrzeug, lat=48.0, lon=lon, recorded_at=ALARM))
            await db.commit()
    async with AsyncSessionLocal() as db:
        db.add(Route(convoy_id=a.gruppe, distance_m=4711, duration_s=3600, geometry=LINIE, faehren=[_faehre()]))
        await db.commit()
    return a


async def _holen(client, slug, fahrzeug=None, pfad="", **kopf):  # noqa: F811
    return await client.get(f"/api/track/{slug}{pfad}", params={"fahrzeug": str(fahrzeug)} if fahrzeug else {},
                            headers=kopf)


def _je(d) -> dict:
    return {v["id"]: v for v in d["vehicles"]}


@pytest.mark.parametrize("fahrzeug", [None, "ein-tippfehler", uuid.uuid4()])
async def test_alte_app_findet_ihr_fahrzeug(client, gemeldet, fahrzeug):  # noqa: F811
    a, west = gemeldet, await _konvoi(gemeldet.convoy_id)
    r = await _holen(client, a.driver, fahrzeug)
    assert r.status_code == 200, r.text
    d = r.json()
    # Erst die des gezeigten Konvois.
    assert [v["id"] for v in d["vehicles"]] == [str(a.spitze), str(a.dritter), str(a.schluss)]
    ost = {"id": str(a.gruppe), "name": (await _konvoi(a.gruppe)).name}
    stammgruppe = {"id": str(a.convoy_id), "name": west.name}
    assert [v["gruppe"] for v in d["vehicles"]] == [stammgruppe, stammgruppe, ost]
    assert (d["name"], d["gruppe"], len(d["waypoints"])) == (west.name, stammgruppe, len(a.wps))
    assert [p["vehicle_id"] for p in d["positions"]] == [str(a.spitze)]
    assert d["distance_m"] != 4711


async def test_mit_fahrzeug_kommt_die_gruppe(client, gemeldet):  # noqa: F811
    a, ost = gemeldet, await _konvoi(gemeldet.gruppe)
    d = (await _holen(client, a.driver, a.schluss)).json()
    assert (d["name"], d["gruppe"]) == (ost.name, {"id": str(ost.id), "name": ost.name})
    assert (d["distance_m"], d["hat_ueberfahrt"], d["scope"]) == (4711, True, "driver")
    assert [v["id"] for v in d["vehicles"]][0] == str(a.schluss) and len(d["vehicles"]) == 3
    assert [p["vehicle_id"] for p in d["positions"]] == [str(a.schluss)]
    eigenes = _je(d)[str(a.schluss)]
    assert (eigenes["vehicle_status"], eigenes["staerke_ist_mannschaften"]) == ("breakdown", 5)

    assert len((await _holen(client, a.driver, a.schluss, "/ueberfahrten")).json()["ueberfahrten"]) == 1
    assert (await _holen(client, a.driver, a.spitze, "/ueberfahrten")).json()["ueberfahrten"] == []
    assert (await _holen(client, a.driver, None, "/ueberfahrten")).json()["ueberfahrten"] == []


async def test_andere_gruppe_nur_zur_auswahl(client, gemeldet):  # noqa: F811
    a = gemeldet
    for gezeigt, fremd in ((None, a.schluss), (a.schluss, a.spitze)):
        v = _je((await _holen(client, a.driver, gezeigt)).json())[str(fremd)]
        assert v["vehicle_status"] == "planned" and v["name"]
        gemeldetes = [k for k in v if k.startswith(("alarm_", "staerke_", "betriebsstoff_"))]
        assert len(gemeldetes) == 13
        assert {v[k] for k in (*gemeldetes, "tracker_uebersteuert_at")} == {None}


async def test_lese_link_nennt_nur_den_stamm(client, gemeldet):  # noqa: F811
    a = gemeldet
    ohne = (await _holen(client, a.track)).json()
    mit = (await _holen(client, a.track, a.schluss)).json()
    assert ohne == mit
    assert [v["id"] for v in mit["vehicles"]] == [str(a.spitze), str(a.dritter)]
    assert mit["gruppe"] is None and {v["gruppe"] for v in mit["vehicles"]} == {None}
    assert (await _holen(client, a.track, a.schluss, "/ueberfahrten")).json()["ueberfahrten"] == []


async def test_passwort_gilt_auch_mit_fahrzeug(client, gemeldet):  # noqa: F811
    a = gemeldet
    await _setzen(ConvoyShareLink, ConvoyShareLink.slug == a.driver, password_hash=share_links.hash_password("x"))
    d = (await _holen(client, a.driver, a.schluss)).json()
    assert d == {"requires_password": True, "convoy_name": (await _konvoi(a.convoy_id)).name, "scope": "driver"}
    assert (await _holen(client, a.driver, a.schluss, "/ueberfahrten")).status_code == 401
    kopf = {"X-Track-Token": share_links.issue_session_token(a.driver)}
    assert (await _holen(client, a.driver, a.schluss, **kopf)).json()["gruppe"]["id"] == str(a.gruppe)


async def test_ungeteilter_konvoi_unveraendert(client, verband):  # noqa: F811
    a = verband
    # Ein gewöhnlicher Unterkonvoi ist keine Gruppe.
    r = await client.post(f"/api/convoys/{a.convoy_id}/sub-convoys", json={"name": "Unter"}, headers=h(a.planer))
    unter = uuid.UUID(r.json()["id"])
    await _setzen(ConvoyVehicle, ConvoyVehicle.vehicle_id == a.dritter, convoy_id=unter)
    fahrer = (await _holen(client, a.driver, a.dritter)).json()
    lesen = (await _holen(client, a.track)).json()
    assert fahrer.pop("scope") == "driver" and lesen.pop("scope") == "track"
    assert fahrer == lesen and fahrer["gruppe"] is None
    assert [(v["id"], v["gruppe"]) for v in fahrer["vehicles"]] == [(str(a.spitze), None), (str(a.schluss), None)]


async def test_gruppe_auch_wenn_der_stamm_nicht_geladen_ist(client, gemeldet):  # noqa: F811
    gruppen.leeren()
    d = (await _holen(client, gemeldet.driver, gemeldet.schluss)).json()
    assert d["gruppe"]["id"] == str(gemeldet.gruppe)


async def test_vorgabe_bleibt_der_konvoi_allein(gemeldet):  # noqa: F811
    async with AsyncSessionLocal() as db:
        d = await _build_payload(gemeldet.gruppe, db)
    assert [v.id for v in d.vehicles] == [gemeldet.schluss] and d.gruppe is None


async def test_baken_nennen_alle(client, geteilt):  # noqa: F811
    a = geteilt
    for fahrzeug in (a.spitze, a.schluss):
        r = await client.post("/api/org/geraete", json={"name": "T", "vehicle_id": str(fahrzeug)}, headers=h(a.admin))
        await _einloesen(client, r.json()["code"], hardware_id=f"hw-{fahrzeug.hex[:12]}")
    r = await client.get(f"/api/track/{a.driver}/baken")
    assert {b["vehicle_id"] for b in r.json()["baken"]} == {str(a.spitze), str(a.schluss)}
