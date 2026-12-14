"""Fahrtaufzeichnung, Schema und Schalter am Konvoi (Task 1)."""
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import delete, select

from app.database import AsyncSessionLocal
from app.models.audit_log import AuditLog
from app.models.user import User
from app.models.organization import UserOrganization
from tests.aktionsseite_fixtures import _token, aktion, client, h, reset_db_engine  # noqa: F401


@pytest.fixture
async def rollen(aktion):
    """Planer und Beobachter in der Organisation des Konvois."""
    marker = uuid.uuid4().hex[:8]
    async with AsyncSessionLocal() as db:
        planer = User(email=f"fa-pl-{marker}@test.invalid", hashed_password="x")
        beob = User(email=f"fa-be-{marker}@test.invalid", hashed_password="x")
        db.add_all([planer, beob])
        await db.flush()
        db.add_all([
            UserOrganization(user_id=planer.id, organization_id=aktion.org_id, role="planer"),
            UserOrganization(user_id=beob.id, organization_id=aktion.org_id, role="beobachter"),
        ])
        await db.commit()
        aktion.users.extend([planer.id, beob.id])
        kopf = {"org_id": str(aktion.org_id), "org_slug": "x"}
        aktion.planer = _token(planer.id, planer.token_version, role="planer", **kopf)
        aktion.beobachter = _token(beob.id, beob.token_version, role="beobachter", **kopf)
    yield aktion
    async with AsyncSessionLocal() as db:
        await db.execute(delete(AuditLog).where(AuditLog.org_id == aktion.org_id))
        await db.commit()


async def _holen(client, aktion):
    r = await client.get(f"/api/convoys/{aktion.convoy_id}", headers=h(aktion.admin))
    assert r.status_code == 200, r.text
    return r.json()


async def _put(client, aktion, token, body):
    return await client.put(f"/api/convoys/{aktion.convoy_id}", json=body, headers=h(token))


async def _audit(org_id, action):
    async with AsyncSessionLocal() as db:
        return (await db.execute(
            select(AuditLog).where(AuditLog.org_id == org_id, AuditLog.action == action)
        )).scalars().all()


async def test_schalter_standard_aus(client, rollen):
    assert (await _holen(client, rollen))["fahrt_aufzeichnen"] is False


async def test_planer_schaltet_ein_mit_audit(client, rollen):
    r = await _put(client, rollen, rollen.planer, {"fahrt_aufzeichnen": True})
    assert r.status_code == 200, r.text
    assert r.json()["fahrt_aufzeichnen"] is True
    assert len(await _audit(rollen.org_id, "convoy.fahrt_aufzeichnen_an")) == 1

    r = await _put(client, rollen, rollen.planer, {"fahrt_aufzeichnen": False})
    assert r.json()["fahrt_aufzeichnen"] is False
    assert len(await _audit(rollen.org_id, "convoy.fahrt_aufzeichnen_aus")) == 1


async def test_unveraenderter_schalter_schreibt_kein_audit(client, rollen):
    await _put(client, rollen, rollen.planer, {"fahrt_aufzeichnen": False})
    assert await _audit(rollen.org_id, "convoy.fahrt_aufzeichnen_aus") == []


async def test_beobachter_darf_nicht_schalten(client, rollen):
    r = await _put(client, rollen, rollen.beobachter, {"fahrt_aufzeichnen": True})
    assert r.status_code == 403
    assert (await _holen(client, rollen))["fahrt_aufzeichnen"] is False


async def _abgeschlossen_at(convoy_id):
    from app.models.convoy import Convoy

    async with AsyncSessionLocal() as db:
        return (await db.execute(
            select(Convoy.abgeschlossen_at).where(Convoy.id == convoy_id)
        )).scalar_one()


async def test_abgeschlossen_at_bei_completed(client, rollen):
    assert await _abgeschlossen_at(rollen.convoy_id) is None
    r = await _put(client, rollen, rollen.planer, {"status": "completed"})
    assert r.status_code == 200, r.text
    t = await _abgeschlossen_at(rollen.convoy_id)
    assert abs(datetime.now(timezone.utc) - t) < timedelta(seconds=30)

    # Ein weiteres Speichern im Status completed verschiebt den Zeitpunkt nicht.
    await _put(client, rollen, rollen.planer, {"name": "Umbenannt"})
    assert await _abgeschlossen_at(rollen.convoy_id) == t

    r = await _put(client, rollen, rollen.planer, {"status": "running"})
    assert r.status_code == 200, r.text
    assert await _abgeschlossen_at(rollen.convoy_id) is None
