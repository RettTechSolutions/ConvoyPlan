"""Geplante Teilungen unterwegs: Meldung am Punkt (``services/teilung_punkte.py``) und Aktionsseite."""
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import delete, select, update

from app.database import AsyncSessionLocal
from app.models.convoy import Convoy
from app.models.fahrtaufzeichnung import FahrtPunkt
from app.models.geplante_teilung import GeplanteTeilung
from app.models.public_tracker import PublicTrackerConvoy, VehiclePositionTrail
from app.models.vehicle_position import VehiclePosition
from app.models.waypoint import Waypoint
from app.services import teilung_punkte
from tests.aktionsseite_fixtures import aktion, client, h, reset_db_engine, seite_anlegen  # noqa: F401
from tests.test_aktionsseite_teilung import halt, m, nachtragen, nutz, weg
from tests.test_fahrtaufzeichnung_api import rollen  # noqa: F401
from tests.test_konvoi_teilen import stamm  # noqa: F401
from tests.test_teilungen_planen import ZIEL, _planen, _planung, _rechnen, geplant, netz  # noqa: F401


@pytest.fixture
async def unterwegs(geplant):  # noqa: F811
    a = geplant
    async with AsyncSessionLocal() as db:
        for t in (VehiclePosition, VehiclePositionTrail, FahrtPunkt):
            await db.execute(delete(t).where(t.convoy_id == a.convoy_id))
        await db.execute(update(Convoy).where(Convoy.id == a.convoy_id).values(
            status="active", aktiv_seit=datetime.now(timezone.utc) - timedelta(hours=9)
        ))
        await db.execute(update(Waypoint).where(Waypoint.convoy_id == a.convoy_id).values(planned_arrival=None))
        await db.commit()
    a.gruppe = uuid.UUID(a.plan["gruppe_id"])
    return a


async def _position(konvoi, fahrzeug, lat, lon):
    async with AsyncSessionLocal() as db:
        await db.execute(delete(VehiclePosition).where(VehiclePosition.vehicle_id == fahrzeug))
        db.add(VehiclePosition(
            convoy_id=konvoi, vehicle_id=fahrzeug, lat=lat, lon=lon, recorded_at=datetime.now(timezone.utc)
        ))
        await db.commit()


async def _erreicht(client, a, token=None):  # noqa: F811
    await teilung_punkte.durchlauf()
    r = await client.get("/api/convoys/teilungen/erreicht", headers=h(token or a.planer))
    assert r.status_code == 200, r.text
    return [(z["art"], z["ort"]) for z in r.json()]


async def _teilen(client, a):  # noqa: F811
    r = await client.post(f"/api/convoys/{a.convoy_id}/teilungen/{a.plan['id']}/teilen", json={}, headers=h(a.planer))
    assert r.status_code == 200, r.text


async def test_ganzer_weg(client, unterwegs):  # noqa: F811
    a = unterwegs
    await _position(a.convoy_id, a.spitze, 48.0, 11.4)  # 7 km davor
    assert await _erreicht(client, a) == []
    await _position(a.convoy_id, a.spitze, 48.001, 11.501)
    assert await _erreicht(client, a) == [("teilung", "WP 1")]
    # Weitergefahren: Die Meldung bleibt, bis jemand entscheidet.
    await _position(a.convoy_id, a.spitze, 48.0, 12.5)
    assert await _erreicht(client, a) == [("teilung", "WP 1")]
    await _teilen(client, a)
    assert await _erreicht(client, a) == []
    # Der Stamm wartet schon; die Gruppe muss erst weg gewesen sein und dann dort ankommen.
    await _position(a.gruppe, a.schluss, 48.4, 11.5)
    assert await _erreicht(client, a) == []
    await _position(a.gruppe, a.schluss, 48.005, 12.5)
    assert await _erreicht(client, a) == [("treffpunkt", "WP 2")]


async def test_treffpunkt_am_teilungspunkt_meldet_nicht_sofort(client, unterwegs):  # noqa: F811
    """Hin- und Rückfahrt über denselben Hafen."""
    a = unterwegs
    async with AsyncSessionLocal() as db:
        ort = await db.scalar(select(Waypoint.location).where(Waypoint.id == a.wps[1]))
        await db.execute(update(Waypoint).where(Waypoint.id == a.wps[2]).values(location=ort))
        await db.commit()
    await _position(a.convoy_id, a.spitze, 48.0, 11.5)
    await _teilen(client, a)
    await _position(a.gruppe, a.schluss, 48.0, 11.5)
    for _ in range(3):
        assert await _erreicht(client, a) == []


