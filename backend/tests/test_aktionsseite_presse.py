"""Aktionsseite: Presse-Links (Datenmodell, Org-Admin).

Ein Link gehört zu genau einer Seite und fällt mit ihr; der Prüfer-Verweis am
Beitrag überlebt das Löschen des Links als NULL (der Beitrag bleibt).
"""
import hashlib
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from unittest.mock import AsyncMock, patch
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.database import AsyncSessionLocal
from app.models.audit_log import AuditLog
from app.models.public_tracker import (
    PublicTracker,
    PublicTrackerPost,
    PublicTrackerPresseLink,
)
from app.services import aktionsseite_presse as presse
from app.services import org_module
from tests.aktionsseite_fixtures import (  # noqa: F401 — Fixtures, per Import aktiviert
    aktion,
    client,
    h,
    reset_db_engine,
    seite_anlegen,
)


def _link(tracker_id: uuid.UUID, **kw) -> PublicTrackerPresseLink:
    werte = dict(
        tracker_id=tracker_id, name="Redaktion Nord", token_hash=uuid.uuid4().hex + uuid.uuid4().hex,
        expires_at=datetime.now(timezone.utc) + timedelta(days=3),
    )
    werte.update(kw)
    return PublicTrackerPresseLink(**werte)


async def test_presse_link_entfaellt_mit_seite(client, aktion):
    seite = await seite_anlegen(client, aktion)
    tid = uuid.UUID(seite["id"])
    async with AsyncSessionLocal() as db:
        link = _link(tid)
        db.add(link)
        await db.commit()
        link_id = link.id
        assert link.emails == []
        await db.delete(await db.get(PublicTracker, tid))
        await db.commit()
    async with AsyncSessionLocal() as db:
        assert await db.get(PublicTrackerPresseLink, link_id) is None


async def test_pruefer_link_wird_null(client, aktion):
    seite = await seite_anlegen(client, aktion)
    tid = uuid.UUID(seite["id"])
    async with AsyncSessionLocal() as db:
        link = _link(tid)
        db.add(link)
        await db.flush()
        post = PublicTrackerPost(
            tracker_id=tid, convoy_id=aktion.convoy_id, public_id=uuid.uuid4().hex,
            taken_at=datetime.now(timezone.utc), status="freigegeben",
            reviewed_by_presse_link_id=link.id,
        )
        db.add(post)
        await db.commit()
        post_id, link_id = post.id, link.id
    async with AsyncSessionLocal() as db:
        await db.delete(await db.get(PublicTrackerPresseLink, link_id))
        await db.commit()
    async with AsyncSessionLocal() as db:
        post = (await db.execute(
            select(PublicTrackerPost).where(PublicTrackerPost.id == post_id)
        )).scalar_one()
        assert post.reviewed_by_presse_link_id is None


async def test_hoechstens_fuenf_adressen(client, aktion):
    seite = await seite_anlegen(client, aktion)
    tid = uuid.UUID(seite["id"])
    async with AsyncSessionLocal() as db:
        db.add(_link(tid, emails=[f"a{i}@test.invalid" for i in range(5)]))
        await db.commit()
    async with AsyncSessionLocal() as db:
        db.add(_link(tid, emails=[f"a{i}@test.invalid" for i in range(6)]))
        with pytest.raises(IntegrityError):
            await db.commit()


def _jetzt():
    return datetime.now(timezone.utc)


def _iso(t: datetime) -> str:
    return t.isoformat()


async def _anlegen(client, aktion, seite, **body):
    return await client.post(
        f"/api/org/aktionsseiten/{seite['id']}/presse-links",
        json={"name": "Pressestelle", **body}, headers=h(aktion.admin),
    )


async def test_link_nur_einmal_im_klartext(client, aktion):
    seite = await seite_anlegen(client, aktion)
    r = await _anlegen(client, aktion, seite)
    assert r.status_code == 201, r.text
    neu = r.json()
    assert "/presse/" in neu["link"]
    token = neu["link"].rsplit("/presse/", 1)[1]
    assert neu["gueltig"] is True

    liste = await client.get(
        f"/api/org/aktionsseiten/{seite['id']}/presse-links", headers=h(aktion.admin)
    )
    assert liste.status_code == 200
    assert [z["id"] for z in liste.json()] == [neu["id"]]
    assert token not in liste.text and "link" not in liste.json()[0]

    async with AsyncSessionLocal() as db:
        zeile = (await db.execute(select(PublicTrackerPresseLink))).scalars().all()
        mein = [z for z in zeile if str(z.id) == neu["id"]][0]
        assert mein.token_hash == hashlib.sha256(token.encode()).hexdigest()
        assert token not in (mein.token_hash, mein.name)
        aktionen = (
            await db.execute(select(AuditLog.action).where(AuditLog.org_id == aktion.org_id))
        ).scalars().all()
        assert "org.aktionsseite.presse_link_angelegt" in aktionen


async def test_ablauf_wird_gekappt(client, aktion):
    bis = _jetzt() + timedelta(days=3)
    seite = await seite_anlegen(client, aktion, valid_until=_iso(bis))
    r = await _anlegen(client, aktion, seite, expires_at=_iso(_jetzt() + timedelta(days=30)))
    assert r.status_code == 201, r.text
    ablauf = datetime.fromisoformat(r.json()["expires_at"])
    assert abs(ablauf - (bis + timedelta(days=7))) < timedelta(seconds=1)
    # ohne Angabe: so lange wie erlaubt
    r = await _anlegen(client, aktion, seite)
    assert abs(datetime.fromisoformat(r.json()["expires_at"]) - (bis + timedelta(days=7))) < timedelta(seconds=1)
    # früher ist erlaubt und bleibt
    frueh = _jetzt() + timedelta(days=1)
    r = await _anlegen(client, aktion, seite, expires_at=_iso(frueh))
    assert abs(datetime.fromisoformat(r.json()["expires_at"]) - frueh) < timedelta(seconds=1)


async def test_ohne_valid_until_hoechstens_90_tage(client, aktion):
    seite = await seite_anlegen(client, aktion)
    r = await _anlegen(client, aktion, seite, expires_at=_iso(_jetzt() + timedelta(days=400)))
    ablauf = datetime.fromisoformat(r.json()["expires_at"])
    assert abs(ablauf - (_jetzt() + timedelta(days=90))) < timedelta(minutes=1)


async def test_ablauf_in_der_vergangenheit_422(client, aktion):
    seite = await seite_anlegen(client, aktion)
    r = await _anlegen(client, aktion, seite, expires_at=_iso(_jetzt() - timedelta(hours=1)))
    assert r.status_code == 422


async def test_mehr_als_fuenf_adressen_422(client, aktion):
    seite = await seite_anlegen(client, aktion)
    adressen = [f"presse{i}@zeitung.de" for i in range(6)]
    with patch("app.api.routes.aktionsseite_presse.is_smtp_configured", AsyncMock(return_value=True)):
        r = await _anlegen(client, aktion, seite, emails=adressen)
        assert r.status_code == 422
        r = await _anlegen(client, aktion, seite, emails=adressen[:5])
        assert r.status_code == 201, r.text


async def test_adressen_ohne_smtp_422(client, aktion):
    seite = await seite_anlegen(client, aktion)
    with patch("app.api.routes.aktionsseite_presse.is_smtp_configured", AsyncMock(return_value=False)):
        r = await _anlegen(client, aktion, seite, emails=["presse@zeitung.de"])
        assert r.status_code == 422
        assert "SMTP" in r.json()["detail"]
        # ohne Adressen geht es auch ohne SMTP
        assert (await _anlegen(client, aktion, seite)).status_code == 201


async def test_adressen_geprueft_und_ohne_dubletten(client, aktion):
    seite = await seite_anlegen(client, aktion)
    with patch("app.api.routes.aktionsseite_presse.is_smtp_configured", AsyncMock(return_value=True)):
        r = await _anlegen(client, aktion, seite, emails=["noreply@zeitung.de"])
        assert r.status_code == 422
        r = await _anlegen(client, aktion, seite, emails=["kaputt"])
        assert r.status_code == 422
        r = await _anlegen(
            client, aktion, seite, emails=[" Presse@Zeitung.DE ", "Presse@zeitung.de"]
        )
        assert r.status_code == 201, r.text
        assert r.json()["emails"] == ["Presse@zeitung.de"]