async def test_vorbeifahrt_zwischen_zwei_durchlaeufen(client, unterwegs):  # noqa: F811
    a = unterwegs
    async with AsyncSessionLocal() as db:
        db.add(VehiclePositionTrail(
            convoy_id=a.convoy_id, vehicle_id=a.dritter, lat=48.0, lon=11.503,
            recorded_at=datetime.now(timezone.utc) - timedelta(hours=1),
        ))
        await db.commit()
    assert await _erreicht(client, a) == [("teilung", "WP 1")]


async def test_hinfahrt_meldet_nicht_die_teilung_der_rueckfahrt(client, unterwegs):  # noqa: F811
    a = unterwegs
    async with AsyncSessionLocal() as db:
        await db.execute(update(Waypoint).where(Waypoint.id == a.wps[1]).values(
            planned_arrival=datetime.now() + timedelta(days=3)
        ))
        await db.commit()
    await _position(a.convoy_id, a.spitze, 48.0, 11.5)
    assert await _erreicht(client, a) == []


async def test_nur_laufende_und_nur_planer(client, unterwegs):  # noqa: F811
    a = unterwegs
    await _planung(a)
    await _position(a.convoy_id, a.spitze, 48.0, 11.5)
    assert await _erreicht(client, a) == []
    for token in (a.beobachter, a.fahrer):
        assert (await client.get("/api/convoys/teilungen/erreicht", headers=h(token))).status_code == 403


# ── Aktionsseite ──────────────────────────────────────────────────────────


async def test_seite_zeigt_die_gruppe_erst_mit_der_teilung(client, unterwegs):  # noqa: F811
    """Verzögerung der Seite: 120 Minuten. Ziel der Gruppe ist die Schule, nicht der Treffpunkt."""
    a = unterwegs
    a.seite = await seite_anlegen(client, a)
    async with AsyncSessionLocal() as db:
        db.add(PublicTrackerConvoy(
            tracker_id=uuid.UUID(a.seite["id"]), convoy_id=a.gruppe, display_name="Konvoi Ost", position=5,
        ))
        await db.execute(update(Convoy).where(Convoy.id == a.convoy_id).values(aktiv_seit=m(0)))
        await db.commit()
    assert [k["name"] for k in await nutz(a, 200)] == ["Konvoi Bosnien"]
    # Auf der Seite steht sie schon: Der Eintrag des Org-Admins bleibt.
    await client.post(
        f"/api/convoys/{a.convoy_id}/teilungen/{a.plan['id']}/teilen", headers=h(a.admin),
        json={"aktionsseiten": [{"tracker_id": a.seite["id"], "display_name": "Anders"}]},
    )
    async with AsyncSessionLocal() as db:
        await db.execute(update(GeplanteTeilung).where(GeplanteTeilung.gruppe_id == a.gruppe).values(geteilt_at=m(115)))
        await db.execute(update(Convoy).where(Convoy.id == a.gruppe).values(geteilt_at=m(115), aktiv_seit=m(0)))
        await db.commit()
    start, ab, schule, treff = (48.0, 10.0), (48.0, 11.5), (ZIEL["lat"], ZIEL["lon"]), (48.0, 12.5)
    n1, n2 = 112, 45
    punkte = weg(a.schluss, 0, start, ab)
    punkte += weg(a.schluss, n1 + 3, ab, schule)
    an = n1 + 3 + n2
    punkte += halt(a.schluss, an, an + 200, schule) + weg(a.schluss, an + 200, schule, treff)
    await nachtragen(a.gruppe, punkte)
    assert [k["name"] for k in await nutz(a, 230)] == ["Konvoi Bosnien"]  # Stichzeit 110

    async def ost(minute):
        return next(k for k in await nutz(a, minute) if k["name"] == "Konvoi Ost")
    # Auf der Anfahrt zählt der Halt schon bis zu 30 km vorher als Pause (Schutz der Halte).
    assert (await ost(120 + an - 40))["status"] == "unterwegs"
    assert (await ost(120 + an + 100))["status"] == "angekommen"
    assert (await ost(120 + an + 200 + 45))["status"] == "unterwegs"