async def test_nur_admin(client, aktion):
    seite = await seite_anlegen(client, aktion)
    url = f"/api/org/aktionsseiten/{seite['id']}/presse-links"
    assert (await client.get(url, headers=h(aktion.fahrer))).status_code == 403
    r = await client.post(url, json={"name": "x"}, headers=h(aktion.fahrer))
    assert r.status_code == 403
    r = await client.delete(f"{url}/{seite['id']}", headers=h(aktion.fahrer))
    assert r.status_code == 403


async def test_sperren_idempotent_und_404(client, aktion):
    seite = await seite_anlegen(client, aktion)
    neu = (await _anlegen(client, aktion, seite)).json()
    url = f"/api/org/aktionsseiten/{seite['id']}/presse-links/{neu['id']}"
    assert (await client.delete(url, headers=h(aktion.admin))).status_code == 204
    assert (await client.delete(url, headers=h(aktion.admin))).status_code == 204
    liste = (
        await client.get(f"/api/org/aktionsseiten/{seite['id']}/presse-links", headers=h(aktion.admin))
    ).json()
    assert liste[0]["revoked_at"] is not None and liste[0]["gueltig"] is False
    async with AsyncSessionLocal() as db:
        aktionen = (
            await db.execute(select(AuditLog.action).where(AuditLog.org_id == aktion.org_id))
        ).scalars().all()
        assert aktionen.count("org.aktionsseite.presse_link_gesperrt") == 1
    unbekannt = f"/api/org/aktionsseiten/{seite['id']}/presse-links/00000000-0000-0000-0000-000000000001"
    assert (await client.delete(unbekannt, headers=h(aktion.admin))).status_code == 404
    # Link einer anderen Seite: 404
    andere = await seite_anlegen(client, aktion)
    fremd = f"/api/org/aktionsseiten/{andere['id']}/presse-links/{neu['id']}"
    assert (await client.delete(fremd, headers=h(aktion.admin))).status_code == 404


async def test_gueltig_trotz_abgeschalteter_seite(client, aktion):
    seite = await seite_anlegen(client, aktion)
    token = (await _anlegen(client, aktion, seite)).json()["link"].rsplit("/", 1)[1]
    async with AsyncSessionLocal() as db:
        t = await db.get(PublicTracker, __import__("uuid").UUID(seite["id"]))
        t.enabled = False
        t.valid_until = _jetzt() - timedelta(days=1)
        await db.commit()
    async with AsyncSessionLocal() as db:
        treffer = await presse.gueltig(db, token, _jetzt())
        assert treffer is not None and str(treffer[1].id) == seite["id"]
        assert await presse.gueltig(db, token + "x", _jetzt()) is None
        assert await presse.gueltig(db, token, _jetzt() + timedelta(days=100)) is None


async def test_ungueltig_gesperrt(client, aktion):
    seite = await seite_anlegen(client, aktion)
    neu = (await _anlegen(client, aktion, seite)).json()
    token = neu["link"].rsplit("/", 1)[1]
    await client.delete(
        f"/api/org/aktionsseiten/{seite['id']}/presse-links/{neu['id']}", headers=h(aktion.admin)
    )
    async with AsyncSessionLocal() as db:
        assert await presse.gueltig(db, token, _jetzt()) is None


async def test_ungueltig_ohne_modul(client, aktion):
    seite = await seite_anlegen(client, aktion)
    token = (await _anlegen(client, aktion, seite)).json()["link"].rsplit("/", 1)[1]
    async with AsyncSessionLocal() as db:
        await org_module.setzen(db, aktion.org_id, {org_module.AKTIONSSEITEN: False})
        await db.commit()
    async with AsyncSessionLocal() as db:
        assert await presse.gueltig(db, token, _jetzt()) is None
